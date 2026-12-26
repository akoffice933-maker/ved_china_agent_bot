"""Загрузка официальных курсов ЦБ РФ с двухуровневым кэшем (RAM + Supabase) и fallback на 23.12.2026."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from defusedxml import ElementTree as SafeET

from config import settings
from core.knowledge_base import FALLBACK_RATES

logger = logging.getLogger(__name__)

CBR_XML_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
CACHE_TTL_SEC = 4 * 3600  # 4 часа


@dataclass(frozen=True)
class RatesSnapshot:
    cny: float
    usd: float
    eur: float
    key_rate: float
    date: str
    source: str  # "cbr_live" | "supabase_cache" | "fallback"

    def rate_for(self, currency: str) -> float:
        cur = currency.upper()
        if cur == "CNY":
            return self.cny
        if cur == "USD":
            return self.usd
        if cur == "EUR":
            return self.eur
        if cur == "RUB":
            return 1.0
        raise ValueError(f"Неподдерживаемая валюта: {currency}")


_cache: tuple[float, RatesSnapshot] | None = None


def _parse_cbr_xml(xml_bytes: bytes) -> RatesSnapshot:
    # Защита от XXE / Billion Laughs через defusedxml (CWE-20 / Bandit B314)
    if b"<!ENTITY" in xml_bytes.upper() or b"<!DOCTYPE" in xml_bytes.upper():
        raise ValueError("Обнаружены запрещённые XML-конструкции (DOCTYPE/ENTITY)")
    root = SafeET.fromstring(xml_bytes)
    date_str = str(root.attrib.get("Date") or FALLBACK_RATES["DATE"])
    parsed: dict[str, float] = {}
    for valute in root.findall("Valute"):
        code_el = valute.find("CharCode")
        nom_el = valute.find("Nominal")
        val_el = valute.find("Value")
        if code_el is None or nom_el is None or val_el is None:
            continue
        code = (code_el.text or "").strip().upper()
        if code in ("CNY", "USD", "EUR"):
            nominal = float((nom_el.text or "1").replace(",", "."))
            value = float((val_el.text or "0").replace(",", "."))
            if nominal > 0 and value > 0:
                parsed[code] = round(value / nominal, 4)

    if not all(k in parsed for k in ("CNY", "USD", "EUR")):
        raise ValueError("В ответе ЦБ РФ отсутствуют обязательные валюты CNY/USD/EUR")

    return RatesSnapshot(
        cny=parsed["CNY"],
        usd=parsed["USD"],
        eur=parsed["EUR"],
        key_rate=settings.default_key_rate_pct,
        date=date_str,
        source="cbr_live",
    )


def get_fallback_rates() -> RatesSnapshot:
    return RatesSnapshot(
        cny=float(str(FALLBACK_RATES["CNY"])),
        usd=float(str(FALLBACK_RATES["USD"])),
        eur=float(str(FALLBACK_RATES["EUR"])),
        key_rate=settings.default_key_rate_pct,
        date=str(FALLBACK_RATES["DATE"]),
        source="fallback",
    )


def _supabase_headers(*, prefer: str | None = None) -> dict[str, str]:
    h = {
        "apikey": settings.supabase_service_role_key,
        "Authorization": f"Bearer {settings.supabase_service_role_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if prefer:
        h["Prefer"] = prefer
    return h


async def _load_supabase_cache() -> RatesSnapshot | None:
    if not (settings.supabase_url and settings.supabase_service_role_key):
        return None
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.get(
                f"{settings.supabase_url}/rest/v1/cbr_rates_cache",
                headers=_supabase_headers(),
                params={"select": "rate_date,cny,usd,eur,key_rate,updated_at", "id": "eq.1", "limit": "1"},
            )
            if r.status_code != 200:
                return None
            rows = r.json()
            if not isinstance(rows, list) or not rows:
                return None
            row = rows[0]
            updated_raw = str(row.get("updated_at") or "")
            if updated_raw:
                dt = datetime.fromisoformat(updated_raw.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if (datetime.now(timezone.utc) - dt).total_seconds() > CACHE_TTL_SEC:
                    return None
            return RatesSnapshot(
                cny=float(row["cny"]),
                usd=float(row["usd"]),
                eur=float(row["eur"]),
                key_rate=float(row.get("key_rate") or settings.default_key_rate_pct),
                date=str(row["rate_date"]),
                source="supabase_cache",
            )
    except Exception as exc:
        logger.debug("Supabase CBR cache read skipped: %s", exc)
        return None


async def _save_supabase_cache(snap: RatesSnapshot) -> None:
    if not (settings.supabase_url and settings.supabase_service_role_key):
        return
    try:
        now_iso = datetime.now(timezone.utc).isoformat()
        async with httpx.AsyncClient(timeout=3.0) as client:
            await client.post(
                f"{settings.supabase_url}/rest/v1/cbr_rates_cache",
                headers=_supabase_headers(prefer="resolution=merge-duplicates,return=minimal"),
                params={"on_conflict": "id"},
                json={
                    "id": 1,
                    "rate_date": snap.date,
                    "cny": round(snap.cny, 6),
                    "usd": round(snap.usd, 6),
                    "eur": round(snap.eur, 6),
                    "key_rate": round(snap.key_rate, 3),
                    "updated_at": now_iso,
                },
            )
    except Exception as exc:
        logger.debug("Supabase CBR cache write skipped: %s", exc)


async def fetch_cbr_rates(force: bool = False) -> RatesSnapshot:
    """Возвращает актуальные курсы ЦБ РФ (L1 RAM → L2 Supabase → онлайн cbr.ru → fallback)."""
    global _cache
    now = time.time()
    if not force and _cache is not None and (now - _cache[0]) < CACHE_TTL_SEC:
        return _cache[1]

    if not force:
        sb_snap = await _load_supabase_cache()
        if sb_snap is not None:
            _cache = (now, sb_snap)
            return sb_snap

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(CBR_XML_URL)
            resp.raise_for_status()
            snap = _parse_cbr_xml(resp.content)
            _cache = (now, snap)
            await _save_supabase_cache(snap)
            return snap
    except Exception as exc:
        logger.warning("Не удалось получить курсы ЦБ РФ, используем fallback: %s", exc)
        snap = get_fallback_rates()
        _cache = (now - CACHE_TTL_SEC + 300, snap)  # повтор через 5 минут
        return snap
