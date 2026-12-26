"""Кодек deep-link параметров /start для связки Сайт ↔ Telegram-бот (UTM + мост расчётов КП).

Telegram допускает в /start payload до 64 символов из [A-Za-z0-9_-].
Поддерживаемые форматы:
1. UTM-ссылки для посевов/рекламы:
   - `utm_<source>`                        -> utm_source=<source>
   - `u_<source>__<campaign>`              -> utm_source=<source>, utm_campaign=<campaign>
   - `<любой_код>` (например `tg_sellers`) -> utm_source=<код>
2. Мост расчёта с сайта в бота («Забрать КП .docx в Telegram»):
   - `q_<CUR>_<AMT>_<TAX>_<DUTY>_<FRK>[__<UTM>]`
     где TAX ∈ {o22, o10, ue, u5, u7, a150}, FRK = доставка в тыс. ₽.
     Пример: `q_CNY_500000_o22_10_400__tg_sellers`
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_TAX_SHORT_TO_FULL: dict[str, str] = {
    "o22": "osno22",
    "o10": "osno10",
    "ue": "usn_exempt",
    "u5": "usn5",
    "u7": "usn7",
    "a150": "art150",
    "osno22": "osno22",
    "osno10": "osno10",
    "usn_exempt": "usn_exempt",
    "usn5": "usn5",
    "usn7": "usn7",
    "art150": "art150",
}

_TAX_FULL_TO_SHORT: dict[str, str] = {
    "osno22": "o22",
    "osno10": "o10",
    "usn_exempt": "ue",
    "usn5": "u5",
    "usn7": "u7",
    "art150": "a150",
}

_VALID_CURRENCIES = {"CNY", "USD", "EUR", "RUB"}
_SAFE_RE = re.compile(r"[^A-Za-z0-9_\-]")


def _clean_token(val: str, max_len: int = 40) -> str:
    return _SAFE_RE.sub("", (val or "").strip())[:max_len]


@dataclass(frozen=True)
class StartPayload:
    kind: str  # "none" | "utm" | "quote"
    utm_source: str = ""
    utm_campaign: str = ""
    currency: str = "CNY"
    amount: float = 0.0
    tax_mode: str = "osno22"
    duty_pct: float = 10.0
    freight_rub: float = 400_000.0


def build_quote_deeplink_payload(
    *,
    currency: str,
    amount: float,
    tax_mode: str,
    duty_pct: float = 10.0,
    freight_rub: float = 400_000.0,
    utm_source: str = "",
) -> str:
    cur = currency.upper() if currency.upper() in _VALID_CURRENCIES else "CNY"
    amt_int = max(100, min(999_999_999, int(round(amount))))
    tax_s = _TAX_FULL_TO_SHORT.get(tax_mode, "o22")
    duty_int = max(0, min(100, int(round(duty_pct))))
    frk_int = max(0, min(99_999, int(round(freight_rub / 1000.0))))
    base = f"q_{cur}_{amt_int}_{tax_s}_{duty_int}_{frk_int}"
    utm_clean = _clean_token(utm_source, max_len=max(0, 62 - len(base)))
    if utm_clean and len(base) + 2 + len(utm_clean) <= 64:
        return f"{base}__{utm_clean}"
    return base[:64]


def parse_start_payload(raw_args: str | None) -> StartPayload:
    raw = (raw_args or "").strip()
    if not raw:
        return StartPayload(kind="none")
    raw = _clean_token(raw, max_len=64)
    if not raw:
        return StartPayload(kind="none")

    # 1. Мост расчёта с сайта: q_CNY_500000_o22_10_400[__utm]
    if raw.startswith("q_"):
        main_part, utm_part = (raw.split("__", 1) + [""])[:2]
        parts = main_part.split("_")
        if len(parts) >= 4:
            cur = parts[1].upper()
            try:
                amt = float(parts[2])
            except ValueError:
                amt = 0.0
            tax_full = _TAX_SHORT_TO_FULL.get(parts[3], "osno22")
            duty = 10.0
            freight_rub = 400_000.0
            if len(parts) >= 5:
                try:
                    duty = max(0.0, min(100.0, float(parts[4])))
                except ValueError:
                    duty = 10.0
            if len(parts) >= 6:
                try:
                    freight_rub = max(0.0, min(100_000_000.0, float(parts[5]) * 1000.0))
                except ValueError:
                    freight_rub = 400_000.0
            if cur in _VALID_CURRENCIES and amt >= 100.0:
                return StartPayload(
                    kind="quote",
                    utm_source=_clean_token(utm_part, 48) or "web_bridge",
                    utm_campaign="quote_docx",
                    currency=cur,
                    amount=amt,
                    tax_mode=tax_full,
                    duty_pct=duty,
                    freight_rub=freight_rub,
                )

    # 2. UTM с кампанией: u_<source>__<campaign>
    if raw.startswith("u_") and "__" in raw:
        src, cmp = raw[2:].split("__", 1)
        return StartPayload(
            kind="utm",
            utm_source=_clean_token(src, 48) or "telegram",
            utm_campaign=_clean_token(cmp, 48),
        )

    # 3. Простая UTM-метка: utm_<source> или произвольный source-код
    src_val = raw[4:] if raw.startswith("utm_") else raw
    return StartPayload(kind="utm", utm_source=_clean_token(src_val, 48) or "telegram")
