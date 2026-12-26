"""Админ-раздел: калькулятор маржи агента (ОСНО vs УСН), мини-CRM заявок, статистика и CSV."""
from __future__ import annotations

import html as html_lib
import re
from typing import Any

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from config import settings
from core.calculator import calculate_agent_margin, fmt_pct, fmt_rub
from core.cbr_rates import fetch_cbr_rates
from core.crm_cards import format_partner_fixation_card_html
from core.storage import VALID_LEAD_STATUSES, Storage
from keyboards.menus import (
    BTN_ADMIN,
    LEAD_STATUS_LABELS,
    admin_kb,
    admin_lead_detail_kb,
    admin_leads_list_kb,
    cancel_kb,
)

router = Router()


class MarginStates(StatesGroup):
    input_line = State()


def _is_admin(uid: int | None) -> bool:
    return bool(uid and settings.is_admin(uid))


def _format_lead_card(lead: dict[str, Any]) -> str:
    lid = lead.get("id")
    status = str(lead.get("status") or "new")
    st_label = LEAD_STATUS_LABELS.get(status, status)
    created = html_lib.escape(str(lead.get("created_at") or "—")[:19].replace("T", " "))
    company = html_lib.escape(str(lead.get("company_name") or "—"))
    contact = html_lib.escape(str(lead.get("contact") or "—"))
    uname = html_lib.escape(str(lead.get("tg_username") or "—"))
    amount = lead.get("amount")
    cur = html_lib.escape(str(lead.get("currency") or ""))
    deal_str = f"{float(amount):,.0f} {cur}".replace(",", " ") if amount else "—"
    tax = html_lib.escape(str(lead.get("tax_mode") or "—"))
    ch = html_lib.escape(str(lead.get("channel") or "—"))
    comment = html_lib.escape(str(lead.get("comment") or "—"))
    inn = html_lib.escape(str(lead.get("client_inn") or "—"))
    utm_src = html_lib.escape(str(lead.get("utm_source") or "direct"))
    utm_cmp = html_lib.escape(str(lead.get("utm_campaign") or ""))
    utm_str = f"{utm_src}" + (f" / {utm_cmp}" if utm_cmp else "")
    partner = html_lib.escape(str(lead.get("partner_name") or "—"))
    comm_val = float(lead.get("commission_rub") or 0)
    deal_val = float(lead.get("deal_amount_rub") or 0)

    return (
        f"📋 <b>Заявка #{lid}</b> · {st_label}\n"
        f"Дата: <code>{created}</code> | UTM: <code>{utm_str}</code>\n"
        f"Компания: <b>{company}</b> | ИНН: <code>{inn}</code>\n"
        f"Контакт: <code>{contact}</code> (@{uname})\n"
        f"Запрос: <b>{deal_str}</b> | Режим: {tax} | Канал: {ch}\n"
        f"Партнёр: <b>{partner}</b> | Сделка: <code>{fmt_rub(deal_val)}</code> | RevShare: <b>{fmt_rub(comm_val)}</b>\n"
        f"Комментарий: {comment}\n\n"
        f"<i>Закрепить партнёра и комиссию:</i> <code>/partner {lid} ИмяПартнёра 25000 6000000</code>"
    )


