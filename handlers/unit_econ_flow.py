"""Сценарий расчёта юнит-экономики WB / Ozon 2026 поверх белого импорта в @Vedboten_bot."""
from __future__ import annotations

import re
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from core.card_drafts import CardDraftInput, build_card_drafts, build_card_drafts_xlsx
from core.cbr_rates import fetch_cbr_rates
from core.fbo_packing import FboPackingInput, build_fbo_packing_xlsx, calculate_fbo_packing
from core.partners import PARTNERS_BY_ID, calculate_partner_quotes
from core.unit_economics import (
    compare_marketplaces,
    format_unit_econ_html,
    suggest_default_retail_price,
)
from handlers.partners_flow import _build_esign_url, _extract_shipment_context
from keyboards.menus import BTN_UNIT, cancel_kb

router = Router()


class UnitEconFSM(StatesGroup):
    waiting_params = State()


def _parse_unit_overrides(text: str) -> dict[str, float]:
    """Парсит свободную строку типа '1490', 'цена 1490, выкуп 80%, комиссия 18%, дрр 10%'."""
    t = text.lower().replace(",", ".")
    out: dict[str, float] = {}

    m_buyout = re.search(r"выкуп[^\d]{0,8}(\d+(?:\.\d+)?)", t)
    if m_buyout:
        out["buyout_pct"] = max(15.0, min(100.0, float(m_buyout.group(1))))

    m_comm = re.search(r"комис[^\d]{0,10}(\d+(?:\.\d+)?)", t)
    if m_comm:
        out["commission_override_pct"] = max(1.0, min(60.0, float(m_comm.group(1))))

    m_drr = re.search(r"(?:дрр|drr|рекл)[^\d]{0,10}(\d+(?:\.\d+)?)", t)
    if m_drr:
        out["drr_pct"] = max(0.0, min(60.0, float(m_drr.group(1))))

    m_price = re.search(r"(?:цена|price|розн)[^\d]{0,8}(\d+(?:\.\d+)?)", t)
    if m_price:
        out["retail_price_rub"] = max(10.0, float(m_price.group(1)))
    else:
        # Если ввели просто число (например "1490") или первое число до ключевых слов
        m_first = re.match(r"^\s*(\d+(?:\.\d+)?)", t)
        if m_first:
            out["retail_price_rub"] = max(10.0, float(m_first.group(1)))

    return out


