"""Пошаговый калькулятор партии (FSM), подбор маршрута А/Б/В и генерация КП / Отчёта (.docx)."""
from __future__ import annotations

import re

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from config import settings
from core.advisor import recommend_payment_contour
from core.calculator import (
    CHANNEL_META,
    TAX_META,
    QuoteInput,
    QuoteResult,
    calculate_import_quote,
    compare_channels_for_client,
    fmt_pct,
    fmt_rub,
)
from core.cbr_rates import fetch_cbr_rates
from core.documents import build_agent_report_docx, build_quote_docx
from core.storage import Storage
from handlers.common import LeadStates
from keyboards.menus import (
    BTN_CALC,
    BTN_CONTOUR,
    cancel_kb,
    china_bank_kb,
    currency_kb,
    duty_presets_kb,
    freight_presets_kb,
    quote_actions_kb,
    tax_mode_kb,
    tnved_kb,
)

router = Router()


class CalcStates(StatesGroup):
    currency = State()
    amount = State()
    tax_mode = State()
    freight = State()
    duty = State()


class ContourStates(StatesGroup):
    tnved = State()
    bank = State()
    tax_mode = State()
    amount = State()


def _parse_num(txt: str) -> float | None:
    cleaned = re.sub(r"[^\d.,]", "", txt.replace(" ", "").replace("\u00a0", "")).replace(",", ".")
    if not cleaned:
        return None
    try:
        val = float(cleaned)
        return val if val >= 0 else None
    except ValueError:
        return None


def _format_quote_html(res: QuoteResult, comparison: list[tuple[str, QuoteResult]], rates_date: str) -> str:
    vat_note = "вычет" if res.deductible else "в себест."
    lines = [
        f"🧮 <b>Расчёт партии ООО РФ → КНР</b> (курс ЦБ {rates_date}: <code>{res.input.fx_rate:.4f}</code>)",
        f"Инвойс: <b>{res.input.amount:,.2f} {res.input.currency}</b> | {TAX_META[res.input.tax_mode]['label']}",
        f"Базовый канал: <b>{CHANNEL_META[res.input.channel]['short']}</b> "
        f"(ком. {fmt_pct(res.input.agent_fee_pct, 1)} + спред {fmt_pct(res.input.fx_spread_pct, 1)})\n",
        f"• Товар по ЦБ: <code>{fmt_rub(res.goods_rub)}</code>",
        f"• Спред FX: <code>{fmt_rub(res.spread_rub)}</code>",
        f"• Комиссия канала (без НДС): <code>{fmt_rub(res.fee_net_rub)}</code>",
        f"• НДС 22% на вознаграждение: <code>{fmt_rub(res.agent_vat_rub)}</code>",
        f"• Доставка до границы ЕАЭС: <code>{fmt_rub(res.freight_rub)}</code>",
        f"• Тамож. стоимость (Метод 1): <code>{fmt_rub(res.customs_value_rub)}</code>",
        f"• Пошлина ({fmt_pct(res.input.duty_pct, 1)}): <code>{fmt_rub(res.duty_rub)}</code>",
        f"• Ввозной НДС ({int(res.import_vat_rate_pct)}%, {vat_note}): <code>{fmt_rub(res.import_vat_rub)}</code>",
        f"• Тамож. сбор: <code>{fmt_rub(res.customs_fee_rub)}</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💵 <b>Cash-out (до вычета):</b> <code>{fmt_rub(res.cash_out_rub)}</code>",
        f"📦 <b>Чистая себестоимость:</b> <code>{fmt_rub(res.net_cost_rub)}</code>",
        f"📊 Невозврат на платёж: <b>{fmt_rub(res.pay_infra_nonrecov_rub)}</b> ({fmt_pct(res.pay_infra_pct)})",
    ]
    if res.st40_delta_duty_rub > 0:
        lines.append(
            f"⚠️ Риск ст. 40 ТК ЕАЭС: +{fmt_rub(res.st40_delta_duty_rub)} пошлины / "
            f"+{fmt_rub(res.st40_delta_vat_rub)} НДС"
        )
    lines.append(f"🏦 УНК (181-И): <b>{'ОБЯЗАТЕЛЕН (≥ 3 млн ₽)' if res.need_unk else 'не требуется'}</b>")
    if comparison:
        lines.append("\n<b>Сравнение каналов (чистая себестоимость):</b>")
        for lbl, r in comparison:
            lines.append(f"• {lbl}: <code>{fmt_rub(r.net_cost_rub)}</code> ({fmt_pct(r.pay_infra_pct)})")
    return "\n".join(lines)


# --- Пошаговый калькулятор ---
@router.message(Command("calc"))
@router.message(F.text == BTN_CALC)
async def start_calc(message: Message, state: FSMContext) -> None:
    await state.set_state(CalcStates.currency)
    await message.answer("Шаг 1/5: Выберите валюту инвойса поставщика:", reply_markup=currency_kb())


