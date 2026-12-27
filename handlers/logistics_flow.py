"""Сценарий логистики и таможни 2026: 5 маршрутов, свой расчёт партии, ПП РФ № 1638, ЧЗ и СПОТ."""
from __future__ import annotations

import re
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from config import settings
from core.calculator import fmt_pct, fmt_rub
from core.cbr_rates import fetch_cbr_rates
from core.link_scheme import _estimate_freight_usd
from core.logistics import (
    CARGO_PROFILES,
    CZ_CODE_PRICE_GROSS_2026,
    ROUTE_META,
    SPOT_KBK_2026,
    LandedCostInput,
    RouteCode,
    calculate_landed_cost,
    compare_all_routes_for_profile,
)
from core.storage import Storage
from handlers.common import LeadStates
from keyboards.menus import (
    BTN_LOGISTICS,
    cancel_kb,
    logistics_custom_result_kb,
    logistics_profiles_kb,
)

router = Router()

_ALL_ROUTES: tuple[RouteCode, ...] = ("sea_rail", "direct_rail", "auto_rf", "auto_eaeu", "air_svo")


class LogisticsCustomFSM(StatesGroup):
    waiting_params = State()


def parse_custom_logistics_text(text: str) -> dict[str, Any] | None:
    """Парсит свободный ввод параметров партии для расчёта 5 маршрутов.

    Примеры:
    - `300000 cny, 800 кг, 4 м3, 500 шт, пошлина 10%, электроника, чз`
    - `50000 usd, 2.5 т, усн`
    - `400k юаней 1200 кг`
    """
    raw = (text or "").strip()
    if not raw:
        return None
    low = raw.lower().replace("\u00a0", " ")

    # 1. Сумма и валюта (CNY / USD / EUR / RUB)
    cur_m = re.search(
        r"(\d[\d\s]*(?:[.,]\d+)?)\s*(k|к|тыс\.?|млн\.?|m)?\s*"
        r"(cny|rmb|юан\w*|¥|usd|долл\w*|\$|eur|евро|€|rub|руб\w*|₽)",
        low,
    )
    if not cur_m:
        return None
    amount = float(cur_m.group(1).replace(" ", "").replace(",", "."))
    mult_tok = (cur_m.group(2) or "").strip(".")
    if mult_tok in ("k", "к", "тыс"):
        amount *= 1_000.0
    elif mult_tok in ("m", "млн"):
        amount *= 1_000_000.0
    if amount <= 0:
        return None

    cur_raw = cur_m.group(3)
    if cur_raw.startswith(("usd", "долл", "$")):
        currency = "USD"
    elif cur_raw.startswith(("eur", "евро", "€")):
        currency = "EUR"
    elif cur_raw.startswith(("rub", "руб", "₽")):
        currency = "RUB"
    else:
        currency = "CNY"

    # 2. Вес (кг или тонны)
    weight_kg: float | None = None
    wt_m = re.search(r"(\d[\d\s]*(?:[.,]\d+)?)\s*(кг|kg|тн|тонн\w*|т\b|t\b)", low)
    if wt_m:
        wval = float(wt_m.group(1).replace(" ", "").replace(",", "."))
        unit = wt_m.group(2)
        weight_kg = wval * 1000.0 if unit.startswith(("т", "t")) else wval
    if not weight_kg or weight_kg <= 0:
        return None

    # 3. Объём (м3 / куб) — опционально, иначе типовая плотность 250 кг/м³
    vol_m = re.search(r"(\d[\d\s]*(?:[.,]\d+)?)\s*(м3|м³|m3|куб\w*|cbm)", low)
    volume_m3 = float(vol_m.group(1).replace(" ", "").replace(",", ".")) if vol_m else round(max(0.2, weight_kg / 250.0), 2)

    # 4. Кол-во штук — опционально
    qty_m = re.search(r"(\d[\d\s]*)\s*(шт\.?|pcs|ед\.?|уп\.?)", low)
    units = max(1, int(qty_m.group(1).replace(" ", ""))) if qty_m else max(1, int(round(weight_kg)))

    # 5. Пошлина (%)
    duty_m = re.search(r"(?:пошлин\w*|duty)\s*[:=]?\s*(\d{1,2}(?:[.,]\d+)?)\s*%?", low)
    if not duty_m:
        duty_m = re.search(r"(\d{1,2}(?:[.,]\d+)?)\s*%", low)
    duty_pct = float(duty_m.group(1).replace(",", ".")) if duty_m else settings.default_duty_pct
    duty_pct = max(0.0, min(100.0, duty_pct))

    # 6. Флаги: радиоэлектроника, Честный ЗНАК, налоговый режим
    is_radio = bool(re.search(r"радио|электроник|смартфон|ноутбук|наушник|камер|роутер|контроллер", low))
    requires_cz = (not bool(re.search(r"без\s+чз|no\s+cz", low))) and bool(
        re.search(r"\bчз\b|честн|маркиров|обув|одежд|косметик|парфюм", low) or is_radio
    )
    tax_mode = "usn_exempt" if re.search(r"\bусн\b|упрощ|без\s*ндс", low) else "osno22"

    return {
        "amount": amount,
        "currency": currency,
        "weight_kg": weight_kg,
        "volume_m3": volume_m3,
        "units": units,
        "duty_pct": duty_pct,
        "is_radioelectronics": is_radio,
        "requires_cz": requires_cz,
        "tax_mode": tax_mode,
    }


