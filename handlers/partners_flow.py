"""Сценарий расчёта и выбора экспорт-партнёра КНР (шорт-лист 5 операторов + переход на ЭЦП)."""
from __future__ import annotations

import html
import os
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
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
from keyboards.menus import BTN_PARTNERS

router = Router()


def _public_base() -> str:
    return (os.getenv("PUBLIC_BASE_URL", "").strip() or "https://ved-china-agent-bot.vercel.app").rstrip("/")


def _partners_list_kb(quotes: list[dict[str, Any]]) -> InlineKeyboardMarkup:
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
            web_app=WebAppInfo(url=f"{_public_base()}/?tab=esign"),
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _partner_card_kb(partner_id: str, amount_cny: float) -> InlineKeyboardMarkup:
    p = PARTNERS_BY_ID[partner_id]
    esign_url = f"{_public_base()}/?tab=esign&partner={partner_id}&amount={int(round(amount_cny))}"
    return InlineKeyboardMarkup(inline_keyboard=[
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


def _extract_shipment_context(data: dict[str, Any], rates: Any) -> dict[str, Any]:
    """Извлекает параметры последнего расчёта пользователя из FSM (ссылка / логистика / КП)."""
    # 1. Расчёт по ссылке (link_flow: last_link_product + last_link_overrides)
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

    # 2. Кастомная логистика (logistics_flow: last_custom_logistics)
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

    # 3. Платёжный калькулятор (calc_flow: last_quote_input)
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

    # 4. Эталонная партия по умолчанию (1688 / 100 000 CNY)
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
    await target_msg.answer(text, parse_mode="HTML", reply_markup=_partners_list_kb(quotes))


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
        reply_markup=_partner_card_kb(pid, float(ctx["amount_cny"])),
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
    utm_src = str(data.get("utm_source") or "")
    utm_cmp = str(data.get("utm_campaign") or "")
    user = cb.from_user
    lead_id = storage.add_lead(
        tg_user_id=user.id,
        tg_username=user.username or "",
        contact=f"@{user.username}" if user.username else str(user.id),
        company_name=str(ctx.get("title") or "Заявка через экспорт-партнёра КНР"),
        amount=float(ctx.get("amount_cny") or 0.0),
        currency="CNY",
        tax_mode=str(ctx.get("tax_mode") or "osno22"),
        channel=f"export_partner:{pid}",
        comment=f"Выбран экспорт-партнёр КНР: {p['name']} ({p['fts_license']})",
        utm_source=utm_src,
        utm_campaign=utm_cmp,
        partner_name=p["name"],
    )
    await cb.message.answer(
        f"✅ <b>Заявка #{lead_id} закреплена за партнёром {html.escape(p['name'])}!</b>\n\n"
        f"• Контур: {html.escape(p['cn_hubs'])}\n"
        f"• Чтобы сразу подписать наш агентский договор + клиентский ВЭД-договор по ЭЦП, "
        f"нажмите кнопку выше или откройте <code>/?tab=esign&amp;partner={pid}</code>.",
        parse_mode="HTML",
    )
    # Уведомление админу
    admin_text = (
        f"🤝 <b>Новая заявка #{lead_id} через экспорт-партнёра КНР</b>\n"
        f"Партнёр: <b>{html.escape(p['name'])}</b>\n"
        f"Клиент: @{html.escape(user.username or str(user.id))} (ID <code>{user.id}</code>)\n"
        f"Товар: {html.escape(str(ctx.get('title') or '—'))} | {float(ctx.get('amount_cny') or 0):,.0f} CNY"
    )
    for target in list(settings.admin_user_ids) + ([settings.admin_chat_id] if settings.admin_chat_id else []):
        try:
            await cb.bot.send_message(target, admin_text, parse_mode="HTML")
        except Exception:
            pass
