"""Локальный поиск по базе ТН ВЭД ЕАЭС / ЕТТ (формат tnved-base/1 из GitHub: luxtendebant-ux/TN_VED).

Если файл `data/tnved_eec.json` отсутствует — модуль безопасно возвращает None,
и бот использует встроенные ориентиры категорий (`core/product_parser.py`).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}


@dataclass
class TnvedHit:
    code: str
    title: str
    duty_rate_raw: str
    duty_pct: float | None
    score: int
    source: str = "ЕЭК / tnved_eec.json"


def _parse_duty_pct(raw: str) -> float | None:
    if not raw:
        return None
    low = raw.lower().strip()
    if low in ("0", "0%", "беспошл", "беспошлинно", "free"):
        return 0.0
    m = re.search(r"(\d{1,2}(?:[.,]\d{1,2})?)\s*%", raw)
    if m:
        return float(m.group(1).replace(",", "."))
    # Иногда ставка задана простым числом (напр. "5" или "12.5")
    m2 = re.fullmatch(r"\s*(\d{1,2}(?:[.,]\d{1,2})?)\s*", raw)
    if m2:
        val = float(m2.group(1).replace(",", "."))
        if 0 <= val <= 50:
            return val
    return None


def _normalize_entry(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    code = str(item.get("code") or item.get("c") or item.get("tnved") or "").replace(" ", "").strip()
    title = str(item.get("title") or item.get("name") or item.get("t") or item.get("text") or "").strip()
    rate = str(item.get("rate") or item.get("duty") or item.get("r") or item.get("import_duty") or "").strip()
    if not code or not title:
        return None
    # Берём преимущественно 10-значные и 6/8-значные товарные позиции
    if not re.fullmatch(r"\d{4,10}", code):
        return None
    return {"code": code, "title": title, "rate": rate, "low": title.lower()}


def load_tnved_db(db_path: str | Path) -> list[dict[str, Any]]:
    p = Path(db_path)
    if not p.exists():
        return []
    mtime = p.stat().st_mtime
    key = str(p.resolve())
    cached = _CACHE.get(key)
    if cached and cached[0] == mtime:
        return cached[1]
    raw = json.loads(p.read_text(encoding="utf-8"))
    items_raw: list[Any] = []
    if isinstance(raw, list):
        items_raw = raw
    elif isinstance(raw, dict):
        for field in ("items", "records", "rows", "data", "codes"):
            if isinstance(raw.get(field), list):
                items_raw = raw[field]
                break
        if not items_raw:
            # Возможный map code -> {title, rate}
            for k, v in raw.items():
                if isinstance(v, dict):
                    merged = dict(v)
                    merged.setdefault("code", k)
                    items_raw.append(merged)
    entries = [e for e in (_normalize_entry(x) for x in items_raw) if e is not None]
    _CACHE[key] = (mtime, entries)
    return entries


def _lookup_tnved_supabase(query: str, *, limit: int = 3) -> list[TnvedHit]:
    try:
        from config import settings
        if not (settings.supabase_url and settings.supabase_service_role_key):
            return []
        from core.supabase_storage import SupabaseStorage

        store = SupabaseStorage(settings.supabase_url, settings.supabase_service_role_key, timeout_sec=3.0)
        rows = store.search_tnved(query, limit=limit)
        hits: list[TnvedHit] = []
        for idx, row in enumerate(rows):
            code = str(row.get("code") or "").strip()
            title = str(row.get("title") or "").strip()
            if not code or not title:
                continue
            raw_rate = str(row.get("duty_rate_raw") or "").strip()
            duty_pct = float(row["duty_pct"]) if row.get("duty_pct") is not None else _parse_duty_pct(raw_rate)
            hits.append(
                TnvedHit(
                    code=code,
                    title=title[:160],
                    duty_rate_raw=raw_rate,
                    duty_pct=duty_pct,
                    score=100 - idx,
                    source=str(row.get("source") or "Supabase / ЕТТ ЕАЭС"),
                )
            )
        return hits
    except Exception:
        return []


def lookup_tnved(query: str, db_path: str | Path, *, limit: int = 3) -> list[TnvedHit]:
    """Поиск 10-значного кода ТН ВЭД ЕАЭС: локальный JSON → fallback на Supabase `tnved_codes`."""
    if not query or not query.strip():
        return []
    entries = load_tnved_db(db_path)
    if not entries:
        return _lookup_tnved_supabase(query, limit=limit)
    tokens = [
        tok for tok in re.findall(r"[a-zа-яё0-9]{3,}", query.lower())
        if tok not in ("для", "или", "под", "без", "при", "with", "for", "and", "the", "pcs", "box", "set")
    ]
    if not tokens:
        return []

    scored: list[TnvedHit] = []
    for e in entries:
        low = e["low"]
        score = sum(1 for tok in tokens if tok in low)
        if score == 0:
            continue
        # Приоритет 10-значным кодам и более точным совпадениям
        bonus = 2 if len(e["code"]) == 10 else 0
        if score >= 1:
            scored.append(TnvedHit(
                code=e["code"],
                title=e["title"][:160],
                duty_rate_raw=e["rate"],
                duty_pct=_parse_duty_pct(e["rate"]),
                score=score * 10 + bonus,
            ))
    scored.sort(key=lambda h: (-h.score, -len(h.code), h.code))
    return scored[:limit]
