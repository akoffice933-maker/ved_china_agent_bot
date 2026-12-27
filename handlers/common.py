"""Команды /start, /help, /rates, /cancel, курсы ЦБ РФ и сбор лидов."""
from __future__ import annotations

import html as html_lib
import logging
import os

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from config import settings
from core.cbr_rates import fetch_cbr_rates
from core.deeplink import parse_start_payload
from core.storage import Storage
from keyboards.menus import BTN_LEAD, BTN_RATES, cancel_kb, main_menu_kb, webapp_inline_kb

logger = logging.getLogger(__name__)
router = Router()


class LeadStates(StatesGroup):
    waiting_company = State()
    waiting_contact = State()
    waiting_comment = State()


def is_admin(user_id: int | None) -> bool:
    return bool(user_id and settings.is_admin(user_id))


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, state: FSMContext, storage: Storage) -> None:
    prev_data = await state.get_data()
    parsed = parse_start_payload(command.args)
    utm_source = parsed.utm_source or str(prev_data.get("utm_source") or "")
    utm_campaign = parsed.utm_campaign or str(prev_data.get("utm_campaign") or "")

    await state.clear()
    if utm_source or utm_campaign:
        await state.update_data(utm_source=utm_source, utm_campaign=utm_campaign)

    rates = await fetch_cbr_rates()
    mode_badge = f"LLM ({settings.llm_provider})" if settings.llm_enabled else "Офлайн-движок (точные расчёты 2026)"
    text = (
        f"👋 <b>Добро пожаловать в ИИ-агент {settings.company_name}!</b>\n\n"
        "Я помогаю ООО РФ рассчитать и безопасно провести оплату поставщику в Китай "
        "с учётом актуальных правил <b>2026 года</b> (НДС 22%, УСН 20 млн / 5% / 7%, ФЗ № 282-ФЗ, "
        "ЦБ № 7489-У, без токсичного A7A5).\n\n"
        f"💱 <b>Курсы ЦБ РФ ({rates.date}):</b>\n"
        f"CNY: <code>{rates.cny:.4f} ₽</code> · USD: <code>{rates.usd:.4f} ₽</code> · "
        f"EUR: <code>{rates.eur:.4f} ₽</code> · КС: <code>{rates.key_rate:.2f}%</code>\n"
        f"⚙️ Режим ИИ: <i>{mode_badge}</i>\n\n"
        "Выберите раздел в меню или просто напишите свободным текстом, например:\n"
        "• <code>500000 юаней осн</code>\n"
        "• <code>120k usd без ндс</code>\n"
        "• <i>«Можно ли платить через A7A5?»</i>"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=main_menu_kb(is_admin(message.from_user.id)))

    # Мост с сайта: /start q_CNY_500000_o22_10_400 → сразу выдаём готовый расчёт и кнопки КП .docx!
    if parsed.kind == "quote":
        from handlers.calc_flow import _finish_calc

        await state.update_data(
            currency=parsed.currency,
            amount=parsed.amount,
            tax_mode=parsed.tax_mode,
            freight_rub=parsed.freight_rub,
        )
        await _finish_calc(message, message.from_user.id, state, parsed.duty_pct, storage)
        return

    webapp_url = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if webapp_url.startswith("https://"):
        await message.answer(
            "🌐 <b>Интерактивный веб-калькулятор с графиками (Mini App):</b>\n"
            "Сравнение 4 платёжных каналов, 5 маршрутов доставки, УСН 5%/7% vs НДС 22% и поиск ТН ВЭД — прямо в Telegram.",
            parse_mode="HTML",
            reply_markup=webapp_inline_kb(webapp_url),
        )


@router.message(Command("app"))
async def cmd_app(message: Message) -> None:
    webapp_url = os.getenv("PUBLIC_BASE_URL", "https://ved-china-agent-bot.vercel.app").strip().rstrip("/")
    await message.answer(
        "🌐 <b>VedBoten WebApp — калькулятор ВЭД РФ → Китай (2026)</b>\n"
        "Нажмите кнопку ниже, чтобы открыть интерактивный калькулятор с графиками внутри Telegram:",
        parse_mode="HTML",
        reply_markup=webapp_inline_kb(webapp_url),
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "📌 <b>Команды и быстрые запросы:</b>\n\n"
        "/start — главное меню и курсы ЦБ\n"
        "/rates — обновить курсы ЦБ РФ\n"
        "/calc — пошаговый расчёт партии и КП (.docx)\n"
        "/contour — подбор маршрута А / Б / В\n"
        "/cancel — сбросить текущий диалог\n\n"
        "Можно писать прямо в чат: <code>500000 cny usn5</code>, <i>«что с НДС агента-нерезидента?»</i>, "
        "<i>«лимит УСН 2026»</i>, <i>«ЕАЭС Кыргызстан»</i>.",
        parse_mode="HTML",
    )


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await message.answer(
        "Текущий шаг сброшен. Возврат в главное меню.",
        reply_markup=main_menu_kb(is_admin(message.from_user.id)),
    )


