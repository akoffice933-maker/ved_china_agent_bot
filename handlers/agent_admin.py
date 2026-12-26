"""Админ-раздел: калькулятор маржи агента (ОСНО vs УСН), статистика и выгрузка CSV."""
from __future__ import annotations

import re

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from config import settings
from core.calculator import calculate_agent_margin, fmt_pct, fmt_rub
from core.cbr_rates import fetch_cbr_rates
from core.storage import Storage
from keyboards.menus import BTN_ADMIN, admin_kb

router = Router()


class MarginStates(StatesGroup):
    input_line = State()


def _is_admin(uid: int | None) -> bool:
    return bool(uid and settings.is_admin(uid))


@router.message(F.text == BTN_ADMIN)
async def open_admin(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("⛔ Раздел доступен только администраторам сервиса.")
        return
    await state.set_state(MarginStates.input_line)
    await message.answer(
        "💼 <b>Админ-панель сервиса платёжного агента</b>\n\n"
        "Введите параметры сделки в 1 строку для расчёта вашей маржи:\n"
        "<code>сумма(CNY) комиссия_клиента% себестоим_субагента% [спред_клиента%] [спред_наш%]</code>\n\n"
        "Пример: <code>500000 2.5 1.4 1.0 0.3</code>\n\n"
        "Либо воспользуйтесь кнопками ниже для статистики и выгрузки заявок:",
        parse_mode="HTML",
        reply_markup=admin_kb(),
    )


@router.message(MarginStates.input_line)
async def calc_margin(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        return
    nums = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:[.,]\d+)?", message.text or "")]
    if len(nums) < 3:
        await message.answer("Нужно минимум 3 числа: <code>500000 2.5 1.4</code>", parse_mode="HTML")
        return
    amount_cny, cli_fee, sub_fee = nums[0], nums[1], nums[2]
    cli_spr = nums[3] if len(nums) > 3 else settings.default_fx_spread_pct
    cost_spr = nums[4] if len(nums) > 4 else settings.default_subagent_spread_pct
    rates = await fetch_cbr_rates()

    m_osno = calculate_agent_margin(
        amount=amount_cny,
        fx_rate=rates.cny,
        client_fee_pct=cli_fee,
        client_spread_pct=cli_spr,
        subagent_cost_pct=sub_fee,
        subagent_spread_pct=cost_spr,
        agent_on_osno=True,
    )
    m_usn = calculate_agent_margin(
        amount=amount_cny,
        fx_rate=rates.cny,
        client_fee_pct=cli_fee,
        client_spread_pct=cli_spr,
        subagent_cost_pct=sub_fee,
        subagent_spread_pct=cost_spr,
        agent_on_osno=False,
    )
    await state.set_state(None)

    await message.answer(
        f"💼 <b>Маржинальность сделки {amount_cny:,.0f} CNY ({fmt_rub(m_osno.goods_rub)})</b>\n"
        f"Тариф клиенту: ком. {cli_fee}% + спред {cli_spr}% | Себест.: {sub_fee}% + спред {cost_spr}%\n\n"
        f"<b>Если вы работаете как Агент на ОСНО (НДС 22%):</b>\n"
        f"• Вознаграждение (без НДС): <code>{fmt_rub(m_osno.client_fee_net_rub)}</code> + спред <code>{fmt_rub(m_osno.client_fx_spread_rub)}</code>\n"
        f"• Выставить НДС 22% клиенту (сверх): <code>{fmt_rub(m_osno.client_agent_vat_rub)}</code>\n"
        f"• Счёт клиенту всего: <code>{fmt_rub(m_osno.client_total_rub)}</code>\n"
        f"• Себестоимость субагента (+спред): <code>{fmt_rub(m_osno.subagent_cost_rub + m_osno.subagent_spread_rub)}</code>\n"
        f"• Валовая маржа (до налога на приб. 25%): <b>{fmt_rub(m_osno.gross_profit_rub)}</b> ({fmt_pct(m_osno.gross_margin_pct)})\n\n"
        f"<b>Если вы работаете как Агент на УСН (0% НДС):</b>\n"
        f"• Счёт клиенту всего: <code>{fmt_rub(m_usn.client_total_rub)}</code> (НДС 0 ₽)\n"
        f"• Валовая маржа (до УСН): <b>{fmt_rub(m_usn.gross_profit_rub)}</b> ({fmt_pct(m_usn.gross_margin_pct)})",
        parse_mode="HTML",
    )


@router.callback_query(F.data == "adm:stats")
async def adm_stats(cb: CallbackQuery, storage: Storage) -> None:
    if not _is_admin(cb.from_user.id):
        await cb.answer("Нет доступа", show_alert=True)
        return
    st = storage.stats()
    await cb.answer()
    await cb.message.answer(
        f"📊 <b>Статистика бота</b>\n\n"
        f"• Всего заявок (лидов): <b>{st['leads']}</b>\n"
        f"• Выполнено расчётов: <b>{st['calcs']}</b>\n"
        f"• Уникальных пользователей: <b>{st['unique_users']}</b>",
        parse_mode="HTML",
    )


@router.callback_query(F.data == "adm:csv")
async def adm_csv(cb: CallbackQuery, storage: Storage) -> None:
    if not _is_admin(cb.from_user.id):
        await cb.answer("Нет доступа", show_alert=True)
        return
    await cb.answer("Формирую CSV…")
    csv_bytes = storage.export_leads_csv()
    await cb.message.answer_document(
        BufferedInputFile(csv_bytes, filename="ved_china_leads.csv"),
        caption="📥 Выгрузка заявок (UTF-8 BOM, открывается напрямую в Excel).",
    )