async def _reply_custom_logistics(
    target_msg: Message,
    state: FSMContext,
    storage: Storage,
    params: dict[str, Any],
    *,
    user_id: int,
) -> None:
    rates = await fetch_cbr_rates()
    cur = str(params["currency"]).upper()
    amount = float(params["amount"])
    goods_rub = amount * rates.rate_for(cur)
    amount_cny = goods_rub / rates.cny

    weight_kg = float(params["weight_kg"])
    volume_m3 = float(params["volume_m3"])
    units = int(params["units"])
    duty_pct = float(params["duty_pct"])
    is_radio = bool(params["is_radioelectronics"])
    requires_cz = bool(params["requires_cz"])
    tax_mode = str(params.get("tax_mode") or "osno22")
    agent_osno = tax_mode in ("osno22", "osno10", "art150")

    results = []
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
        results.append(res)

    best = min(results, key=lambda r: r.net_landed_cost_rub)
    tax_label = "ОСНО 22% (с вычетом)" if agent_osno else "УСН (без вычета ввозного НДС)"

    await state.update_data(
        last_calc_source="logistics",
        last_custom_logistics=params,
        last_quote_summary=f"Своя партия: {amount:,.0f} {cur}, {weight_kg:g} кг, {volume_m3:g} м³, пошлина {duty_pct:g}%",
        last_amount=amount,
        last_currency=cur,
        last_tax_mode=tax_mode,
        last_contour=best.route,
    )
    storage.log_calc(
        user_id,
        "logistics_custom",
        {
            "amount": amount,
            "currency": cur,
            "weight_kg": weight_kg,
            "volume_m3": volume_m3,
            "units": units,
            "duty_pct": duty_pct,
            "tax_mode": tax_mode,
            "best_route": best.route,
            "best_net_rub": round(best.net_landed_cost_rub, 2),
        },
    )

    lines = [
        "🚢 <b>Расчёт вашей партии (5 маршрутов 2026)</b>",
        (
            f"Инвойс: <b>{amount:,.0f} {cur}</b> ({fmt_rub(goods_rub)}) · "
            f"<b>{weight_kg:g} кг</b> / {volume_m3:g} м³ · {units:,} шт."
        ).replace(",", " "),
        f"Режим: <b>{tax_label}</b> · пошлина {duty_pct:g}% · сбор ПП № 1638: <b>{fmt_rub(best.customs_fee_rub)}</b>",
        f"Курсы ЦБ ({rates.date}): CNY {rates.cny:.4f} / USD {rates.usd:.4f}\n",
    ]
    for r in results:
        star = "⭐ " if r.route == best.route else "• "
        lines.append(
            f"{star}<b>{ROUTE_META[r.route]['short']}</b> ({r.days_range}):\n"
            f"   <code>{fmt_rub(r.net_landed_cost_rub)}</code> (+{fmt_pct(r.overhead_pct_of_goods, 1)} · {fmt_rub(r.cost_per_kg_rub)}/кг)"
        )
    if is_radio:
        lines.append("\n⚠️ <i>Радиоэлектроника: применён фикс. таможенный сбор 73 860 ₽ (ПП РФ № 1638) и маркировка ЧЗ.</i>")
    elif requires_cz:
        lines.append(f"\n🏷 <i>Учтены коды «Честный ЗНАК» ({CZ_CODE_PRICE_GROSS_2026:.2f} ₽/код) + маркировка.</i>")
    lines.append(f"\n🏆 <b>Минимальная себестоимость:</b> {ROUTE_META[best.route]['short']} — <b>{fmt_rub(best.net_landed_cost_rub)}</b>.")

    await target_msg.answer(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=logistics_custom_result_kb(tax_mode),
    )