def _unit_econ_kb(
    *,
    tax_mode: str,
    partner_id: str | None = None,
    amount_cny: float | None = None,
    utm_source: str = "",
    utm_campaign: str = "",
) -> InlineKeyboardMarkup:
    next_tax = "usn5" if tax_mode in ("osno22", "osno10", "art150") else ("usn_exempt" if tax_mode == "usn5" else "osno22")
    tax_btn_label = {
        "usn5": "🔁 Пересчитать на УСН 6% + НДС 5%",
        "usn_exempt": "🔁 Пересчитать на УСН без НДС (≤20 млн)",
        "osno22": "🔁 Пересчитать на ОСНО 22% (с вычетом)",
    }[next_tax]

    esign_url = _build_esign_url(
        partner_id=partner_id,
        amount_cny=amount_cny,
        tax_mode=tax_mode,
        utm_source=utm_source,
        utm_campaign=utm_campaign,
    )
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="✏️ Задать свою цену / % выкупа / комиссию", callback_data="ue:edit")],
        [InlineKeyboardButton(text="🔍 Найти лучшую цену (WB/Ozon + 1688)", callback_data="cmp:open")],
        [
            InlineKeyboardButton(text="📦 Packing List FBO (.xlsx)", callback_data="ue:fbo_xlsx"),
            InlineKeyboardButton(text="🏷 Черновик WB/Ozon (.xlsx)", callback_data="ue:card_xlsx"),
        ],
        [InlineKeyboardButton(text=tax_btn_label, callback_data=f"ue:tax:{next_tax}")],
        [InlineKeyboardButton(text="🤝 Сравнить 5 экспорт-партнёров КНР", callback_data="ptr:open")],
        [InlineKeyboardButton(text="✍️ Запустить поставку по ЭЦП (3 стороны)", web_app=WebAppInfo(url=esign_url))],
        [InlineKeyboardButton(text="📞 Оставить заявку на партию", callback_data="lead:from_quote")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _resolve_unit_context(
    data: dict[str, Any],
    *,
    partner_id: str | None = None,
) -> dict[str, Any]:
    rates = await fetch_cbr_rates()
    ctx = _extract_shipment_context(data, rates)
    quotes = data.get("last_partner_quotes")
    if not quotes:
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

    picked = None
    if partner_id:
        picked = next((q for q in quotes if q["partner_id"] == partner_id), None)
    if picked is None:
        picked = quotes[0]

    net_unit = float(picked["cost_per_unit_rub"])
    cash_unit = float(picked["cash_per_unit_rub"])
    return {
        "title": ctx["title"],
        "units": int(ctx["units"]),
        "amount_cny": float(ctx["amount_cny"]),
        "tax_mode": str(ctx["tax_mode"]),
        "partner_id": str(picked["partner_id"]),
        "partner_name": str(picked["name"]),
        "net_unit_rub": net_unit,
        "cash_unit_rub": cash_unit,
    }


async def _send_unit_econ(
    target_msg: Message,
    state: FSMContext,
    *,
    partner_id: str | None = None,
    overrides: dict[str, Any] | None = None,
) -> None:
    data = await state.get_data()
    saved_ue = dict(data.get("last_unit_econ") or {})
    u_ctx = await _resolve_unit_context(data, partner_id=partner_id or saved_ue.get("partner_id"))

    if overrides:
        saved_ue.update(overrides)

    tax_mode = str(saved_ue.get("tax_mode") or u_ctx["tax_mode"])
    retail_price = float(
        saved_ue.get("retail_price_rub") or suggest_default_retail_price(u_ctx["net_unit_rub"])
    )
    buyout_pct = saved_ue.get("buyout_pct")
    drr_pct = saved_ue.get("drr_pct")
    comm_ov = saved_ue.get("commission_override_pct")

    results = compare_marketplaces(
        retail_price_rub=retail_price,
        net_landed_cost_per_unit_rub=u_ctx["net_unit_rub"],
        cash_out_per_unit_rub=u_ctx["cash_unit_rub"],
        units=u_ctx["units"],
        tax_mode=tax_mode,
        buyout_pct=float(buyout_pct) if buyout_pct is not None else None,
        drr_pct=float(drr_pct) if drr_pct is not None else None,
        commission_override_pct=float(comm_ov) if comm_ov is not None else None,
    )

    saved_ue.update({
        "partner_id": u_ctx["partner_id"],
        "tax_mode": tax_mode,
        "retail_price_rub": retail_price,
    })
    await state.update_data(
        last_unit_econ=saved_ue,
        last_quote_summary=(
            f"WB/Ozon юнит-экономика: {u_ctx['title']} ({u_ctx['units']} шт.) · "
            f"цена {retail_price:,.0f} ₽, прибыль {results[0].net_profit_per_unit_rub:,.0f} ₽/шт. ({results[0].short})"
        ),
    )

    text = format_unit_econ_html(
        results,
        title=u_ctx["title"],
        partner_name=u_ctx["partner_name"],
    )
    await target_msg.answer(
        text,
        parse_mode="HTML",
        reply_markup=_unit_econ_kb(
            tax_mode=tax_mode,
            partner_id=u_ctx["partner_id"],
            amount_cny=u_ctx["amount_cny"],
            utm_source=str(data.get("utm_source") or ""),
            utm_campaign=str(data.get("utm_campaign") or ""),
        ),
    )


@router.message(Command("unit"))
@router.message(F.text == BTN_UNIT)
async def cmd_unit(message: Message, state: FSMContext) -> None:
    await _send_unit_econ(message, state)


@router.callback_query(F.data == "ue:open")
async def cb_open_unit(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await _send_unit_econ(cb.message, state)


@router.callback_query(F.data.startswith("ue:partner:"))
async def cb_partner_unit(cb: CallbackQuery, state: FSMContext) -> None:
    pid = cb.data.split(":", 2)[2]
    if pid not in PARTNERS_BY_ID:
        await cb.answer("Партнёр не найден", show_alert=True)
        return
    await cb.answer()
    # Сбрасываем старую розничную цену, если пользователь переключился на новую партию
    await _send_unit_econ(cb.message, state, partner_id=pid)


@router.callback_query(F.data.startswith("ue:tax:"))
async def cb_toggle_unit_tax(cb: CallbackQuery, state: FSMContext) -> None:
    new_tax = cb.data.split(":", 2)[2]
    await cb.answer("Пересчитываю налоги 2026…")
    await _send_unit_econ(cb.message, state, overrides={"tax_mode": new_tax})


@router.callback_query(F.data == "ue:fbo_xlsx")
async def cb_unit_fbo_xlsx(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer("Формирую упаковочный лист FBO (.xlsx)…")
    data = await state.get_data()
    saved_ue = dict(data.get("last_unit_econ") or {})
    u_ctx = await _resolve_unit_context(data, partner_id=saved_ue.get("partner_id"))
    units = max(1, int(u_ctx["units"]))
    per_box = min(units, 50)
    inp = FboPackingInput(
        sku_title=str(u_ctx["title"]),
        partner_name=str(u_ctx["partner_name"]),
        total_units=units,
        units_per_box=per_box,
        requires_cz=bool((data.get("last_partner_ctx") or {}).get("requires_cz", False)),
    )
    res = calculate_fbo_packing(inp)
    fname, xbytes = build_fbo_packing_xlsx(inp, res)
    await cb.message.answer_document(
        BufferedInputFile(xbytes, filename=fname),
        caption=(
            f"📦 <b>Упаковочный лист FBO для склада КНР ({res.partner_name})</b>\n"
            f"• Партия: {res.total_units:,} шт. → <b>{res.total_boxes} коробов</b> "
            f"({res.total_volume_m3} м³ / {res.total_gross_kg:,.0f} кг)\n"
            f"• Отгрузка: <b>{res.shipment_type}</b> ({res.warehouse_name})\n"
            f"• Подготовка КНР + доставка FBO: <b>{res.fbo_total_cost_rub:,.0f} ₽</b> "
            f"({res.fbo_cost_per_unit_rub:,.2f} ₽/шт.)"
        ),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "ue:card_xlsx")
async def cb_unit_card_xlsx(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer("Собираю Dry-Run черновик карточек WB / Ozon (.xlsx)…")
    data = await state.get_data()
    saved_ue = dict(data.get("last_unit_econ") or {})
    u_ctx = await _resolve_unit_context(data, partner_id=saved_ue.get("partner_id"))
    retail_price = float(saved_ue.get("retail_price_rub") or _suggest_retail_price(float(u_ctx["net_cost"])))
    tax_mode = str(saved_ue.get("tax_mode") or u_ctx.get("tax_mode") or "osno22")
    draft = build_card_drafts(
        CardDraftInput(
            title=str(u_ctx["title"]),
            retail_price_rub=retail_price,
            tax_mode=tax_mode,
            requires_cz=bool((data.get("last_partner_ctx") or {}).get("requires_cz", False)),
        )
    )
    fname, xbytes = build_card_drafts_xlsx(draft)
    warns = "\n".join(f"⚠️ {w}" for w in draft["warnings"][:3])
    warn_block = f"\n\n{warns}" if warns else ""
    await cb.message.answer_document(
        BufferedInputFile(xbytes, filename=fname),
        caption=(
            f"🏷 <b>Dry-Run черновики карточек WB (v2) + Ozon (v3)</b>\n"
            f"• EAN-13: <code>{draft['ean13']}</code> · ТН ВЭД: <code>{draft['tnved_code']}</code>\n"
            f"• Налог: <b>{draft['vat_label']}</b> · Цена: <b>{retail_price:,.0f} ₽</b>"
            f"{warn_block}"
        ),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "ue:edit")
async def cb_edit_unit(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await state.set_state(UnitEconFSM.waiting_params)
    await cb.message.answer(
        "✏️ <b>Уточните розничную цену и параметры WB / Ozon</b>\n\n"
        "Пришлите цену (или все параметры сразу), например:\n"
        "• <code>1490</code>\n"
        "• <code>цена 1890, выкуп 75%, комиссия 21%, дрр 10%</code>",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )


@router.message(UnitEconFSM.waiting_params)
async def handle_unit_edit(message: Message, state: FSMContext) -> None:
    ov = _parse_unit_overrides(message.text or "")
    if not ov:
        await message.answer(
            "Не распознал цену или параметры. Пример: <code>1490</code> или <code>цена 1890, выкуп 80%, дрр 10%</code>.",
            parse_mode="HTML",
            reply_markup=cancel_kb(),
        )
        return
    await state.set_state(None)
    await _send_unit_econ(message, state, overrides=ov)
