"""Калькулятор УСН 5%/7% vs НДС 22% и риск агента-нерезидента (ст. 148/161/309 НК РФ)."""
from __future__ import annotations

import re

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from core.calculator import (
    calculate_foreign_agent_vat_risk,
    calculate_usn_breakeven,
    fmt_pct,
    fmt_rub,
)
from core.storage import Storage
from keyboards.menus import BTN_BREAKEVEN, BTN_FOREIGN, cancel_kb, sales_type_kb, usn_object_kb

router = Router()


class BreakevenStates(StatesGroup):
    sales_type = State()
    usn_obj = State()
    revenue = State()
    costs = State()


class ForeignStates(StatesGroup):
    fee_rub = State()


def _parse_rub(txt: str) -> float | None:
    cleaned = re.sub(r"[^\d.,]", "", txt.replace(" ", "").replace("\u00a0", "")).replace(",", ".")
    if not cleaned:
        return None
    try:
        v = float(cleaned)
        return v if v > 0 else None
    except ValueError:
        return None


@router.message(F.text == BTN_BREAKEVEN)
async def start_breakeven(message: Message, state: FSMContext) -> None:
    await state.set_state(BreakevenStates.sales_type)
    await message.answer(
        "⚖️ <b>Сравнение УСН 5% / 7% (без вычета) vs НДС 22% (с вычетом)</b>\n\n"
        "Помните о «ловушке 12 кварталов» (ФЗ № 425-ФЗ): сменить пониженную ставку 5%/7% на 22% "
        "нельзя 3 года!\n\nШаг 1/4: Кто ваш основной покупатель?",
        parse_mode="HTML",
        reply_markup=sales_type_kb(),
    )


@router.callback_query(BreakevenStates.sales_type, F.data.startswith("st:"))
async def be_sales(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(sales_type=cb.data.split(":", 1)[1])
    await state.set_state(BreakevenStates.usn_obj)
    await cb.message.answer("Шаг 2/4: Выберите объект налогообложения УСН:", reply_markup=usn_object_kb())
    await cb.answer()


@router.callback_query(BreakevenStates.usn_obj, F.data.startswith("uo:"))
async def be_obj(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(usn_obj=cb.data.split(":", 1)[1])
    await state.set_state(BreakevenStates.revenue)
    await cb.message.answer(
        "Шаг 3/4: Годовая выручка с НДС (в ₽). Например, <code>50000000</code> (50 млн):",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(BreakevenStates.revenue)
async def be_rev(message: Message, state: FSMContext) -> None:
    val = _parse_rub(message.text or "")
    if not val:
        await message.answer("Введите сумму в рублях (например, <code>50000000</code>):", parse_mode="HTML", reply_markup=cancel_kb())
        return
    await state.update_data(revenue=val)
    await state.set_state(BreakevenStates.costs)
    await message.answer(
        "Шаг 4/4: Годовая сумма импорта + облагаемых закупок с НДС 22% (в ₽).\n"
        "Например, <code>30000000</code>:",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )


@router.message(BreakevenStates.costs)
async def be_costs(message: Message, state: FSMContext, storage: Storage) -> None:
    costs = _parse_rub(message.text or "")
    if not costs:
        await message.answer("Введите положительное число в рублях:", parse_mode="HTML")
        return
    d = await state.get_data()
    be = calculate_usn_breakeven(
        revenue_gross_rub=d["revenue"],
        vatable_costs_gross_rub=costs,
        sales_type=d["sales_type"],
        usn_tax_object=d["usn_obj"],
    )
    await state.set_state(None)
    storage.log_calc(message.from_user.id, "breakeven", {
        "revenue_rub": d["revenue"],
        "costs_rub": costs,
        "usn_obj": d["usn_obj"],
        "sales_type": d["sales_type"],
        "recommended": be.recommended_rate,
    })

    from keyboards.menus import post_calc_cta_kb
    await message.answer(
        f"⚖️ <b>Результат анализа УСН 5% / 7% vs 22%</b>\n\n"
        f"Выручка P: <code>{fmt_rub(be.revenue_gross_rub)}</code>\n"
        f"Облагаемые закупки / импорт C: <code>{fmt_rub(be.vatable_costs_gross_rub)}</code> "
        f"(доля C/P = <b>{fmt_pct(be.cost_share_pct, 1)}</b>)\n\n"
        f"<b>Точки безубыточности (при фиксированной цене P):</b>\n"
        f"• 5% vs 22%: порог <b>{fmt_pct(be.be_5_vs_22_pct, 1)}</b>\n"
        f"• 7% vs 22%: порог <b>{fmt_pct(be.be_7_vs_22_pct, 1)}</b>\n\n"
        f"<b>Чистая прибыль до налога/после УСН:</b>\n"
        f"• При 5%: <code>{fmt_rub(be.profit_on_5_rub)}</code>\n"
        f"• При 7%: <code>{fmt_rub(be.profit_on_7_rub)}</code>\n"
        f"• При 22%: <code>{fmt_rub(be.profit_on_22_rub)}</code>\n\n"
        f"🏆 <b>Рекомендация:</b> <u>{be.recommended_rate}</u>\n{be.rationale}",
        parse_mode="HTML",
        reply_markup=post_calc_cta_kb(),
    )


# --- Агент-нерезидент (риск ст. 148/161/309 НК РФ) ---
@router.message(F.text == BTN_FOREIGN)
async def start_foreign(message: Message, state: FSMContext) -> None:
    await state.set_state(ForeignStates.fee_rub)
    await message.answer(
        "⚠️ <b>Риск налогового агента при оплате иностранному агенту</b>\n\n"
        "По ст. 148 и 161 НК РФ, если в договоре с нерезидентом есть консалтинг/юруслуги/IT, "
        "ООО РФ (<b>даже на УСН ≤20 млн или 5%</b>!) обязано удержать <b>НДС 22/122</b>.\n\n"
        "Введите сумму вознаграждения иностранного агента в рублях (например, <code>155367</code>):",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )


@router.message(ForeignStates.fee_rub)
async def foreign_calc(message: Message, state: FSMContext) -> None:
    val = _parse_rub(message.text or "")
    if not val:
        await message.answer("Введите сумму вознаграждения в рублях (например, <code>155367</code>):", parse_mode="HTML")
        return
    await state.set_state(None)
    r = calculate_foreign_agent_vat_risk(val)
    from keyboards.menus import post_calc_cta_kb
    await message.answer(
        f"⚠️ <b>Расчёт налоговых рисков для вознаграждения {fmt_rub(r['fee_rub'])}</b>\n\n"
        f"• При <b>«чистом» платёжном поручении</b> (без консалтинга/IT): НДС = <b>0 ₽</b>\n"
        f"• Если ФНС переквалифицирует (ст. 148/161 НК): доначисление НДС 22/122 = <b>{fmt_rub(r['vat_22_122_inside'])}</b> "
        f"(сверх = {fmt_rub(r['vat_22_on_top'])}) + штраф 20% по ст. 123 НК = <b>{fmt_rub(r['penalty_st123_20pct'])}</b>\n"
        f"• Худший сценарий при переквалификации (ст. 309/310 НК — налог у источника 15–25%): "
        f"до <b>{fmt_rub(r['withholding_25_worst'])}</b> (уточнять СИДН с КНР/Гонконгом).\n\n"
        f"<i>Рекомендация: в предмете договора фиксировать исключительно «организацию расчётов по поручению "
        f"Принципала» и хранить отчёт агента (ст. 1008 ГК РФ) + авизо.</i>",
        parse_mode="HTML",
        reply_markup=post_calc_cta_kb(),
    )
