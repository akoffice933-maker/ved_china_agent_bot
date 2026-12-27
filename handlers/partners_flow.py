"""Сценарий расчёта и выбора экспорт-партнёра КНР (шорт-лист 5 операторов + переход на ЭЦП + обогащение лида)."""
from __future__ import annotations

import html
import os
import re
from typing import Any
from urllib.parse import urlencode

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from config import settings
from core.cbr_rates import fetch_cbr_rates
from core.partners import (
    PARTNERS_BY_ID,
    calculate_partner_quotes,
    format_partner_card_html,
    format_partners_comparison_html,
)
from core.storage import Storage
from keyboards.menus import BTN_PARTNERS, admin_lead_alert_kb, cancel_kb

router = Router()


class PartnerLeadEnrichFSM(StatesGroup):
    waiting_contact_inn = State()


def _public_base() -> str:
    return (os.getenv("PUBLIC_BASE_URL", "").strip() or "https://ved-china-agent-bot.vercel.app").rstrip("/")


def _build_esign_url(
    *,
    partner_id: str | None = None,
    amount_cny: float | None = None,
    tax_mode: str | None = None,
    utm_source: str = "",
    utm_campaign: str = "",
) -> str:
    params: dict[str, str] = {"tab": "esign"}
    if partner_id:
        params["partner"] = partner_id
    if amount_cny and amount_cny > 0:
        params["amount"] = str(int(round(amount_cny)))
        params["currency"] = "CNY"
    if tax_mode:
        params["tax_mode"] = tax_mode
    if utm_source:
        params["utm_source"] = utm_source
    if utm_campaign:
        params["utm_campaign"] = utm_campaign
    return f"{_public_base()}/?{urlencode(params)}"


def _partners_list_kb(
    quotes: list[dict[str, Any]],
    *,
    amount_cny: float,
    tax_mode: str,
    utm_source: str = "",
    utm_campaign: str = "",
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for idx, q in enumerate(quotes, start=1):
        star = "🏆 " if q["is_cheapest"] else ""
        rows.append([
            InlineKeyboardButton(
                text=f"{star}{idx}. {q['short']} — {q['cost_per_unit_rub']:,.2f} ₽/шт.",
                callback_data=f"ptr:pick:{q['partner_id']}",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text="✍️ Открыть 3-сторонний ЭЦП (наш договор встроен)",
            web_app=WebAppInfo(
                url=_build_esign_url(
                    amount_cny=amount_cny,
                    tax_mode=tax_mode,
                    utm_source=utm_source,
                    utm_campaign=utm_campaign,
                )
            ),
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _partner_card_kb(
    partner_id: str,
    amount_cny: float,
    *,
    tax_mode: str = "osno22",
    utm_source: str = "",
    utm_campaign: str = "",
) -> InlineKeyboardMarkup:
    p = PARTNERS_BY_ID[partner_id]
    esign_url = _build_esign_url(
        partner_id=partner_id,
        amount_cny=amount_cny,
        tax_mode=tax_mode,
        utm_source=utm_source,
        utm_campaign=utm_campaign,
    )
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="📊 Прибыль на WB / Ozon (юнит-экономика)",
                callback_data=f"ue:partner:{partner_id}",
            )
        ],
        [
            InlineKeyboardButton(
                text=f"✍️ Подписать 3-сторонний договор ЭЦП ({p['short']})",
                web_app=WebAppInfo(url=esign_url),
            )
        ],
        [
            InlineKeyboardButton(
                text=f"📞 Закрепить заявку за {p['short']}",
                callback_data=f"ptr:lead:{partner_id}",
            )
        ],
        [InlineKeyboardButton(text="⬅️ Назад к сравнению 5 партнёров", callback_data="ptr:back")],
    ])


def _ctx_from_link(data: dict[str, Any], rates: Any) -> dict[str, Any] | None:
    ov = data.get("last_link_overrides")
    prod = data.get("last_link_product")
    if isinstance(ov, dict) and ov.get("unit_price") and ov.get("qty"):
        cur = str(ov.get("currency") or "CNY").upper()
        qty = max(1, int(ov.get("qty") or 100))
        total_orig = float(ov["unit_price"]) * qty
        amt_cny = total_orig if cur == "CNY" else (total_orig * rates.rate_for(cur) / max(0.01, rates.cny))
        w_kg = max(10.0, float(ov.get("unit_weight_kg") or 0.3) * qty)
        vol_m3 = max(0.5, round(w_kg / 180.0, 2))
        title = (prod.get("title") if isinstance(prod, dict) else "") or "Товар по ссылке 1688"
        return {
            "title": str(title)[:70],
            "amount_cny": max(1000.0, amt_cny),
            "weight_kg": w_kg,
            "volume_m3": vol_m3,
            "units": qty,
            "duty_pct": float(ov.get("duty_pct") or 10.0),
            "tax_mode": str(ov.get("tax_mode") or "osno22"),
            "route": "direct_rail",
            "is_radioelectronics": bool(ov.get("is_radioelectronics", False)),
            "requires_cz": bool(ov.get("requires_cz", False)),
        }
    return None