@router.callback_query(CalcStates.currency, F.data.startswith("cur:"))
async def calc_cur(cb: CallbackQuery, state: FSMContext) -> None:
    cur = cb.data.split(":", 1)[1]
    await state.update_data(currency=cur)
    await state.set_state(CalcStates.amount)
    await cb.message.answer(
        f"Шаг 2/5: Введите сумму инвойса в <b>{cur}</b> (например, <code>500000</code>):",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(CalcStates.amount)
async def calc_amount(message: Message, state: FSMContext) -> None:
    val = _parse_num(message.text or "")
    if not val or val <= 0:
        await message.answer("Пожалуйста, введите положительное число, например: <code>500000</code>", parse_mode="HTML")
        return
    await state.update_data(amount=val)
    await state.set_state(CalcStates.tax_mode)
    await message.answer("Шаг 3/5: Выберите налоговый режим вашего ООО (РФ):", reply_markup=tax_mode_kb("tax"))


@router.callback_query(CalcStates.tax_mode, F.data.startswith("tax:"))
async def calc_tax(cb: CallbackQuery, state: FSMContext) -> None:
    tax_mode = cb.data.split(":", 1)[1]
    await state.update_data(tax_mode=tax_mode)
    await state.set_state(CalcStates.freight)
    await cb.message.answer(
        "Шаг 4/5: Доставка + страховка до границы ЕАЭС (в ₽).\nВыберите кнопку или введите сумму числом:",
        reply_markup=freight_presets_kb(),
    )
    await cb.answer()


@router.callback_query(CalcStates.freight, F.data.startswith("fr:"))
async def calc_freight_cb(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(freight=float(cb.data.split(":", 1)[1]))
    await state.set_state(CalcStates.duty)
    await cb.message.answer("Шаг 5/5: Ставка ввозной пошлины (%). Выберите кнопку или введите число:", reply_markup=duty_presets_kb())
    await cb.answer()


@router.message(CalcStates.freight)
async def calc_freight_msg(message: Message, state: FSMContext) -> None:
    val = _parse_num(message.text or "")
    if val is None:
        await message.answer("Введите сумму доставки в рублях (например, <code>400000</code> или <code>0</code>):", parse_mode="HTML")
        return
    await state.update_data(freight=val)
    await state.set_state(CalcStates.duty)
    await message.answer("Шаг 5/5: Ставка ввозной пошлины (%). Выберите кнопку или введите число:", reply_markup=duty_presets_kb())


async def _finish_calc(target_msg: Message, user_id: int, state: FSMContext, duty: float, storage: Storage) -> None:
    data = await state.get_data()
    rates = await fetch_cbr_rates()
    cur = data["currency"]
    amount = float(data["amount"])
    tax_mode = data["tax_mode"]
    freight = float(data["freight"])
    fx = rates.rate_for(cur)

    # Для УСН оптимальнее агент на УСН, для ОСНО — агент на ОСНО (вычет НДС 22%)
    default_ch = "agent_usn" if tax_mode in ("usn_exempt", "usn5", "usn7") else "agent_osno"
    inp = QuoteInput(
        amount=amount,
        currency=cur,
        fx_rate=fx,
        channel=default_ch,
        tax_mode=tax_mode,
        freight_rub=freight,
        duty_pct=duty,
        agent_fee_pct=settings.default_agent_fee_pct,
        fx_spread_pct=settings.default_fx_spread_pct,
        key_rate_pct=rates.key_rate,
    )
    res = calculate_import_quote(inp)
    comp = compare_channels_for_client(
        amount=amount,
        currency=cur,
        fx_rate=fx,
        tax_mode=tax_mode,
        freight_rub=freight,
        duty_pct=duty,
        agent_fee_pct=settings.default_agent_fee_pct,
        fx_spread_pct=settings.default_fx_spread_pct,
    )
    # Сохраняем последний расчёт для мгновенной генерации .docx или заявки
    await state.set_state(None)
    await state.update_data(
        last_calc_source="quote",
        last_quote_input=inp.__dict__,
        last_quote_summary=f"{amount:,.0f} {cur}, {TAX_META[tax_mode]['label']}, пошлина {duty}%",
        last_tax_mode=tax_mode,
        last_amount_rub=res.goods_rub,
        last_contour=default_ch,
    )
    storage.log_calc(user_id, "quote", {
        "currency": cur,
        "amount": amount,
        "tax_mode": tax_mode,
        "channel": default_ch,
        "freight_rub": freight,
        "duty_pct": duty,
        "net_cost_rub": round(res.net_cost_rub, 2),
    })
    await state.update_data(
        last_amount=amount,
        last_currency=cur,
    )

    await target_msg.answer(
        _format_quote_html(res, comp, rates.date),
        parse_mode="HTML",
        reply_markup=quote_actions_kb(),
    )


@router.callback_query(CalcStates.duty, F.data.startswith("dt:"))
async def calc_duty_cb(cb: CallbackQuery, state: FSMContext, storage: Storage) -> None:
    await cb.answer()
    await _finish_calc(cb.message, cb.from_user.id, state, float(cb.data.split(":", 1)[1]), storage)


@router.message(CalcStates.duty)
async def calc_duty_msg(message: Message, state: FSMContext, storage: Storage) -> None:
    val = _parse_num(message.text or "")
    if val is None or val > 100:
        await message.answer("Введите ставку пошлины от 0 до 100 (например, <code>10</code>):", parse_mode="HTML")
        return
    await _finish_calc(message, message.from_user.id, state, val, storage)


# --- Генерация .docx прямо из расчёта ---
@router.callback_query(F.data.in_({"doc:kp", "doc:report"}))
async def send_quote_docx(cb: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    qdict = data.get("last_quote_input")
    if not qdict:
        await cb.answer("Сначала выполните расчёт партии через меню.", show_alert=True)
        return
    await cb.answer("Генерирую документ Word (.docx)…")
    inp = QuoteInput(**qdict)
    res = calculate_import_quote(inp)
    if cb.data == "doc:kp":
        comp = compare_channels_for_client(
            amount=inp.amount, currency=inp.currency, fx_rate=inp.fx_rate,
            tax_mode=inp.tax_mode, freight_rub=inp.freight_rub, duty_pct=inp.duty_pct,
            agent_fee_pct=inp.agent_fee_pct, fx_spread_pct=inp.fx_spread_pct,
        )
        docx_bytes = build_quote_docx(res, comparison=comp, client_name=cb.from_user.full_name)
        filename = f"KP_RF_China_{int(inp.amount)}_{inp.currency}.docx"
        caption = "📄 Коммерческое предложение с расчётом НДС 22% / пошлины / сравнения каналов."
    else:
        docx_bytes = build_agent_report_docx(res, principal_name=cb.from_user.full_name)
        filename = f"Otchet_Agenta_1008GK_{int(inp.amount)}_{inp.currency}.docx"
        caption = "📋 Проект Отчёта агента по ст. 1008 ГК РФ (с защитным разделением транзита, спреда и НДС)."
    await cb.message.answer_document(BufferedInputFile(docx_bytes, filename=filename), caption=caption)


@router.callback_query(F.data == "lead:from_quote")
async def lead_from_quote(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(LeadStates.waiting_company)
    await cb.message.answer(
        "📞 Расчёт прикреплён к заявке!\nШаг 1/3: Укажите компанию (ООО / ИП) и ваше имя:",
        reply_markup=cancel_kb(),
    )
    await cb.answer()


# --- Подбор маршрута (Контуры А / Б / В) ---
@router.message(Command("contour"))
@router.message(F.text == BTN_CONTOUR)
async def start_contour(message: Message, state: FSMContext) -> None:
    await state.set_state(ContourStates.tnved)
    await message.answer("🧭 <b>Подбор официального маршрута (А / Б / В)</b>\n\nШаг 1/4: Категория товара по ТН ВЭД:", parse_mode="HTML", reply_markup=tnved_kb())


@router.callback_query(ContourStates.tnved, F.data.startswith("tn:"))
async def cnt_tnved(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(tnved=cb.data.split(":", 1)[1])
    await state.set_state(ContourStates.bank)
    await cb.message.answer("Шаг 2/4: В каком банке КНР открыт счёт вашего поставщика?", reply_markup=china_bank_kb())
    await cb.answer()


@router.callback_query(ContourStates.bank, F.data.startswith("cb:"))
async def cnt_bank(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(china_bank=cb.data.split(":", 1)[1])
    await state.set_state(ContourStates.tax_mode)
    await cb.message.answer("Шаг 3/4: Налоговый режим вашего ООО (РФ):", reply_markup=tax_mode_kb("ctax"))
    await cb.answer()


@router.callback_query(ContourStates.tax_mode, F.data.startswith("ctax:"))
async def cnt_tax(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(ctax=cb.data.split(":", 1)[1])
    await state.set_state(ContourStates.amount)
    await cb.message.answer(
        "Шаг 4/4: Ориентировочная сумма контракта/партии в рублях (например, <code>6000000</code>):",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(ContourStates.amount)
async def cnt_amount(message: Message, state: FSMContext) -> None:
    val = _parse_num(message.text or "")
    if val is None or val <= 0:
        await message.answer("Введите положительную сумму в рублях (например, <code>6000000</code>):", parse_mode="HTML")
        return
    d = await state.get_data()
    rec = recommend_payment_contour(
        tnved_group=d["tnved"], china_bank=d["china_bank"], tax_mode=d["ctax"], amount_rub=val
    )
    await state.set_state(None)
    await state.update_data(last_contour=rec.contour_code, last_tax_mode=d["ctax"], last_amount_rub=val)

    actions = "\n".join(f"• {a}" for a in rec.action_items)
    warns = ("\n\n<b>⚠️ Риски и предупреждения:</b>\n" + "\n".join(f"• {w}" for w in rec.warnings)) if rec.warnings else ""
    from keyboards.menus import post_calc_cta_kb
    await message.answer(
        f"🧭 <b>{rec.title}</b>\n"
        f"Уровень риска: <b>{rec.risk_level}</b>\n\n"
        f"{rec.summary}\n\n"
        f"<b>Рекомендуемые шаги:</b>\n{actions}{warns}",
        parse_mode="HTML",
        reply_markup=post_calc_cta_kb(),
    )