@router.callback_query(F.data == "fsm:cancel")
async def cb_cancel(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(None)
    await cb.answer("Отменено")
    await cb.message.answer(
        "❌ Текущий шаг отменён. Выберите нужный раздел в главном меню.",
        reply_markup=main_menu_kb(is_admin(cb.from_user.id)),
    )


@router.message(Command("rates"))
@router.message(F.text == BTN_RATES)
async def show_rates(message: Message) -> None:
    rates = await fetch_cbr_rates(force=True)
    src = {
        "cbr_live": "онлайн cbr.ru",
        "supabase_cache": "кэш Supabase",
    }.get(rates.source, "кэш/база 23.12.2026")
    await message.answer(
        f"💱 <b>Официальные курсы ЦБ РФ на {rates.date}</b> ({src}):\n\n"
        f"🇨🇳 1 CNY = <b>{rates.cny:.4f} ₽</b>\n"
        f"🇺🇸 1 USD = <b>{rates.usd:.4f} ₽</b>\n"
        f"🇪🇺 1 EUR = <b>{rates.eur:.4f} ₽</b>\n"
        f"🏦 Ключевая ставка ЦБ = <b>{rates.key_rate:.2f}%</b>\n\n"
        "<i>Курс конвертации для расчётов корректируется на рыночный спред (в меню расчёта).</i>",
        parse_mode="HTML",
    )


@router.message(F.text == BTN_LEAD)
async def start_lead(message: Message, state: FSMContext) -> None:
    await state.set_state(LeadStates.waiting_company)
    await message.answer(
        "📞 <b>Заявка на точный расчёт и фиксацию курса</b>\n\n"
        "Шаг 1/3: Укажите название вашей компании (ООО / ИП) и ваше имя:",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )


@router.message(LeadStates.waiting_company)
async def lead_company(message: Message, state: FSMContext) -> None:
    await state.update_data(company=(message.text or "").strip())
    await state.set_state(LeadStates.waiting_contact)
    await message.answer(
        "Шаг 2/3: Оставьте контакт для связи (телефон, Telegram @username или email):",
        reply_markup=cancel_kb(),
    )


@router.message(LeadStates.waiting_contact)
async def lead_contact(message: Message, state: FSMContext) -> None:
    await state.update_data(contact=(message.text or "").strip())
    await state.set_state(LeadStates.waiting_comment)
    await message.answer(
        "Шаг 3/3: Коротко опишите задачу (сумма, валюта, банк КНР или товар — либо «-»):",
        reply_markup=cancel_kb(),
    )


@router.message(LeadStates.waiting_comment)
async def lead_comment(message: Message, state: FSMContext, storage: Storage) -> None:
    data = await state.get_data()
    last_summary = data.get("last_quote_summary", "")
    raw_comment = (message.text or "").strip()
    comment = "" if raw_comment == "-" else raw_comment
    full_comment = f"{last_summary} | {comment}".strip(" |") if last_summary else comment

    utm_source = str(data.get("utm_source") or "")
    utm_campaign = str(data.get("utm_campaign") or "")

    lead_id = storage.add_lead(
        tg_user_id=message.from_user.id,
        tg_username=message.from_user.username or "",
        contact=data.get("contact", ""),
        company_name=data.get("company", ""),
        amount=float(data.get("last_amount", 0.0) or 0.0) or None,
        currency=data.get("last_currency", ""),
        tax_mode=data.get("last_tax_mode", ""),
        channel=data.get("last_contour", ""),
        comment=full_comment,
        utm_source=utm_source,
        utm_campaign=utm_campaign,
    )
    await state.set_state(None)
    await message.answer(
        f"✅ Заявка <b>#{lead_id}</b> принята! Менеджер свяжется с вами в ближайшее время.\n"
        f"Прямой контакт: {settings.company_contact}",
        parse_mode="HTML",
        reply_markup=main_menu_kb(is_admin(message.from_user.id)),
    )

    # Уведомление администраторам и/или в канал ADMIN_CHAT_ID (с HTML-экранированием всех полей!)
    utm_badge = f"UTM: <code>{html_lib.escape(utm_source or 'direct')}" + (
        f" / {html_lib.escape(utm_campaign)}" if utm_campaign else ""
    ) + "</code>\n"
    admin_msg = (
        f"🔥 <b>Новая заявка #{lead_id}</b>\n"
        + utm_badge
        + f"От: {html_lib.escape(message.from_user.full_name or '—')} (@{html_lib.escape(message.from_user.username or '—')})\n"
        f"Компания: {html_lib.escape(str(data.get('company') or '—'))}\n"
        f"Контакт: {html_lib.escape(str(data.get('contact') or '—'))}\n"
        f"Сделка: {html_lib.escape(str(last_summary or '—'))}\n"
        f"Комментарий: {html_lib.escape(str(comment or '—'))}"
    )
    targets: list[int | str] = list(settings.admin_user_ids)
    if settings.admin_chat_id:
        targets.append(settings.admin_chat_id)
    from keyboards.menus import admin_lead_alert_kb
    for target in targets:
        try:
            await message.bot.send_message(
                target,
                admin_msg,
                parse_mode="HTML",
                reply_markup=admin_lead_alert_kb(lead_id),
            )
        except Exception as exc:
            logger.warning("Failed to notify admin %s about lead #%s: %s", target, lead_id, exc)