def _ctx_from_logistics(data: dict[str, Any], rates: Any) -> dict[str, Any] | None:
    logc = data.get("last_custom_logistics")
    if isinstance(logc, dict) and logc.get("amount"):
        cur = str(logc.get("currency") or "CNY").upper()
        amt = float(logc.get("amount") or 300_000.0)
        amt_cny = amt if cur == "CNY" else (amt * rates.rate_for(cur) / max(0.01, rates.cny))
        return {
            "title": f"Своя партия {amt:,.0f} {cur}",
            "amount_cny": max(1000.0, amt_cny),
            "weight_kg": float(logc.get("weight_kg") or 1500.0),
            "volume_m3": float(logc.get("volume_m3") or 6.0),
            "units": int(logc.get("units") or 1000),
            "duty_pct": float(logc.get("duty_pct") or 10.0),
            "tax_mode": str(logc.get("tax_mode") or "osno22"),
            "route": "direct_rail",
            "is_radioelectronics": bool(logc.get("is_radioelectronics", False)),
            "requires_cz": bool(logc.get("requires_cz", False)),
        }
    return None


def _ctx_from_quote(data: dict[str, Any], rates: Any) -> dict[str, Any] | None:
    q = data.get("last_quote_input")
    if isinstance(q, dict) and q.get("amount"):
        cur = str(q.get("currency") or "CNY").upper()
        amt = float(q.get("amount") or 500_000.0)
        amt_cny = amt if cur == "CNY" else (amt * rates.rate_for(cur) / max(0.01, rates.cny))
        return {
            "title": f"Инвойс {amt:,.0f} {cur}",
            "amount_cny": max(1000.0, amt_cny),
            "weight_kg": 1500.0,
            "volume_m3": 6.0,
            "units": 1000,
            "duty_pct": float(q.get("duty_pct") or 10.0),
            "tax_mode": str(q.get("tax_mode") or "osno22"),
            "route": "direct_rail",
            "is_radioelectronics": False,
            "requires_cz": False,
        }
    return None


def _extract_shipment_context(data: dict[str, Any], rates: Any) -> dict[str, Any]:
    """Извлекает параметры САМОГО СВЕЖЕГО расчёта пользователя из FSM (по last_calc_source)."""
    extractors = {
        "link": _ctx_from_link,
        "logistics": _ctx_from_logistics,
        "quote": _ctx_from_quote,
    }
    preferred = str(data.get("last_calc_source") or "").strip().lower()
    order = ([preferred] if preferred in extractors else []) + [
        k for k in ("link", "logistics", "quote") if k != preferred
    ]
    for key in order:
        ctx = extractors[key](data, rates)
        if ctx is not None:
            return ctx

    # Эталонная партия по умолчанию (1688 / 100 000 CNY)
    return {
        "title": "Эталонная партия 1688 (LCL 1,5 т / 6 м³)",
        "amount_cny": 100_000.0,
        "weight_kg": 1500.0,
        "volume_m3": 6.0,
        "units": 1000,
        "duty_pct": 10.0,
        "tax_mode": "osno22",
        "route": "direct_rail",
        "is_radioelectronics": False,
        "requires_cz": False,
    }


