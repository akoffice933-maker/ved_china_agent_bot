"""Сценарий логистики и таможни 2026: 5 маршрутов, ПП РФ № 1638, «Честный ЗНАК» и СПОТ ЕАЭС."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from core.calculator import fmt_pct, fmt_rub
from core.cbr_rates import fetch_cbr_rates
from core.logistics import (
    CARGO_PROFILES,
    CZ_CODE_PRICE_GROSS_2026,
    ROUTE_META,
    SPOT_KBK_2026,
    compare_all_routes_for_profile,
)
from keyboards.menus import BTN_LOGISTICS, logistics_profiles_kb

router = Router()


@router.message(Command("logistics"))
@router.message(F.text == BTN_LOGISTICS)
async def show_logistics_menu(message: Message) -> None:
    await message.answer(
        "🚢 <b>Доставка и таможня ООО РФ → Китай (полный Landed Cost 2026)</b>\n\n"
        "Сравнение всех <b>5 официальных маршрутов</b> (Море+ЖД, Прямое ЖД, Авто РФ, Авто ЕАЭС+СПОТ, Авиа) "
        "с учётом разделения фрахта ДО/ПОСЛЕ границы ЕАЭС (ст. 40 ТК ЕАЭС), шкалы сборов "
        "<b>ПП РФ № 1638</b>, «Честного ЗНАКа» <b>0,61 ₽</b> и СПОТ (ФЗ № 101-ФЗ).\n\n"
        "Выберите профиль партии или справку:",
        parse_mode="HTML",
        reply_markup=logistics_profiles_kb(),
    )


@router.callback_query(F.data.startswith("logp:"))
async def handle_logistics_profile(cb: CallbackQuery) -> None:
    key = cb.data.split(":", 1)[1]
    await cb.answer()

    if key == "refs":
        await cb.message.answer(
            "📋 <b>Нормативы доставки и таможни 2026 г.:</b>\n\n"
            "• <b>Таможенные сборы (ПП РФ от 23.10.2025 № 1638, с 01.01.2026):</b>\n"
            "  ≤200k → 1 231 ₽ | 200–450k → 2 462 ₽ | 0,45–1,2 млн → 4 924 ₽\n"
            "  1,2–2,7 млн → 13 541 ₽ | 2,7–4,2 млн → 18 465 ₽ | 4,2–5,5 млн → 21 344 ₽\n"
            "  5,5–10 млн → <b>49 240 ₽</b> | >10 млн и <b>вся радиоэлектроника → 73 860 ₽</b>\n\n"
            f"• <b>«Честный ЗНАК» (ПП № 577 + НДС 22%):</b> <b>{CZ_CODE_PRICE_GROSS_2026:.2f} ₽/код</b> "
            "(с 01.05.2026 — обязательна радиоэлектроника!).\n\n"
            "• <b>СПОТ ЕАЭС (ФЗ № 101-ФЗ, авто из KZ/KG/AM с 01.07.2026):</b>\n"
            f"  ДОПП за 2 кал. дня + ОП = НДС 22% заранее (КБК <code>{SPOT_KBK_2026}</code>) + QR-код на границе!",
            parse_mode="HTML",
        )
        return

    if key not in CARGO_PROFILES:
        return

    rates = await fetch_cbr_rates()
    prof = CARGO_PROFILES[key]
    osno_list = compare_all_routes_for_profile(key, "osno22", cny_rate=rates.cny, usd_rate=rates.usd, key_rate_pct=rates.key_rate)
    usn_map = {r.route: r for r in compare_all_routes_for_profile(key, "usn_exempt", cny_rate=rates.cny, usd_rate=rates.usd, key_rate_pct=rates.key_rate)}

    lines = [
        f"🚢 <b>{prof['label']}</b>",
        f"Инвойс: <b>{prof['amount_cny']:,.0f} CNY</b> · {prof['weight_kg']:,.0f} кг · {prof['units']:,.0f} шт. · пошлина {prof['duty_pct']:.0f}%",
        f"Курсы ЦБ ({rates.date}): CNY {rates.cny:.4f} / USD {rates.usd:.4f}\n",
    ]
    for r in osno_list:
        u = usn_map[r.route]
        lines.append(
            f"• <b>{ROUTE_META[r.route]['short']}</b> ({r.days_range}):\n"
            f"  ОСНО 22%: <code>{fmt_rub(r.net_landed_cost_rub)}</code> (+{fmt_pct(r.overhead_pct_of_goods, 1)} · {fmt_rub(r.cost_per_kg_rub)}/кг)\n"
            f"  УСН (б/в): <code>{fmt_rub(u.net_landed_cost_rub)}</code> (+{fmt_pct(u.overhead_pct_of_goods, 1)})"
        )
    if prof["is_radioelectronics"]:
        lines.append("\n⚠️ <i>Радиоэлектроника: по ПП РФ № 1638 применён фикс. сбор 73 860 ₽!</i>")
    lines.append("\n<i>Авто ЕАЭС (KZ/KG) включает брокер KZ/KG + ДОПП СПОТ (+15 дн. заморозки ОП 22%).</i>")
    await cb.message.answer("\n".join(lines), parse_mode="HTML")
