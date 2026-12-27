"""Публичный REST API для сайта и Telegram Mini App (/api/web).

Использует то же детерминированное ядро 2026 года и ту же БД Supabase, что и Telegram-бот:
- GET  /api/web                 → курсы ЦБ РФ, справочник FAQ 2026, метаданные бренда
- POST /api/web {action: ...}   →
    * quote      : расчёт партии + сравнение 4 платёжных каналов
    * logistics  : расчёт 5 официальных маршрутов доставки (ПП № 1638, ЧЗ, СПОТ)
    * breakeven  : УСН 5%/7% vs НДС 22% + кривая прибыли для графика
    * contour    : подбор официального маршрута (А / Б / В)
    * tnved      : поиск 10-значного кода ТН ВЭД ЕАЭС в Supabase
    * faq        : поиск по базе знаний 2026
    * lead       : сохранение заявки в Supabase CRM + уведомление админу в Telegram
                   (с опциональной криптографической проверкой Telegram WebApp initData)
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html as html_lib
import json
import logging
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlparse

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from core.advisor import recommend_payment_contour  # noqa: E402
from core.calculator import (  # noqa: E402
    CHANNEL_META,
    TAX_META,
    QuoteInput,
    calculate_import_quote,
    calculate_usn_breakeven,
    compare_channels_for_client,
)
from core.cbr_rates import fetch_cbr_rates  # noqa: E402
from core.contract_builder import CONTRACT_CATALOG, render_contract_docx  # noqa: E402
from core.esign import (  # noqa: E402
    DEFAULT_AGENT_PROFILE,
    ESignStore,
    _format_public_envelope,
    create_deal_envelope,
    download_envelope_artifact,
    generate_pep_code,
    sign_envelope_role,
)
from core.card_drafts import (  # noqa: E402
    CardDraftInput,
    build_card_drafts,
    build_card_drafts_xlsx,
)
from core.chestny_znak import (  # noqa: E402
    CZ_PRODUCT_GROUPS_2026,
    ChestnyZnakError,
    CzImportOrderInput,
    build_import_km_order_spec,
    check_cises_status,
    exchange_signed_challenge,
    get_auth_challenge,
)
from core.fbo_packing import (  # noqa: E402
    FBO_WAREHOUSES,
    FboPackingInput,
    build_fbo_packing_xlsx,
    calculate_fbo_packing,
)
from core.knowledge_base import FAQ_ITEMS, KNOWLEDGE_DATE, REGULATION_FACTS  # noqa: E402
from core.marketplace_adapter import (  # noqa: E402
    MP_CATEGORY_TARIFFS_2026,
    MarketplaceAdapterError,
    fetch_marketplace_readonly,
)
from core.partners import EXPORT_PARTNERS, calculate_partner_quotes  # noqa: E402
from core.price_compare_rf import compare_rf_marketplaces  # noqa: E402
from core.sourcing_1688_compare import compare_1688_sourcing  # noqa: E402
from core.unit_economics import MP_PRESETS, compare_marketplaces  # noqa: E402
from core.link_scheme import _estimate_freight_usd  # noqa: E402
from core.logistics import (  # noqa: E402
    CARGO_PROFILES,
    CZ_CODE_PRICE_GROSS_2026,
    ROUTE_META,
    SPOT_KBK_2026,
    LandedCostInput,
    RouteCode,
    calculate_landed_cost,
)
from core.storage import get_storage  # noqa: E402
from core.tnved_lookup import lookup_tnved  # noqa: E402

logger = logging.getLogger("ved_web_api")
MAX_BODY_BYTES = 128 * 1024
_ALL_ROUTES: tuple[RouteCode, ...] = ("sea_rail", "direct_rail", "auto_rf", "auto_eaeu", "air_svo")
_VALID_CURRENCIES = {"CNY", "USD", "EUR", "RUB"}
_VALID_TAX_MODES = {"osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"}
_VALID_CHANNELS = {"bank_a", "agent_osno", "agent_usn", "crypto_v"}


def verify_telegram_init_data(init_data: str, bot_token: str, *, max_age_sec: int = 86400) -> dict[str, Any] | None:
    """Официальная криптографическая проверка подписи Telegram Mini App initData (HMAC-SHA256)."""
    if not init_data or not bot_token:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    except Exception:
        return None

    received_hash = pairs.pop("hash", "")
    if not received_hash:
        return None

    auth_date_raw = pairs.get("auth_date", "0")
    if not auth_date_raw.isdigit():
        return None
    age = int(time.time()) - int(auth_date_raw)
    if age < -300 or age > max_age_sec:
        return None

    data_check_string = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs.keys()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(expected_hash, received_hash):
        return None

    user_raw = pairs.get("user")
    user_obj: dict[str, Any] = {}
    if user_raw:
        try:
            parsed_user = json.loads(user_raw)
            if isinstance(parsed_user, dict):
                user_obj = parsed_user
        except Exception:
            user_obj = {}
    return {"user": user_obj, "auth_date": int(auth_date_raw)}


def _clamp_float(val: Any, default: float, lo: float, hi: float) -> float:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, f))


def _clamp_int(val: Any, default: int, lo: int, hi: int) -> int:
    try:
        i = int(float(val))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, i))


def _build_bootstrap() -> dict[str, Any]:
    rates = asyncio.run(fetch_cbr_rates())
    faq_list = [
        {
            "id": key,
            "title": item["title"],
            "keywords": item["keywords"],
            "answer_html": item["answer"],
        }
        for key, item in FAQ_ITEMS.items()
    ]
    profiles = {
        k: {
            "label": v["label"],
            "short": v["short"],
            "amount_cny": v["amount_cny"],
            "weight_kg": v["weight_kg"],
            "volume_m3": v["volume_m3"],
            "units": v["units"],
            "duty_pct": v["duty_pct"],
            "is_radioelectronics": v["is_radioelectronics"],
            "requires_cz": v["requires_cz"],
        }
        for k, v in CARGO_PROFILES.items()
    }
    return {
        "ok": True,
        "knowledge_date": KNOWLEDGE_DATE,
        "brand": {
            "name": "VedBoten",
            "subtitle": "ВЭД-Агент КНР · 2026",
            "bot_username": "@Vedboten_bot",
            "bot_url": "https://t.me/Vedboten_bot",
            "contact": settings.company_contact,
            "company_name": settings.company_name,
        },
        "rates": {
            "cny": rates.cny,
            "usd": rates.usd,
            "eur": rates.eur,
            "key_rate": rates.key_rate,
            "date": rates.date,
            "source": rates.source,
        },
        "defaults": {
            "agent_fee_pct": settings.default_agent_fee_pct,
            "fx_spread_pct": settings.default_fx_spread_pct,
            "duty_pct": settings.default_duty_pct,
            "spot_kbk": SPOT_KBK_2026,
            "cz_code_gross_rub": CZ_CODE_PRICE_GROSS_2026,
        },
        "regulations": REGULATION_FACTS,
        "cargo_profiles": profiles,
        "contracts": [
            {
                "id": c["id"],
                "short": c["short"],
                "title": c["title"],
                "badge": c["badge"],
                "description": c["description"],
                "counterparty_label": c["counterparty_label"],
                "default_fee_pct": c["default_fee_pct"],
                "clauses": c["clauses"],
            }
            for c in CONTRACT_CATALOG
        ],
        "agent_profile": DEFAULT_AGENT_PROFILE,
        "export_partners": EXPORT_PARTNERS,
        "mp_presets": MP_PRESETS,
        "mp_categories": MP_CATEGORY_TARIFFS_2026,
        "fbo_warehouses": list(FBO_WAREHOUSES.values()),
        "cz_groups": CZ_PRODUCT_GROUPS_2026,
        "faq": faq_list,
    }


def _handle_quote(body: dict[str, Any]) -> dict[str, Any]:
    rates = asyncio.run(fetch_cbr_rates())
    currency = str(body.get("currency") or "CNY").upper()
    if currency not in _VALID_CURRENCIES:
        currency = "CNY"
    tax_mode = str(body.get("tax_mode") or "osno22")
    if tax_mode not in _VALID_TAX_MODES:
        tax_mode = "osno22"
    default_ch = "agent_usn" if tax_mode in ("usn_exempt", "usn5", "usn7") else "agent_osno"
    channel = str(body.get("channel") or default_ch)
    if channel not in _VALID_CHANNELS:
        channel = default_ch

    amount = _clamp_float(body.get("amount"), 500_000.0, 100.0, 1_000_000_000.0)
    freight_rub = _clamp_float(body.get("freight_rub"), 400_000.0, 0.0, 500_000_000.0)
    duty_pct = _clamp_float(body.get("duty_pct"), 10.0, 0.0, 100.0)
    agent_fee_pct = _clamp_float(body.get("agent_fee_pct"), settings.default_agent_fee_pct, 0.0, 25.0)
    fx_spread_pct = _clamp_float(body.get("fx_spread_pct"), settings.default_fx_spread_pct, 0.0, 15.0)
    fx_rate = rates.rate_for(currency)

    inp = QuoteInput(
        amount=amount,
        currency=currency,  # type: ignore[arg-type]
        fx_rate=fx_rate,
        channel=channel,  # type: ignore[arg-type]
        tax_mode=tax_mode,  # type: ignore[arg-type]
        freight_rub=freight_rub,
        duty_pct=duty_pct,
        agent_fee_pct=agent_fee_pct,
        fx_spread_pct=fx_spread_pct,
        key_rate_pct=rates.key_rate,
    )
    res = calculate_import_quote(inp)
    comp = compare_channels_for_client(
        amount=amount,
        currency=currency,  # type: ignore[arg-type]
        fx_rate=fx_rate,
        tax_mode=tax_mode,  # type: ignore[arg-type]
        freight_rub=freight_rub,
        duty_pct=duty_pct,
        agent_fee_pct=agent_fee_pct,
        fx_spread_pct=fx_spread_pct,
    )

    return {
        "ok": True,
        "rates_date": rates.date,
        "fx_rate": fx_rate,
        "tax_label": TAX_META[tax_mode]["label"],  # type: ignore[index]
        "channel_label": CHANNEL_META[channel]["short"],  # type: ignore[index]
        "result": {
            "goods_rub": round(res.goods_rub, 2),
            "spread_rub": round(res.spread_rub, 2),
            "fee_net_rub": round(res.fee_net_rub, 2),
            "agent_vat_rub": round(res.agent_vat_rub, 2),
            "freight_rub": round(res.freight_rub, 2),
            "customs_value_rub": round(res.customs_value_rub, 2),
            "duty_rub": round(res.duty_rub, 2),
            "customs_fee_rub": round(res.customs_fee_rub, 2),
            "import_vat_rate_pct": res.import_vat_rate_pct,
            "import_vat_rub": round(res.import_vat_rub, 2),
            "deductible": res.deductible,
            "cash_out_rub": round(res.cash_out_rub, 2),
            "net_cost_rub": round(res.net_cost_rub, 2),
            "pay_infra_nonrecov_rub": round(res.pay_infra_nonrecov_rub, 2),
            "pay_infra_pct": round(res.pay_infra_pct, 2),
            "need_unk": res.need_unk,
            "st40_delta_duty_rub": round(res.st40_delta_duty_rub, 2),
            "st40_delta_vat_rub": round(res.st40_delta_vat_rub, 2),
        },
        "comparison": [
            {
                "label": lbl,
                "channel": r.input.channel,
                "net_cost_rub": round(r.net_cost_rub, 2),
                "cash_out_rub": round(r.cash_out_rub, 2),
                "pay_infra_nonrecov_rub": round(r.pay_infra_nonrecov_rub, 2),
                "pay_infra_pct": round(r.pay_infra_pct, 2),
            }
            for lbl, r in comp
        ],
    }


def _handle_logistics(body: dict[str, Any]) -> dict[str, Any]:
    rates = asyncio.run(fetch_cbr_rates())
    currency = str(body.get("currency") or "CNY").upper()
    if currency not in _VALID_CURRENCIES:
        currency = "CNY"
    tax_mode = str(body.get("tax_mode") or "osno22")
    if tax_mode not in _VALID_TAX_MODES:
        tax_mode = "osno22"

    amount = _clamp_float(body.get("amount"), 500_000.0, 100.0, 1_000_000_000.0)
    weight_kg = _clamp_float(body.get("weight_kg"), 1_500.0, 1.0, 500_000.0)
    volume_m3 = _clamp_float(body.get("volume_m3"), max(0.2, round(weight_kg / 250.0, 2)), 0.05, 5_000.0)
    units = _clamp_int(body.get("units"), 1_000, 1, 10_000_000)
    duty_pct = _clamp_float(body.get("duty_pct"), 10.0, 0.0, 100.0)
    is_radio = bool(body.get("is_radioelectronics", False))
    requires_cz = bool(body.get("requires_cz", False))
    agent_osno = tax_mode in ("osno22", "osno10", "art150")

    goods_rub = amount * rates.rate_for(currency)
    amount_cny = goods_rub / rates.cny

    routes_out = []
    for route in _ALL_ROUTES:
        freight_usd = _estimate_freight_usd(route, weight_kg, volume_m3)
        svh = 15_000.0 + min(30_000.0, weight_kg * 8.0) if route != "air_svo" else max(12_000.0, weight_kg * 28.54 + 905.0)
        res = calculate_landed_cost(
            LandedCostInput(
                route=route,
                amount_cny=amount_cny,
                weight_kg=weight_kg,
                volume_m3=volume_m3,
                units=units,
                freight_total_usd=freight_usd,
                duty_pct=duty_pct,
                tax_mode=tax_mode,  # type: ignore[arg-type]
                is_radioelectronics=is_radio,
                requires_cz=requires_cz,
                svh_terminal_rub=svh,
                eaeu_broker_svh_rub=35_000.0 if route == "auto_eaeu" else 0.0,
                cert_rub=55_000.0 if is_radio else 25_000.0,
                cny_rate=rates.cny,
                usd_rate=rates.usd,
                agent_fee_pct=settings.default_agent_fee_pct,
                fx_spread_pct=settings.default_fx_spread_pct,
                agent_on_osno=agent_osno,
                key_rate_pct=rates.key_rate,
            )
        )
        routes_out.append({
            "route": res.route,
            "short": ROUTE_META[res.route]["short"],
            "name": res.route_name,
            "days_range": res.days_range,
            "is_eaeu_transit": res.is_eaeu_transit,
            "freight_total_rub": round(res.freight_total_rub, 2),
            "freight_pre_border_rub": round(res.freight_pre_border_rub, 2),
            "duty_rub": round(res.duty_rub, 2),
            "customs_fee_rub": round(res.customs_fee_rub, 2),
            "import_vat_rub": round(res.import_vat_rub, 2),
            "cz_total_rub": round(res.cz_codes_rub + res.cz_label_rub, 2),
            "spot_security_deposit_rub": round(res.spot_security_deposit_rub, 2),
            "cash_out_rub": round(res.cash_out_rub, 2),
            "net_landed_cost_rub": round(res.net_landed_cost_rub, 2),
            "overhead_pct": round(res.overhead_pct_of_goods, 1),
            "cost_per_kg_rub": round(res.cost_per_kg_rub, 2),
            "cost_per_unit_rub": round(res.cost_per_unit_rub, 2),
        })

    best = min(routes_out, key=lambda r: r["net_landed_cost_rub"])
    return {
        "ok": True,
        "rates_date": rates.date,
        "goods_rub": round(goods_rub, 2),
        "amount_cny": round(amount_cny, 2),
        "recommended_route": best["route"],
        "spot_kbk": SPOT_KBK_2026,
        "routes": routes_out,
    }


def _handle_breakeven(body: dict[str, Any]) -> dict[str, Any]:
    revenue = _clamp_float(body.get("revenue_gross_rub"), 50_000_000.0, 100_000.0, 5_000_000_000.0)
    costs = _clamp_float(body.get("vatable_costs_gross_rub"), 30_000_000.0, 10_000.0, revenue * 1.5)
    sales_type = "b2b" if str(body.get("sales_type") or "b2c").lower() == "b2b" else "b2c"
    usn_obj = "d6" if str(body.get("usn_tax_object") or "dr15").lower() == "d6" else "dr15"

    be = calculate_usn_breakeven(
        revenue_gross_rub=revenue,
        vatable_costs_gross_rub=costs,
        sales_type=sales_type,  # type: ignore[arg-type]
        usn_tax_object=usn_obj,  # type: ignore[arg-type]
    )
    curve = []
    for pct in range(10, 95, 5):
        c_val = revenue * (pct / 100.0)
        pt = calculate_usn_breakeven(
            revenue_gross_rub=revenue,
            vatable_costs_gross_rub=c_val,
            sales_type=sales_type,  # type: ignore[arg-type]
            usn_tax_object=usn_obj,  # type: ignore[arg-type]
        )
        curve.append({
            "share_pct": pct,
            "profit_5": round(pt.profit_on_5_rub / 1_000_000.0, 2),
            "profit_7": round(pt.profit_on_7_rub / 1_000_000.0, 2),
            "profit_22": round(pt.profit_on_22_rub / 1_000_000.0, 2),
        })

    return {
        "ok": True,
        "result": {
            "revenue_gross_rub": round(be.revenue_gross_rub, 2),
            "vatable_costs_gross_rub": round(be.vatable_costs_gross_rub, 2),
            "cost_share_pct": round(be.cost_share_pct, 1),
            "be_5_vs_22_pct": round(be.be_5_vs_22_pct, 1),
            "be_7_vs_22_pct": round(be.be_7_vs_22_pct, 1),
            "profit_on_5_rub": round(be.profit_on_5_rub, 2),
            "profit_on_7_rub": round(be.profit_on_7_rub, 2),
            "profit_on_22_rub": round(be.profit_on_22_rub, 2),
            "recommended_rate": be.recommended_rate,
            "rationale": be.rationale,
        },
        "curve": curve,
    }


def _handle_contour(body: dict[str, Any]) -> dict[str, Any]:
    tnved_group = str(body.get("tnved_group") or "clean")
    if tnved_group not in ("clean", "dual", "sanct"):
        tnved_group = "clean"
    china_bank = str(body.get("china_bank") or "big4")
    if china_bank not in ("vtb", "regional", "big4"):
        china_bank = "big4"
    tax_mode = str(body.get("tax_mode") or "osno22")
    if tax_mode not in _VALID_TAX_MODES:
        tax_mode = "osno22"
    amount_rub = _clamp_float(body.get("amount_rub"), 6_000_000.0, 10_000.0, 5_000_000_000.0)
    need_speed = bool(body.get("need_speed", False))

    rec = recommend_payment_contour(
        tnved_group=tnved_group,
        china_bank=china_bank,
        tax_mode=tax_mode,  # type: ignore[arg-type]
        amount_rub=amount_rub,
        need_speed=need_speed,
    )
    return {
        "ok": True,
        "recommendation": {
            "contour_code": rec.contour_code,
            "title": rec.title,
            "risk_level": rec.risk_level,
            "summary": rec.summary,
            "action_items": rec.action_items,
            "warnings": rec.warnings,
        },
    }


def _handle_tnved(body: dict[str, Any]) -> dict[str, Any]:
    query = str(body.get("query") or "").strip()[:120]
    limit = _clamp_int(body.get("limit"), 6, 1, 15)
    hits = lookup_tnved(query, settings.tnved_db_path, limit=limit) if query else []
    return {
        "ok": True,
        "query": query,
        "hits": [
            {
                "code": h.code,
                "title": h.title,
                "duty_rate_raw": h.duty_rate_raw,
                "duty_pct": h.duty_pct,
                "source": h.source,
            }
            for h in hits
        ],
    }


def _handle_lead(body: dict[str, Any]) -> dict[str, Any]:
    contact = str(body.get("contact") or "").strip()[:160]
    if len(contact) < 3:
        return {"ok": False, "error": "Укажите корректный контакт (телефон, Telegram или email)."}

    company_name = str(body.get("company_name") or "").strip()[:160]
    client_inn = re.sub(r"\D+", "", str(body.get("client_inn") or ""))[:12]
    utm_source = re.sub(r"[^a-zA-Z0-9_.\-]", "", str(body.get("utm_source") or ""))[:64]
    utm_campaign = re.sub(r"[^a-zA-Z0-9_.\-]", "", str(body.get("utm_campaign") or ""))[:64]
    comment = str(body.get("comment") or "").strip()[:800]
    currency = str(body.get("currency") or "CNY").upper()[:8]
    tax_mode = str(body.get("tax_mode") or "osno22")[:24]
    amount_raw = body.get("amount")
    amount: float | None = _clamp_float(amount_raw, 0.0, 0.0, 1_000_000_000.0) if amount_raw else None
    partner_name = str(body.get("partner_name") or "").strip()[:120]
    deal_amount_rub = _clamp_float(body.get("deal_amount_rub"), 0.0, 0.0, 100_000_000_000.0)
    commission_rub = _clamp_float(body.get("commission_rub"), 0.0, 0.0, 10_000_000_000.0)

    # Криптографическая проверка Telegram Mini App initData (если отправлено из @Vedboten_bot)
    tg_user_id = 0
    tg_username = ""
    source_channel = "web_site"
    init_data = str(body.get("telegram_init_data") or "").strip()
    verified = verify_telegram_init_data(init_data, settings.bot_token) if init_data else None
    if verified and verified.get("user"):
        u = verified["user"]
        tg_user_id = int(u.get("id") or 0)
        tg_username = str(u.get("username") or "")[:64]
        source_channel = "telegram_mini_app"

    storage = get_storage(
        db_path=settings.db_path,
        supabase_url=settings.supabase_url,
        supabase_service_role_key=settings.supabase_service_role_key,
    )
    lead_id = storage.add_lead(
        tg_user_id=tg_user_id,
        tg_username=tg_username,
        contact=contact,
        company_name=company_name,
        amount=amount,
        currency=currency,
        tax_mode=tax_mode,
        channel=source_channel,
        comment=comment,
        utm_source=utm_source,
        utm_campaign=utm_campaign,
        client_inn=client_inn,
        partner_name=partner_name,
        deal_amount_rub=deal_amount_rub,
        commission_rub=commission_rub,
    )

    # Уведомление админу в Telegram (best-effort, строго с HTML-экранированием + быстрые CRM-кнопки)
    if settings.bot_token:
        badge = "Telegram Mini App" if source_channel == "telegram_mini_app" else "Сайт VedBoten"
        utm_line = f"UTM: <code>{html_lib.escape(utm_source or 'direct')}" + (
            f" / {html_lib.escape(utm_campaign)}" if utm_campaign else ""
        ) + "</code>\n"
        partner_line = (
            f"Партнёр: <b>{html_lib.escape(partner_name)}</b>"
            + (f" | RevShare: <code>{commission_rub:,.0f} ₽</code>" if commission_rub > 0 else "")
            + "\n"
            if partner_name
            else ""
        )
        admin_msg = (
            f"🌐 <b>Новая заявка #{lead_id} ({badge})</b>\n"
            + utm_line
            + partner_line
            + f"Компания: {html_lib.escape(company_name or '—')} | ИНН: <code>{html_lib.escape(client_inn or '—')}</code>\n"
            f"Контакт: {html_lib.escape(contact)}"
            + (f" (@{html_lib.escape(tg_username)})" if tg_username else "")
            + "\n"
            f"Сделка: {html_lib.escape(f'{amount:,.0f} {currency}' if amount else '—')} | {html_lib.escape(tax_mode)}\n"
            f"Комментарий: {html_lib.escape(comment or '—')}"
        )
        reply_markup = {
            "inline_keyboard": [
                [
                    {"text": f"📋 Карточка заявки #{lead_id}", "callback_data": f"adm:lead:{lead_id}"},
                    {"text": "🤝 Фиксация ИНН партнёру", "callback_data": f"adm:card:{lead_id}"},
                ]
            ]
        }
        targets: list[int | str] = list(settings.admin_user_ids)
        if settings.admin_chat_id:
            targets.append(settings.admin_chat_id)
        for target in targets:
            try:
                httpx.post(
                    f"https://api.telegram.org/bot{settings.bot_token}/sendMessage",
                    json={"chat_id": target, "text": admin_msg, "parse_mode": "HTML", "reply_markup": reply_markup},
                    timeout=5.0,
                )
            except Exception as exc:
                logger.warning("Admin notify failed for web lead #%s: %s", lead_id, exc)

    return {"ok": True, "lead_id": lead_id, "source": source_channel}


def _handle_contract(body: dict[str, Any]) -> dict[str, Any]:
    contract_id = str(body.get("contract_id") or "payment_agent").strip()
    currency = str(body.get("currency") or "CNY").upper()
    if currency not in _VALID_CURRENCIES:
        currency = "CNY"
    rates = asyncio.run(fetch_cbr_rates())
    fx_rate = rates.rate_for(currency)
    try:
        filename, docx_bytes, applied_clauses = render_contract_docx(
            contract_id,
            body,
            fx_rate=fx_rate,
            rates_date=rates.date,
        )
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": True,
        "contract_id": contract_id,
        "filename": filename,
        "size_bytes": len(docx_bytes),
        "applied_clauses": applied_clauses,
        "rates_date": rates.date,
        "fx_rate": fx_rate,
        "docx_base64": base64.b64encode(docx_bytes).decode("ascii"),
    }


def _notify_admin_esign(text_html: str) -> None:
    if not settings.bot_token:
        return
    targets: list[int | str] = list(settings.admin_user_ids)
    if settings.admin_chat_id:
        targets.append(settings.admin_chat_id)
    for target in targets:
        try:
            httpx.post(
                f"https://api.telegram.org/bot{settings.bot_token}/sendMessage",
                json={"chat_id": target, "text": text_html, "parse_mode": "HTML"},
                timeout=4.0,
            )
        except Exception as exc:
            logger.warning("Admin e-sign notify failed: %s", exc)


def _handle_sign_create(body: dict[str, Any]) -> dict[str, Any]:
    currency = str(body.get("currency") or "CNY").upper()
    if currency not in _VALID_CURRENCIES:
        currency = "CNY"
    rates = asyncio.run(fetch_cbr_rates())
    fx_rate = rates.rate_for(currency)
    env = create_deal_envelope(body, fx_rate=fx_rate, rates_date=rates.date)

    # Автоматическая запись 3-сторонней сделки в CRM leads, чтобы RevShare и фиксация ИНН не терялись
    crm_lead_id = 0
    deal_rub = round(float(env["amount"]) * fx_rate, 2)
    revshare_rub = round(deal_rub * float(env["revshare_pct"]) / 100.0, 2)
    utm_source = re.sub(r"[^a-zA-Z0-9_.\-]", "", str(body.get("utm_source") or ""))[:64]
    utm_campaign = re.sub(r"[^a-zA-Z0-9_.\-]", "", str(body.get("utm_campaign") or ""))[:64]
    try:
        storage = get_storage(
            db_path=settings.db_path,
            supabase_url=settings.supabase_url,
            supabase_service_role_key=settings.supabase_service_role_key,
        )
        crm_lead_id = storage.add_lead(
            tg_user_id=0,
            tg_username="",
            contact=f"ЭЦП {env['id']} ({env['payer']['director']})",
            company_name=str(env["payer"]["name"])[:160],
            amount=float(env["amount"]),
            currency=str(env["currency"]),
            tax_mode=str(env["tax_mode"]),
            channel="esign_3party",
            comment=f"3-ст. пакет ЭЦП {env['id']} ({env['client_contract_id']}) · RevShare {env['revshare_pct']}%",
            utm_source=utm_source,
            utm_campaign=utm_campaign,
            client_inn=str(env["payer"]["inn"])[:12],
            partner_name=str(env["partner"]["name"])[:120],
            deal_amount_rub=deal_rub,
            commission_rub=revshare_rub,
        )
    except Exception as exc:
        logger.warning("Failed to mirror e-sign envelope %s into leads CRM: %s", env["id"], exc)

    _notify_admin_esign(
        f"✍️ <b>Создан 3-сторонний пакет ЭЦП {html_lib.escape(env['id'])}</b>"
        + (f" (CRM лид <code>#{crm_lead_id}</code>)" if crm_lead_id else "")
        + "\n"
        f"Плательщик: {html_lib.escape(env['payer']['name'])} (ИНН <code>{html_lib.escape(env['payer']['inn'])}</code>)\n"
        f"Партнёр: {html_lib.escape(env['partner']['name'])} (ИНН <code>{html_lib.escape(env['partner']['inn'])}</code>)\n"
        f"Сумма: {env['amount']:,.0f} {html_lib.escape(env['currency'])} ({deal_rub:,.0f} ₽) | "
        f"RevShare: {env['revshare_pct']}% (<b>{revshare_rub:,.0f} ₽</b>)\n"
        f"Наш агентский договор включён автоматически."
    )
    return {"ok": True, "envelope": env, "lead_id": crm_lead_id}


def _handle_sign_get(body: dict[str, Any]) -> dict[str, Any]:
    envelope_id = str(body.get("envelope_id") or "").strip()
    if not envelope_id:
        return {"ok": False, "error": "Не указан envelope_id"}
    store = ESignStore()
    env = store.get(envelope_id)
    if not env:
        return {"ok": False, "error": f"Пакет {envelope_id} не найден"}
    role = str(body.get("role") or "").strip().lower()
    out = _format_public_envelope(env, include_codes=False)
    if role in {"payer", "agent", "partner"}:
        out["role_pep_code"] = generate_pep_code(envelope_id, role)
    return {"ok": True, "envelope": out}


def _handle_sign_list(body: dict[str, Any]) -> dict[str, Any]:
    limit = _clamp_int(body.get("limit"), 10, 1, 30)
    store = ESignStore()
    rows = store.list_recent(limit=limit)
    return {"ok": True, "envelopes": [_format_public_envelope(r, include_codes=False) for r in rows]}


def _handle_sign_execute(body: dict[str, Any], *, ip: str = "", ua: str = "") -> dict[str, Any]:
    envelope_id = str(body.get("envelope_id") or "").strip()
    role = str(body.get("role") or "").strip().lower()
    try:
        env = sign_envelope_role(envelope_id, role, body, ip=ip, user_agent=ua)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    method_lbl = "УКЭП КриптоПро" if body.get("method") == "cades_kep" else "ПЭП 63-ФЗ"
    status_lbl = "✅ ПОЛНОСТЬЮ ПОДПИСАН (3/3)" if env["status"] == "completed" else f"Подписей: {env['signed_count']}/3"
    _notify_admin_esign(
        f"🔐 <b>Подписан пакет {html_lib.escape(env['id'])}</b>\n"
        f"Сторона: <b>{html_lib.escape(role)}</b> ({method_lbl})\n"
        f"Статус: {status_lbl}\n"
        f"Плательщик ИНН: <code>{html_lib.escape(env['payer']['inn'])}</code>"
    )
    return {"ok": True, "envelope": env}


def _handle_sign_download(body: dict[str, Any]) -> dict[str, Any]:
    envelope_id = str(body.get("envelope_id") or "").strip()
    artifact = str(body.get("artifact") or "audit_docx").strip()
    role = str(body.get("role") or "").strip().lower()
    try:
        art = download_envelope_artifact(envelope_id, artifact, role=role)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, **art}


def _handle_partners_quote(body: dict[str, Any]) -> dict[str, Any]:
    rates = asyncio.run(fetch_cbr_rates())
    currency = str(body.get("currency") or "CNY").upper()
    if currency not in _VALID_CURRENCIES:
        currency = "CNY"
    amount = _clamp_float(body.get("amount"), 200_000.0, 100.0, 1_000_000_000.0)
    amount_cny = amount if currency == "CNY" else (amount * rates.rate_for(currency) / max(0.01, rates.cny))
    tax_mode = str(body.get("tax_mode") or "osno22")
    if tax_mode not in _VALID_TAX_MODES:
        tax_mode = "osno22"
    route_raw = str(body.get("route") or "direct_rail")
    route: RouteCode = route_raw if route_raw in _ALL_ROUTES else "direct_rail"  # type: ignore[assignment]
    weight_kg = _clamp_float(body.get("weight_kg"), 1500.0, 1.0, 1_000_000.0)
    volume_m3 = _clamp_float(body.get("volume_m3"), 6.0, 0.05, 50_000.0)
    units = _clamp_int(body.get("units"), 1000, 1, 100_000_000)
    duty_pct = _clamp_float(body.get("duty_pct"), 10.0, 0.0, 100.0)

    quotes = calculate_partner_quotes(
        amount_cny=amount_cny,
        cny_rate=rates.cny,
        usd_rate=rates.usd,
        weight_kg=weight_kg,
        volume_m3=volume_m3,
        units=units,
        duty_pct=duty_pct,
        tax_mode=tax_mode,
        route=route,
        is_radioelectronics=bool(body.get("is_radioelectronics", False)),
        requires_cz=bool(body.get("requires_cz", False)),
    )
    return {
        "ok": True,
        "rates_date": rates.date,
        "amount_cny": round(amount_cny, 2),
        "quotes": quotes,
    }


def _handle_unit_economics(body: dict[str, Any]) -> dict[str, Any]:
    retail_price = _clamp_float(body.get("retail_price_rub"), 1490.0, 10.0, 5_000_000.0)
    net_cost = _clamp_float(body.get("net_landed_cost_per_unit_rub"), 450.0, 1.0, 5_000_000.0)
    cash_cost = _clamp_float(body.get("cash_out_per_unit_rub"), net_cost, 1.0, 5_000_000.0)
    units = _clamp_int(body.get("units"), 1000, 1, 100_000_000)
    tax_mode = str(body.get("tax_mode") or "osno22")
    if tax_mode not in _VALID_TAX_MODES:
        tax_mode = "osno22"

    buyout_raw = body.get("buyout_pct")
    drr_raw = body.get("drr_pct")
    comm_raw = body.get("commission_override_pct")

    buyout_pct = _clamp_float(buyout_raw, 85.0, 15.0, 100.0) if buyout_raw not in (None, "") else None
    drr_pct = _clamp_float(drr_raw, 8.0, 0.0, 60.0) if drr_raw not in (None, "") else None
    comm_ov = _clamp_float(comm_raw, 19.5, 1.0, 60.0) if comm_raw not in (None, "") else None

    results = compare_marketplaces(
        retail_price_rub=retail_price,
        net_landed_cost_per_unit_rub=net_cost,
        cash_out_per_unit_rub=cash_cost,
        units=units,
        tax_mode=tax_mode,
        buyout_pct=buyout_pct,
        drr_pct=drr_pct,
        commission_override_pct=comm_ov,
    )
    return {
        "ok": True,
        "recommended_preset": results[0].preset,
        "results": [r.to_dict() for r in results],
    }


def _handle_mp_fetch_readonly(body: dict[str, Any]) -> dict[str, Any]:
    """Read-Only загрузка SKU и живых тарифов из Ozon / WB API (ключи НЕ сохраняются)."""
    marketplace = str(body.get("marketplace") or "ozon").strip().lower()
    api_key = str(body.get("api_key") or "").strip()
    client_id = str(body.get("client_id") or "").strip()
    limit = _clamp_int(body.get("limit"), 15, 1, 50)
    try:
        skus = fetch_marketplace_readonly(
            marketplace=marketplace,
            api_key=api_key,
            client_id=client_id,
            limit=limit,
        )
    except MarketplaceAdapterError as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": True,
        "marketplace": marketplace,
        "read_only": True,
        "count": len(skus),
        "skus": skus,
    }


def _handle_fbo_packing_list(body: dict[str, Any]) -> dict[str, Any]:
    inp = FboPackingInput(
        sku_title=str(body.get("sku_title") or "Товар из КНР (1688)")[:120],
        vendor_code=str(body.get("vendor_code") or "SKU-CN-001")[:60],
        barcode=str(body.get("barcode") or "4600000000017")[:40],
        hs_code=str(body.get("hs_code") or "3924 90 000 9")[:30],
        partner_name=str(body.get("partner_name") or "WhiteRoute (ООО «ВАЙТРОАД»)")[:120],
        warehouse_id=str(body.get("warehouse_id") or "wb_koledino")[:40],
        total_units=_clamp_int(body.get("total_units"), 1000, 1, 10_000_000),
        units_per_box=_clamp_int(body.get("units_per_box"), 50, 1, 100_000),
        box_length_cm=_clamp_float(body.get("box_length_cm"), 60.0, 5.0, 300.0),
        box_width_cm=_clamp_float(body.get("box_width_cm"), 40.0, 5.0, 300.0),
        box_height_cm=_clamp_float(body.get("box_height_cm"), 40.0, 5.0, 300.0),
        box_gross_kg=_clamp_float(body.get("box_gross_kg"), 12.0, 0.5, 500.0),
        requires_cz=bool(body.get("requires_cz", False)),
        cn_labeling_rub_per_unit=_clamp_float(body.get("cn_labeling_rub_per_unit"), 6.0, 0.0, 200.0),
    )
    res = calculate_fbo_packing(inp)
    include_xlsx = bool(body.get("include_xlsx", False))
    out: dict[str, Any] = {"ok": True, "packing": res.to_dict()}
    if include_xlsx:
        fname, xbytes = build_fbo_packing_xlsx(inp, res)
        out["filename"] = fname
        out["size_bytes"] = len(xbytes)
        out["xlsx_base64"] = base64.b64encode(xbytes).decode("ascii")
    return out


def _handle_cz_auth_key(body: dict[str, Any]) -> dict[str, Any]:
    try:
        ch = get_auth_challenge(sandbox=bool(body.get("sandbox", False)))
        return {"ok": True, **ch}
    except ChestnyZnakError as exc:
        return {"ok": False, "error": str(exc)}


def _handle_cz_auth_signin(body: dict[str, Any]) -> dict[str, Any]:
    try:
        res = exchange_signed_challenge(
            uuid=str(body.get("uuid") or ""),
            signed_data_b64=str(body.get("signed_data_b64") or ""),
            inn=str(body.get("inn") or ""),
            sandbox=bool(body.get("sandbox", False)),
        )
        return {"ok": True, **res}
    except ChestnyZnakError as exc:
        return {"ok": False, "error": str(exc)}


def _handle_cz_cises_info(body: dict[str, Any]) -> dict[str, Any]:
    raw_cises = body.get("cises")
    if isinstance(raw_cises, str):
        cises = [line.strip() for line in raw_cises.splitlines() if line.strip()]
    elif isinstance(raw_cises, list):
        cises = [str(c).strip() for c in raw_cises if str(c).strip()]
    else:
        cises = []
    try:
        items = check_cises_status(
            token=str(body.get("token") or ""),
            cises=cises,
            product_group=str(body.get("product_group") or ""),
            sandbox=bool(body.get("sandbox", False)),
        )
        return {"ok": True, "count": len(items), "items": items}
    except ChestnyZnakError as exc:
        return {"ok": False, "error": str(exc)}


def _handle_cz_order_spec(body: dict[str, Any]) -> dict[str, Any]:
    inp = CzImportOrderInput(
        product_group=str(body.get("product_group") or "lp")[:30],
        gtin=str(body.get("gtin") or "04600000000017")[:20],
        quantity=_clamp_int(body.get("quantity"), 1000, 1, 1_000_000),
        importer_inn=str(body.get("importer_inn") or "7700000000")[:15],
        tnved_code=str(body.get("tnved_code") or "6109100000")[:20],
        sku_title=str(body.get("sku_title") or "Товар из КНР (1688)")[:120],
        partner_warehouse=str(body.get("partner_warehouse") or "WhiteRoute · Иу / Гуанчжоу (КНР)")[:120],
        declaration_number=str(body.get("declaration_number") or "10013160/000000/0000000")[:40],
    )
    return {"ok": True, "spec": build_import_km_order_spec(inp)}


def _handle_card_draft_build(body: dict[str, Any]) -> dict[str, Any]:
    inp = CardDraftInput(
        title=str(body.get("title") or "Товар из КНР для WB и Ozon")[:240],
        brand=str(body.get("brand") or "Нет бренда")[:60],
        vendor_code=str(body.get("vendor_code") or "SKU-CN-001")[:40],
        barcode=str(body.get("barcode") or "4600000000017")[:20],
        category_name=str(body.get("category_name") or "Дом, кухня и хранение")[:80],
        tnved_code=str(body.get("tnved_code") or "3924900009")[:20],
        retail_price_rub=_clamp_float(body.get("retail_price_rub"), 1290.0, 10.0, 10_000_000.0),
        old_price_rub=_clamp_float(body.get("old_price_rub"), 0.0, 0.0, 20_000_000.0),
        tax_mode=str(body.get("tax_mode") or "osno22")[:20],
        length_cm=_clamp_float(body.get("length_cm"), 30.0, 1.0, 300.0),
        width_cm=_clamp_float(body.get("width_cm"), 20.0, 1.0, 300.0),
        height_cm=_clamp_float(body.get("height_cm"), 10.0, 1.0, 300.0),
        weight_gross_g=_clamp_int(body.get("weight_gross_g"), 450, 10, 200_000),
        description=str(body.get("description") or "")[:2000],
        country_of_origin=str(body.get("country_of_origin") or "Китай")[:40],
        requires_cz=bool(body.get("requires_cz", False)),
    )
    draft = build_card_drafts(inp)
    out: dict[str, Any] = {"ok": True, "draft": draft}
    if bool(body.get("include_xlsx", False)):
        fname, xbytes = build_card_drafts_xlsx(draft)
        out["filename"] = fname
        out["size_bytes"] = len(xbytes)
        out["xlsx_base64"] = base64.b64encode(xbytes).decode("ascii")
    return out


def _handle_rf_price_compare(body: dict[str, Any]) -> dict[str, Any]:
    query = str(body.get("query") or "").strip()[:160]
    if not query:
        return {"ok": False, "error": "Укажите название товара для сравнения цен в РФ."}
    limit_per_mp = _clamp_int(body.get("limit"), 12, 1, 25)
    manual_offers = body.get("manual_offers") if isinstance(body.get("manual_offers"), list) else None
    client_offers = body.get("client_offers") if isinstance(body.get("client_offers"), list) else None
    report = asyncio.run(
        compare_rf_marketplaces(
            query,
            limit_per_mp=limit_per_mp,
            manual_offers=manual_offers,
            client_offers=client_offers,
        )
    )
    return {"ok": True, "report": report}


def _handle_sourcing_1688_compare(body: dict[str, Any]) -> dict[str, Any]:
    rates = asyncio.run(fetch_cbr_rates())
    extra = body.get("extra_candidates") if isinstance(body.get("extra_candidates"), list) else None
    report = asyncio.run(
        compare_1688_sourcing(
            source_url=str(body.get("source_url") or "")[:500],
            image_url=str(body.get("image_url") or "")[:500],
            keyword=str(body.get("keyword") or "")[:160],
            base_qty=_clamp_int(body.get("base_qty"), 500, 1, 10_000_000),
            cny_rate=float(rates.rate_for("CNY")),
            usd_rate=float(rates.rate_for("USD")),
            dataxapi_key=str(body.get("dataxapi_key") or "").strip(),
            extra_candidates=extra,
        )
    )
    return {"ok": True, "report": report}


def _resolve_cors_origin(req_origin: str) -> str | None:
    if not req_origin:
        return None
    allowed = set()
    pub = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if pub:
        allowed.add(pub)
    allowed.add("https://ved-china-agent-bot.vercel.app")
    parsed = urlparse(req_origin)
    if req_origin.rstrip("/") in allowed:
        return req_origin.rstrip("/")
    if parsed.hostname in ("localhost", "127.0.0.1"):
        return req_origin.rstrip("/")
    return None


class handler(BaseHTTPRequestHandler):
    def _reply(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        origin = _resolve_cors_origin(self.headers.get("Origin", ""))
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        origin = _resolve_cors_origin(self.headers.get("Origin", ""))
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self) -> None:
        try:
            self._reply(200, _build_bootstrap())
        except Exception as exc:
            logger.exception("Web API GET error: %s", exc)
            self._reply(500, {"ok": False, "error": "Internal error"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0 or length > MAX_BODY_BYTES:
            self._reply(400, {"ok": False, "error": "Invalid body length"})
            return
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError("JSON body must be an object")
        except Exception:
            self._reply(400, {"ok": False, "error": "Invalid JSON"})
            return

        action = str(body.get("action") or "").strip().lower()
        if action == "sign_execute":
            ip = (self.headers.get("X-Forwarded-For") or self.client_address[0] or "").split(",")[0].strip()
            ua = self.headers.get("User-Agent") or ""
            try:
                res = _handle_sign_execute(body, ip=ip, ua=ua)
                self._reply(200 if res.get("ok", True) else 400, res)
            except Exception as exc:
                logger.exception("Web API POST sign_execute error: %s", exc)
                self._reply(500, {"ok": False, "error": "Signing error"})
            return

        handlers_map = {
            "quote": _handle_quote,
            "logistics": _handle_logistics,
            "breakeven": _handle_breakeven,
            "contour": _handle_contour,
            "tnved": _handle_tnved,
            "lead": _handle_lead,
            "contract": _handle_contract,
            "sign_create": _handle_sign_create,
            "sign_get": _handle_sign_get,
            "sign_list": _handle_sign_list,
            "sign_download": _handle_sign_download,
            "partners_quote": _handle_partners_quote,
            "unit_economics": _handle_unit_economics,
            "mp_fetch_readonly": _handle_mp_fetch_readonly,
            "fbo_packing_list": _handle_fbo_packing_list,
            "cz_auth_key": _handle_cz_auth_key,
            "cz_auth_signin": _handle_cz_auth_signin,
            "cz_cises_info": _handle_cz_cises_info,
            "cz_order_spec": _handle_cz_order_spec,
            "card_draft_build": _handle_card_draft_build,
            "rf_price_compare": _handle_rf_price_compare,
            "sourcing_1688_compare": _handle_sourcing_1688_compare,
        }
        fn = handlers_map.get(action)
        if not fn:
            self._reply(400, {"ok": False, "error": f"Unknown action: {action}"})
            return

        try:
            res = fn(body)
            status = 200 if res.get("ok", True) else 400
            self._reply(status, res)
        except Exception as exc:
            logger.exception("Web API POST %s error: %s", action, exc)
            self._reply(500, {"ok": False, "error": "Calculation error"})