async def _send_partners_overview(target_msg: Message, state: FSMContext) -> None:
    rates = await fetch_cbr_rates()
    data = await state.get_data()
    ctx = _extract_shipment_context(data, rates)
    quotes = calculate_partner_quotes(
        amount_cny=ctx["amount_cny"],
        cny_rate=rates.cny,
        usd_rate=rates.usd,
        weight_kg=ctx["weight_kg"],
        volume_m3=ctx["volume_m3"],
        units=ctx["units"],
        duty_pct=ctx["duty_pct"],
        tax_mode=ctx["tax_mode"],
        route=ctx["route"],  # type: ignore[arg-type]
        is_radioelectronics=ctx["is_radioelectronics"],
        requires_cz=ctx["requires_cz"],
    )
    await state.update_data(last_partner_quotes=quotes, last_partner_ctx=ctx)
    text = format_partners_comparison_html(
        quotes,
        title=ctx["title"],
        amount_cny=ctx["amount_cny"],
        units=ctx["units"],
        weight_kg=ctx["weight_kg"],
        volume_m3=ctx["volume_m3"],
        tax_mode=ctx["tax_mode"],
        rates_date=rates.date,
    )
    await target_msg.answer(
        text,
        parse_mode="HTML",
        reply_markup=_partners_list_kb(
            quotes,
            amount_cny=float(ctx["amount_cny"]),
            tax_mode=str(ctx["tax_mode"]),
            utm_source=str(data.get("utm_source") or ""),
            utm_campaign=str(data.get("utm_campaign") or ""),
        ),
    )


@router.message(Command("partners"))
@router.message(F.text == BTN_PARTNERS)
async def cmd_partners(message: Message, state: FSMContext) -> None:
    await _send_partners_overview(message, state)


@router.callback_query(F.data.in_({"ptr:open", "ptr:back"}))
async def cb_open_partners(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await _send_partners_overview(cb.message, state)


@router.callback_query(F.data.startswith("ptr:pick:"))
async def cb_pick_partner(cb: CallbackQuery, state: FSMContext) -> None:
    pid = cb.data.split(":", 2)[2]
    if pid not in PARTNERS_BY_ID:
        await cb.answer("Партнёр не найден", show_alert=True)
        return
    await cb.answer()
    data = await state.get_data()
    quotes = data.get("last_partner_quotes")
    ctx = data.get("last_partner_ctx")
    if not quotes or not ctx:
        rates = await fetch_cbr_rates()
        ctx = _extract_shipment_context(data, rates)
        quotes = calculate_partner_quotes(
            amount_cny=ctx["amount_cny"],
            cny_rate=rates.cny,
            usd_rate=rates.usd,
            weight_kg=ctx["weight_kg"],
            volume_m3=ctx["volume_m3"],
            units=ctx["units"],
            duty_pct=ctx["duty_pct"],
            tax_mode=ctx["tax_mode"],
        )
        await state.update_data(last_partner_quotes=quotes, last_partner_ctx=ctx)

    quote = next((q for q in quotes if q["partner_id"] == pid), quotes[0])
    await cb.message.answer(
        format_partner_card_html(quote),
        parse_mode="HTML",
        reply_markup=_partner_card_kb(
            pid,
            float(ctx["amount_cny"]),
            tax_mode=str(ctx.get("tax_mode") or "osno22"),
            utm_source=str(data.get("utm_source") or ""),
            utm_campaign=str(data.get("utm_campaign") or ""),
        ),
    )


@router.callback_query(F.data.startswith("ptr:lead:"))
async def cb_partner_lead(cb: CallbackQuery, state: FSMContext, storage: Storage) -> None:
    pid = cb.data.split(":", 2)[2]
    p = PARTNERS_BY_ID.get(pid)
    if not p:
        await cb.answer("Партнёр не найден", show_alert=True)
        return
    await cb.answer("Заявка закреплена за партнёром!")
    data = await state.get_data()
    ctx = data.get("last_partner_ctx") or {}
    quotes = data.get("last_partner_quotes") or []
    quote = next((q for q in quotes if q.get("partner_id") == pid), {})
    utm_src = str(data.get("utm_source") or "")
    utm_cmp = str(data.get("utm_campaign") or "")
    user = cb.from_user
    deal_rub = float(quote.get("goods_rub") or 0.0)
    comm_rub = float(quote.get("vedboten_revshare_rub") or quote.get("revshare_rub") or 0.0)

    lead_id = storage.add_lead(
        tg_user_id=user.id,
        tg_username=user.username or "",
        contact=f"@{user.username}" if user.username else f"tg_id:{user.id}",
        company_name=str(ctx.get("title") or "Заявка через экспорт-партнёра КНР"),
        amount=float(ctx.get("amount_cny") or 0.0),
        currency="CNY",
        tax_mode=str(ctx.get("tax_mode") or "osno22"),
        channel=f"export_partner:{pid}",
        comment=f"Выбран экспорт-партнёр КНР: {p['name']} ({p['fts_license']})",
        utm_source=utm_src,
        utm_campaign=utm_cmp,
        partner_name=p["name"],
        deal_amount_rub=round(deal_rub, 2),
        commission_rub=round(comm_rub, 2),
    )

    esign_url = _build_esign_url(
        partner_id=pid,
        amount_cny=float(ctx.get("amount_cny") or 0.0),
        tax_mode=str(ctx.get("tax_mode") or "osno22"),
        utm_source=utm_src,
        utm_campaign=utm_cmp,
    )
    confirm_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"📱 Добавить телефон и ИНН к заявке #{lead_id}", callback_data=f"ptr:enrich:{lead_id}")],
        [InlineKeyboardButton(text="✍️ Подписать 3-сторонний договор ЭЦП", web_app=WebAppInfo(url=esign_url))],
    ])
    await cb.message.answer(
        f"✅ <b>Заявка #{lead_id} закреплена за партнёром {html.escape(p['name'])}!</b>\n\n"
        f"• Контур: {html.escape(p['cn_hubs'])}\n"
        f"• Чтобы менеджер и партнёр могли закрепить за вами условия по ИНН (24 ч.) и оперативно связаться, "
        f"добавьте телефон / ИНН одной кнопкой ниже или сразу откройте 3-сторонний ЭЦП.",
        parse_mode="HTML",
        reply_markup=confirm_kb,
    )

    admin_text = (
        f"🤝 <b>Новая заявка #{lead_id} через экспорт-партнёра КНР</b>\n"
        f"Партнёр: <b>{html.escape(p['name'])}</b>\n"
        f"Клиент: @{html.escape(user.username or str(user.id))} (ID <code>{user.id}</code>)\n"
        f"Товар: {html.escape(str(ctx.get('title') or '—'))} | {float(ctx.get('amount_cny') or 0):,.0f} CNY\n"
        f"Оборот: <code>{deal_rub:,.0f} ₽</code> | RevShare: <b>{comm_rub:,.0f} ₽</b>"
    )
    for target in list(settings.admin_user_ids) + ([settings.admin_chat_id] if settings.admin_chat_id else []):
        try:
            await cb.bot.send_message(
                target,
                admin_text,
                parse_mode="HTML",
                reply_markup=admin_lead_alert_kb(lead_id),
            )
        except Exception:
            pass