@router.message(F.text == BTN_ADMIN)
async def open_admin(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("⛔ Раздел доступен только администраторам сервиса.")
        return
    await state.set_state(None)
    await message.answer(
        "💼 <b>Админ-панель сервиса платёжного агента</b>\n\n"
        "Выберите раздел: мини-CRM заявок (со статусами), калькулятор маржи агента, "
        "статистика или выгрузка CSV:",
        parse_mode="HTML",
        reply_markup=admin_kb(),
    )


@router.callback_query(F.data == "adm:margin")
async def adm_start_margin(cb: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(cb.from_user.id):
        await cb.answer("Нет доступа", show_alert=True)
        return
    await cb.answer()
    await state.set_state(MarginStates.input_line)
    await cb.message.answer(
        "🧮 <b>Калькулятор маржи платёжного агента</b>\n\n"
        "Введите параметры сделки в 1 строку:\n"
        "<code>сумма(CNY) комиссия_клиента% себестоим_субагента% [спред_клиента%] [спред_наш%]</code>\n\n"
        "Пример: <code>500000 2.5 1.4 1.0 0.3</code>",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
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


@router.callback_query(F.data == "adm:leads")
async def adm_leads_list(cb: CallbackQuery, storage: Storage) -> None:
    if not _is_admin(cb.from_user.id):
        await cb.answer("Нет доступа", show_alert=True)
        return
    leads = storage.list_leads(limit=10)
    await cb.answer()
    if not leads:
        await cb.message.answer("📋 Заявок пока нет.")
        return
    await cb.message.answer(
        f"📋 <b>Последние заявки (показано {len(leads)}):</b>\n"
        "Нажмите на заявку, чтобы открыть детали и сменить статус:",
        parse_mode="HTML",
        reply_markup=admin_leads_list_kb(leads),
    )


@router.callback_query(F.data.startswith("adm:lead:"))
async def adm_lead_detail(cb: CallbackQuery, storage: Storage) -> None:
    if not _is_admin(cb.from_user.id):
        await cb.answer("Нет доступа", show_alert=True)
        return
    raw_id = cb.data.split(":", 2)[2]
    if not raw_id.isdigit():
        await cb.answer("Некорректный ID", show_alert=True)
        return
    lead = storage.get_lead(int(raw_id))
    if not lead:
        await cb.answer("Заявка не найдена", show_alert=True)
        return
    await cb.answer()
    await cb.message.answer(
        _format_lead_card(lead),
        parse_mode="HTML",
        reply_markup=admin_lead_detail_kb(int(lead["id"]), str(lead.get("status") or "new")),
    )


@router.callback_query(F.data.startswith("adm:card:"))
async def adm_lead_fixation_card(cb: CallbackQuery, storage: Storage) -> None:
    if not _is_admin(cb.from_user.id):
        await cb.answer("Нет доступа", show_alert=True)
        return
    raw_id = cb.data.split(":", 2)[2]
    if not raw_id.isdigit():
        await cb.answer("Некорректный ID", show_alert=True)
        return
    lead = storage.get_lead(int(raw_id))
    if not lead:
        await cb.answer("Заявка не найдена", show_alert=True)
        return
    await cb.answer("Карточка готова — перешлите партнёру")
    await cb.message.answer(format_partner_fixation_card_html(lead), parse_mode="HTML")


@router.callback_query(F.data.startswith("adm:st:"))
async def adm_lead_set_status(cb: CallbackQuery, storage: Storage) -> None:
    if not _is_admin(cb.from_user.id):
        await cb.answer("Нет доступа", show_alert=True)
        return
    parts = cb.data.split(":")
    if len(parts) != 4 or not parts[2].isdigit() or parts[3] not in VALID_LEAD_STATUSES:
        await cb.answer("Некорректный статус", show_alert=True)
        return
    lead_id = int(parts[2])
    new_status = parts[3]
    ok = storage.update_lead_status(lead_id, new_status)
    if not ok:
        await cb.answer("Не удалось обновить статус", show_alert=True)
        return
    lead = storage.get_lead(lead_id)
    st_label = LEAD_STATUS_LABELS.get(new_status, new_status)
    await cb.answer(f"Статус обновлён: {st_label}")
    if lead:
        try:
            await cb.message.edit_text(
                _format_lead_card(lead),
                parse_mode="HTML",
                reply_markup=admin_lead_detail_kb(lead_id, new_status),
            )
        except Exception:
            await cb.message.answer(
                _format_lead_card(lead),
                parse_mode="HTML",
                reply_markup=admin_lead_detail_kb(lead_id, new_status),
            )


@router.callback_query(F.data == "adm:partners")
async def adm_partners(cb: CallbackQuery, storage: Storage) -> None:
    if not _is_admin(cb.from_user.id):
        await cb.answer("Нет доступа", show_alert=True)
        return
    await cb.answer()
    rows = storage.get_partner_summary()
    if not rows:
        await cb.message.answer(
            "🤝 <b>Партнёрская сводка (UTM / RevShare)</b>\n\n"
            "Заявок пока нет. Используйте ссылки вида:\n"
            "<code>https://ved-china-agent-bot.vercel.app/?utm_source=tg_sellers&amp;utm_campaign=dec2026</code>\n\n"
            "Для фиксации партнёра и комиссии по заявке используйте команду:\n"
            "<code>/partner ID Партнёр Комиссия₽ [СуммаСделки₽]</code>",
            parse_mode="HTML",
        )
        return
    lines = ["🤝 <b>Партнёрская сводка по UTM-источникам (RevShare)</b>\n"]
    tot_leads = 0
    tot_deals = 0
    tot_comm = 0.0
    for r in rows[:15]:
        src = html_lib.escape(str(r.get("utm_source") or "direct"))
        cnt = int(r.get("total_leads") or 0)
        deals = int(r.get("closed_deals") or 0)
        comm = float(r.get("total_commission_rub") or 0)
        tot_leads += cnt
        tot_deals += deals
        tot_comm += comm
        lines.append(f"• <code>{src}</code>: лидов <b>{cnt}</b>, сделок <b>{deals}</b>, RevShare <b>{fmt_rub(comm)}</b>")
    lines.append(f"\n<b>ИТОГО:</b> лидов {tot_leads} · сделок {tot_deals} · комиссий <b>{fmt_rub(tot_comm)}</b>")
    lines.append("\n<i>Назначить партнёра:</i> <code>/partner 12 АгентКНР 25000 6000000</code>")
    await cb.message.answer("\n".join(lines), parse_mode="HTML")


@router.message(F.text.startswith("/partner"))
async def cmd_partner_assign(message: Message, storage: Storage) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("⛔ Команда доступна только администраторам.")
        return
    parts = (message.text or "").strip().split()
    if len(parts) < 4 or not parts[1].isdigit():
        await message.answer(
            "Использование:\n<code>/partner &lt;ID_заявки&gt; &lt;Партнёр&gt; &lt;Комиссия_₽&gt; [Сумма_сделки_₽]</code>\n"
            "Пример: <code>/partner 12 VED_Pay 24600 6150000</code>",
            parse_mode="HTML",
        )
        return
    lead_id = int(parts[1])
    partner_name = parts[2][:80]
    try:
        comm = float(parts[3].replace(",", "."))
        deal_amt = float(parts[4].replace(",", ".")) if len(parts) >= 5 else 0.0
    except ValueError:
        await message.answer("Комиссия и сумма сделки должны быть числами.")
        return
    ok = storage.update_lead_partner(lead_id, partner_name, comm, deal_amt, status="won")
    if not ok:
        await message.answer(f"Заявка #{lead_id} не найдена.")
        return
    await message.answer(
        f"✅ Заявка <b>#{lead_id}</b> закреплена за партнёром <b>{html_lib.escape(partner_name)}</b>\n"
        f"• Сумма сделки: <code>{fmt_rub(deal_amt)}</code>\n"
        f"• Начислено RevShare: <b>{fmt_rub(comm)}</b> (статус → ✅ Сделка)\n"
        f"Когда партнёр перечислит деньги, отметьте «💰 Оплачено» в карточке заявки.",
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
