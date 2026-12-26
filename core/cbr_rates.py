"""Загрузка официальных курсов ЦБ РФ с кэшированием и безопасным fallback на 23.12.2026."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from defusedxml import ElementTree as SafeET
import httpx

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
    source: str  # "cbr_live" | "fallback"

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


async def fetch_cbr_rates(force: bool = False) -> RatesSnapshot:
    """Возвращает актуальные курсы ЦБ РФ (с кэшем 4 ч. и fallback)."""
    global _cache
    now = time.time()
    if not force and _cache is not None and (now - _cache[0]) < CACHE_TTL_SEC:
        return _cache[1]
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(CBR_XML_URL)
            resp.raise_for_status()
            snap = _parse_cbr_xml(resp.content)
            _cache = (now, snap)
            return snap
    except Exception as exc:
        logger.warning("Не удалось получить курсы ЦБ РФ, используем fallback: %s", exc)
        snap = get_fallback_rates()
        _cache = (now - CACHE_TTL_SEC + 300, snap)  # повтор через 5 минут
        return snap