@router.callback_query(F.data.startswith("ptr:enrich:"))
async def cb_partner_lead_enrich(cb: CallbackQuery, state: FSMContext) -> None:
    lead_id = int(cb.data.split(":", 2)[2])
    await cb.answer()
    await state.set_state(PartnerLeadEnrichFSM.waiting_contact_inn)
    await state.update_data(enrich_lead_id=lead_id)
    await cb.message.answer(
        f"📱 <b>Дополнение заявки #{lead_id}</b>\n\n"
        "Пришлите в одном сообщении ваш <b>телефон</b>, <b>название ООО/ИП</b> и <b>ИНН</b> "
        "(например: <code>+7 999 123-45-67, ООО Альфа-Импорт, ИНН 7701234567</code>):",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )


@router.message(PartnerLeadEnrichFSM.waiting_contact_inn)
async def handle_partner_lead_enrich(message: Message, state: FSMContext, storage: Storage) -> None:
    raw = (message.text or "").strip()
    if len(raw) < 3:
        await message.answer("Укажите телефон / компанию / ИНН или нажмите /cancel.")
        return
    data = await state.get_data()
    lead_id = int(data.get("enrich_lead_id") or 0)
    inn_match = re.search(r"\b(\d{10}|\d{12})\b", raw)
    client_inn = inn_match.group(1) if inn_match else None
    storage.update_lead_details(lead_id, contact=raw[:160], client_inn=client_inn)
    await state.set_state(None)
    await message.answer(
        f"✅ Данные добавлены в заявку <b>#{lead_id}</b>"
        + (f" (ИНН <code>{client_inn}</code> зафиксирован)" if client_inn else "")
        + "! Менеджер уже видит обновление.",
        parse_mode="HTML",
    )
    admin_upd = (
        f"📎 <b>Обновление заявки #{lead_id} (контакт / ИНН)</b>\n"
        f"Данные: {html.escape(raw[:200])}"
        + (f"\nИНН: <code>{client_inn}</code>" if client_inn else "")
    )
    for target in list(settings.admin_user_ids) + ([settings.admin_chat_id] if settings.admin_chat_id else []):
        try:
            await message.bot.send_message(
                target,
                admin_upd,
                parse_mode="HTML",
                reply_markup=admin_lead_alert_kb(lead_id),
            )
        except Exception:
            pass