@router.message(Command("logistics"))
@router.message(F.text == BTN_LOGISTICS)
async def show_logistics_menu(message: Message) -> None:
    await message.answer(
        "🚢 <b>Доставка и таможня ООО РФ → Китай (полный Landed Cost 2026)</b>\n\n"
        "Сравнение всех <b>5 официальных маршрутов</b> (Море+ЖД, Прямое ЖД, Авто РФ, Авто ЕАЭС+СПОТ, Авиа) "
        "с учётом разделения фрахта ДО/ПОСЛЕ границы ЕАЭС (ст. 40 ТК ЕАЭС), шкалы сборов "
        "<b>ПП РФ № 1638</b>, «Честного ЗНАКа» <b>0,61 ₽</b> и СПОТ (ФЗ № 101-ФЗ).\n\n"
        "Рассчитайте <b>свою партию</b> или выберите готовый эталон:",
        parse_mode="HTML",
        reply_markup=logistics_profiles_kb(),
    )


@router.callback_query(F.data == "logp:custom")
async def start_custom_logistics(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await state.set_state(LogisticsCustomFSM.waiting_params)
    await cb.message.answer(
        "✏️ <b>Расчёт вашей партии по 5 маршрутам</b>\n\n"
        "Напишите параметры одним сообщением (обязательно: <b>сумма с валютой</b> и <b>вес</b>):\n"
        "• <code>300000 cny, 800 кг</code>\n"
        "• <code>50000 usd, 2.5 т, 10 м3, пошлина 5%, усн</code>\n"
        "• <code>450k юаней, 600 кг, 1500 шт, электроника, чз</code>",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )


@router.message(LogisticsCustomFSM.waiting_params)
async def handle_custom_logistics_input(message: Message, state: FSMContext, storage: Storage) -> None:
    parsed = parse_custom_logistics_text(message.text or "")
    if not parsed:
        await message.answer(
            "Не распознал сумму с валютой и вес.\n"
            "Пример: <code>300000 cny, 800 кг, 4 м3, пошлина 10%</code>",
            parse_mode="HTML",
            reply_markup=cancel_kb(),
        )
        return
    await state.set_state(None)
    uid = message.from_user.id if message.from_user else 0
    await _reply_custom_logistics(message, state, storage, parsed, user_id=uid)


@router.callback_query(F.data == "logc:toggle_tax")
async def cb_custom_logistics_toggle_tax(cb: CallbackQuery, state: FSMContext, storage: Storage) -> None:
    await cb.answer("Пересчитываю режим НДС…")
    data = await state.get_data()
    params = dict(data.get("last_custom_logistics") or {})
    if not params:
        await cb.message.answer("Сначала задайте параметры партии через /logistics.")
        return
    cur_mode = str(params.get("tax_mode") or "osno22")
    params["tax_mode"] = "usn_exempt" if cur_mode in ("osno22", "osno10", "art150") else "osno22"
    await _reply_custom_logistics(cb.message, state, storage, params, user_id=cb.from_user.id)


@router.callback_query(F.data == "logc:edit")
async def cb_custom_logistics_edit(cb: CallbackQuery, state: FSMContext) -> None:
    await start_custom_logistics(cb, state)


@router.callback_query(F.data == "logc:lead")
async def cb_custom_logistics_lead(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await state.set_state(LeadStates.waiting_company)
    await cb.message.answer(
        "📞 Расчёт вашей партии прикреплён к заявке!\n"
        "Шаг 1/3: Укажите компанию (ООО / ИП) и ваше имя:",
        reply_markup=cancel_kb(),
    )


@router.callback_query(F.data.startswith("logp:"))
async def handle_logistics_profile(cb: CallbackQuery, state: FSMContext) -> None:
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
    await state.update_data(
        last_calc_source="logistics",
        last_custom_logistics={
            "amount": float(prof["amount_cny"]),
            "currency": "CNY",
            "weight_kg": float(prof["weight_kg"]),
            "volume_m3": float(prof["volume_m3"]),
            "units": int(prof["units"]),
            "duty_pct": float(prof["duty_pct"]),
            "tax_mode": "osno22",
            "is_radioelectronics": bool(prof["is_radioelectronics"]),
            "requires_cz": bool(prof["requires_cz"]),
        },
        last_quote_summary=f"{prof['short']}: {prof['amount_cny']:,.0f} CNY, {prof['weight_kg']:g} кг",
        last_amount=float(prof["amount_cny"]),
        last_currency="CNY",
        last_tax_mode="osno22",
    )
    from keyboards.menus import post_calc_cta_kb
    await cb.message.answer("\n".join(lines), parse_mode="HTML", reply_markup=post_calc_cta_kb(include_custom_logistics=True))
