"""Авторасчёт полной цены (Landed Cost) по ссылке на товар + пошаговая схема действий 2026."""
from __future__ import annotations

import html as html_lib
from dataclasses import dataclass, field

from core.calculator import fmt_pct, fmt_rub
from core.logistics import (
    CZ_CODE_PRICE_GROSS_2026,
    ROUTE_META,
    SPOT_KBK_2026,
    LandedCostInput,
    LandedCostResult,
    RouteCode,
    TaxRegime,
    calculate_landed_cost,
)
from core.product_parser import CATEGORY_PROFILES, ProductInfo, classify_product
from core.tnved_lookup import lookup_tnved

# Реалистичные ставки 2026 (LCL $/кг с мин. чеком vs потолок полного контейнера/фуры FCL 40'HQ)
_LCL_RATE_USD_PER_KG = {
    "sea_rail": 1.05,
    "direct_rail": 1.35,
    "auto_rf": 2.10,
    "auto_eaeu": 1.95,
    "air_svo": 3.80,
}
_MIN_FREIGHT_USD = {
    "sea_rail": 290.0,
    "direct_rail": 360.0,
    "auto_rf": 420.0,
    "auto_eaeu": 380.0,
    "air_svo": 240.0,   # малые авиапартии от ~30–40 кг
}
_FCL_CAP_USD = {
    "sea_rail": 6_580.0,     # 40'HQ (chinalogist.ru май 2026)
    "direct_rail": 7_700.0,
    "auto_rf": 12_800.0,
    "auto_eaeu": 11_600.0,
}


@dataclass
class LinkSchemeResult:
    product: ProductInfo
    qty: int
    unit_price: float
    currency: str
    unit_weight_kg: float
    unit_volume_m3: float
    total_weight_kg: float
    total_volume_m3: float
    tax_mode: TaxRegime
    cny_rate: float
    usd_rate: float
    eur_rate: float
    key_rate_pct: float
    amount_cny: float
    goods_rub: float
    duty_pct: float
    is_radioelectronics: bool
    requires_cz: bool
    cert_rub: float
    routes: list[LandedCostResult]
    recommended_route: RouteCode
    recommendation_reason: str
    need_unk: bool
    incoterms_pick: str
    consolidation_qty_hint: int | None
    consolidation_saving_per_unit_rub: float | None
    warnings: list[str] = field(default_factory=list)
    action_steps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "product": self.product.to_dict(),
            "qty": self.qty,
            "unit_price": self.unit_price,
            "currency": self.currency,
            "unit_weight_kg": self.unit_weight_kg,
            "unit_volume_m3": self.unit_volume_m3,
            "total_weight_kg": self.total_weight_kg,
            "total_volume_m3": self.total_volume_m3,
            "tax_mode": self.tax_mode,
            "amount_cny": round(self.amount_cny, 2),
            "goods_rub": round(self.goods_rub, 2),
            "duty_pct": self.duty_pct,
            "is_radioelectronics": self.is_radioelectronics,
            "requires_cz": self.requires_cz,
            "cert_rub": self.cert_rub,
            "recommended_route": self.recommended_route,
            "recommendation_reason": self.recommendation_reason,
            "need_unk": self.need_unk,
            "incoterms_pick": self.incoterms_pick,
            "consolidation_qty_hint": self.consolidation_qty_hint,
            "consolidation_saving_per_unit_rub": self.consolidation_saving_per_unit_rub,
            "warnings": self.warnings,
            "action_steps": self.action_steps,
            "routes": [r.to_dict() for r in self.routes],
        }


def _estimate_freight_usd(route: RouteCode, weight_kg: float, volume_m3: float) -> float:
    meta = ROUTE_META[route]
    vol_wt = volume_m3 * meta["vol_factor_kg_per_m3"]
    chargeable = max(weight_kg, vol_wt)
    rate = _LCL_RATE_USD_PER_KG[route]

    if route == "air_svo":
        if chargeable < 70:
            rate = 5.20
        elif chargeable < 300:
            rate = 4.30
        elif chargeable < 1_000:
            rate = 4.00
        elif chargeable < 5_000:
            rate = 3.80
        else:
            rate = 3.60
        return max(_MIN_FREIGHT_USD[route], round(chargeable * rate, 2))

    # Морские / ЖД / авто: учитываем объём и лимит полного контейнера / еврофуры
    raw = max(_MIN_FREIGHT_USD[route], chargeable * rate)
    cap = _FCL_CAP_USD[route]
    if weight_kg > 20_000 or volume_m3 > 66:
        # Несколько 40'HQ / еврофур
        n_units = max(int(-(-weight_kg // 20_000)), int(-(-volume_m3 // 66)))
        return round(n_units * cap, 2)
    return round(min(raw, cap), 2)


def _estimate_svh_rub(route: RouteCode, weight_kg: float, volume_m3: float) -> float:
    if route == "air_svo":
        return round(weight_kg * 28.54 + 665.0 + 240.0, 2)  # Шереметьево-Карго 2026
    if route == "sea_rail":
        if weight_kg >= 8_000 or volume_m3 >= 30:
            return 56_300.0  # порт 7 500 + Ворсино/МКАД 48 800
        return round(min(48_800.0, 14_000.0 + weight_kg * 6.5), 2)
    if route == "direct_rail":
        if weight_kg >= 8_000 or volume_m3 >= 30:
            return 51_850.0  # Ворсино 48 800 + сопр. ДТ 3 050
        return round(min(48_800.0, 12_000.0 + weight_kg * 6.0), 2)
    if route == "auto_rf":
        if weight_kg >= 8_000 or volume_m3 >= 30:
            return 45_000.0
        return round(min(42_000.0, 10_000.0 + weight_kg * 5.0), 2)
    # auto_eaeu — российская часть после транзита KZ/KG
    return round(min(25_000.0, 9_000.0 + weight_kg * 2.5), 2)


def _estimate_eaeu_broker_svh_rub(weight_kg: float) -> float:
    if weight_kg <= 700:
        return 35_000.0
    if weight_kg <= 5_000:
        return 55_000.0
    return 95_000.0


def _convert_unit_price_to_cny(unit_price: float, currency: str, cny_rate: float, usd_rate: float, eur_rate: float) -> float:
    cur = currency.upper()
    if cur == "CNY":
        return unit_price
    if cur == "USD":
        return unit_price * usd_rate / cny_rate
    if cur == "EUR":
        return unit_price * eur_rate / cny_rate
    if cur == "RUB":
        return unit_price / cny_rate
    return unit_price


def build_product_scheme(
    product: ProductInfo,
    *,
    cny_rate: float = 12.3063,
    usd_rate: float = 82.7624,
    eur_rate: float = 88.6137,
    key_rate_pct: float = 14.0,
    tax_mode: TaxRegime = "osno22",
    qty: int | None = None,
    unit_price: float | None = None,
    currency: str | None = None,
    unit_weight_kg: float | None = None,
    duty_pct: float | None = None,
    requires_cz: bool | None = None,
    is_radioelectronics: bool | None = None,
    agent_fee_pct: float = 2.5,
    fx_spread_pct: float = 1.0,
    title_hint: str | None = None,
    tnved_db_path: str | None = None,
) -> LinkSchemeResult:
    """Формирует полный расчёт доставки и таможни (5 маршрутов) + персональную схему действий 2026."""
    if title_hint:
        product.title = title_hint
        cat, dg, sanct = classify_product(f"{title_hint} {product.description}")
        product.category_code = cat.code
        product.category_label = cat.label
        product.hs_hint = cat.hs_hint
        product.cert_label = cat.cert_label
        product.cert_rub = cat.cert_rub
        product.has_dg_risk = product.has_dg_risk or dg
        product.has_sanction_risk = product.has_sanction_risk or sanct
        if duty_pct is None:
            product.duty_pct = cat.duty_pct
        if requires_cz is None:
            product.requires_cz = cat.requires_cz
            product.cz_note = cat.cz_note
        if is_radioelectronics is None:
            product.is_radioelectronics = cat.is_radioelectronics

    cat = CATEGORY_PROFILES.get(product.category_code, CATEGORY_PROFILES["general"])

    eff_currency = (currency or product.currency or "CNY").upper()
    if unit_price is not None and unit_price > 0:
        eff_price = float(unit_price)
    elif product.unit_price is not None and product.unit_price > 0:
        eff_price = float(product.unit_price)
    else:
        # Разумный стартовый ориентир, если площадка скрыла цену (пользователь сразу видит пометку!)
        eff_price = 50.0 if eff_currency == "CNY" else (7.0 if eff_currency == "USD" else 600.0)

    eff_qty = int(qty) if (qty and qty >= 1) else int(product.moq or cat.default_batch_qty)
    # Если 1688 вернул оптовые ступени priceTiers — автоматически подбираем цену под eff_qty!
    if unit_price is None and product.price_tiers:
        matched_tier_price = None
        for tier in sorted(product.price_tiers, key=lambda t: int(t.get("beginAmount") or 0)):
            try:
                if eff_qty >= int(tier.get("beginAmount") or 0) and float(tier.get("price") or 0) > 0:
                    matched_tier_price = float(tier["price"])
            except (TypeError, ValueError):
                continue
        if matched_tier_price is not None:
            eff_price = matched_tier_price

    # Опциональное обогащение 10-значным кодом ТН ВЭД ЕАЭС из локальной базы luxtendebant-ux/TN_VED
    if tnved_db_path and product.title:
        hits = lookup_tnved(product.title, tnved_db_path, limit=1)
        if hits:
            hit = hits[0]
            product.tnved_match_code = hit.code
            product.tnved_match_title = hit.title
            product.hs_hint = f"{hit.code} (ЕЭК/ЕТТ)"
            if duty_pct is None and hit.duty_pct is not None:
                product.duty_pct = hit.duty_pct
    eff_weight = float(unit_weight_kg) if (unit_weight_kg and unit_weight_kg > 0) else float(product.unit_weight_kg or cat.default_weight_kg)

    if product.unit_volume_m3 and product.unit_volume_m3 > 0:
        eff_vol = float(product.unit_volume_m3)
    else:
        # Оценка объёма от веса (типовая плотность категории, не плотнее кирпича и не легче воздуха)
        eff_vol = max(cat.default_volume_m3_per_unit * (eff_weight / max(cat.default_weight_kg, 0.05)), eff_weight / 450.0)

    eff_duty = float(duty_pct) if duty_pct is not None else float(product.duty_pct)
    eff_cz = bool(requires_cz) if requires_cz is not None else bool(product.requires_cz)
    eff_re = bool(is_radioelectronics) if is_radioelectronics is not None else bool(product.is_radioelectronics)
    cert_rub = float(product.cert_rub or cat.cert_rub)

    unit_cny = _convert_unit_price_to_cny(eff_price, eff_currency, cny_rate, usd_rate, eur_rate)
    amount_cny = unit_cny * eff_qty
    goods_rub = amount_cny * cny_rate
    total_weight = round(eff_weight * eff_qty, 2)
    total_vol = round(eff_vol * eff_qty, 3)

    agent_on_osno = tax_mode in ("osno22", "osno10", "art150")
    eff_agent_pct = agent_fee_pct if agent_on_osno else round(agent_fee_pct + 0.3, 2)
    eaeu_extra = _estimate_eaeu_broker_svh_rub(total_weight)

    routes: list[LandedCostResult] = []
    for rcode in ("sea_rail", "direct_rail", "auto_rf", "auto_eaeu", "air_svo"):
        f_usd = _estimate_freight_usd(rcode, total_weight, total_vol)  # type: ignore[arg-type]
        svh = _estimate_svh_rub(rcode, total_weight, total_vol)  # type: ignore[arg-type]
        routes.append(
            calculate_landed_cost(
                LandedCostInput(
                    amount_cny=amount_cny,
                    cny_rate=cny_rate,
                    usd_rate=usd_rate,
                    route=rcode,  # type: ignore[arg-type]
                    tax_mode=tax_mode,
                    weight_kg=max(total_weight, 0.5),
                    volume_m3=max(total_vol, 0.005),
                    units=eff_qty,
                    duty_pct=eff_duty,
                    freight_total_usd=f_usd,
                    agent_fee_pct=eff_agent_pct,
                    fx_spread_pct=fx_spread_pct,
                    agent_on_osno=agent_on_osno,
                    svh_terminal_rub=svh,
                    cert_rub=cert_rub,
                    requires_cz=eff_cz,
                    cz_label_rub_per_unit=cat.cz_label_rub_per_unit,
                    is_radioelectronics=eff_re,
                    eaeu_broker_svh_rub=eaeu_extra,
                    key_rate_pct=key_rate_pct,
                )
            )
        )

    by_code = {r.route: r for r in routes}

    # Выбор оптимального маршрута с учётом цены, сроков, оборотного капитала (КС 14%) и опасного груза (DG)
    if product.has_dg_risk:
        best = min([by_code["direct_rail"], by_code["sea_rail"], by_code["auto_rf"]], key=lambda x: x.net_landed_cost_rub)
        reason = "Обнаружены признаки опасного груза (аккумуляторы/жидкости/магниты) — авиа SVO-2 ограничено IATA DG, оптимально наземное плечо."
    elif total_weight <= 80 and (by_code["air_svo"].net_landed_cost_rub - by_code["auto_rf"].net_landed_cost_rub) <= max(25_000.0, goods_rub * 0.05):
        best = by_code["air_svo"]
        reason = "Небольшая партия ≤80 кг: авиа (5–9 дн.) близко по цене к авто, но экономит ~2 недели оборота."
    else:
        # Сравниваем Прямое ЖД vs Море+ЖД с учётом цены денег за 13 дн. при КС 14%
        rail, sea = by_code["direct_rail"], by_code["sea_rail"]
        cap_saved = sea.net_landed_cost_rub * (key_rate_pct / 100.0) * (13.0 / 365.0)
        if (rail.net_landed_cost_rub - sea.net_landed_cost_rub) <= cap_saved * 1.15:
            best = rail
            reason = (
                f"Прямое ЖД (22–32 дн.) экономит ~13 дн. оборота (≈{fmt_rub(cap_saved)} при КС {key_rate_pct:.0f}%) "
                "при минимальной переплате к Морю+ЖД и без перегрузки во Владивостоке."
            )
        else:
            best = sea
            reason = "Минимум полной себестоимости на 1 шт. и 1 кг — Море (VVO) + ЖД (оптимально при плановой закупке на склад)."

    # Расчёт порога консолидации (если фиксированные издержки: сбор + брокер + СС/ДС сильно раздувают цену 1 шт.)
    consol_qty: int | None = None
    consol_save: float | None = None
    if best.overhead_pct_of_goods > 35.0:
        cand_qty = max(eff_qty * 3, int(round(1_200_000.0 / max(unit_cny * cny_rate, 1.0))))
        if cand_qty > eff_qty:
            cand_w = eff_weight * cand_qty
            cand_v = eff_vol * cand_qty
            cand_res = calculate_landed_cost(
                LandedCostInput(
                    amount_cny=unit_cny * cand_qty,
                    cny_rate=cny_rate,
                    usd_rate=usd_rate,
                    route=best.route,
                    tax_mode=tax_mode,
                    weight_kg=max(cand_w, 0.5),
                    volume_m3=max(cand_v, 0.005),
                    units=cand_qty,
                    duty_pct=eff_duty,
                    freight_total_usd=_estimate_freight_usd(best.route, cand_w, cand_v),
                    agent_fee_pct=eff_agent_pct,
                    fx_spread_pct=fx_spread_pct,
                    agent_on_osno=agent_on_osno,
                    svh_terminal_rub=_estimate_svh_rub(best.route, cand_w, cand_v),
                    cert_rub=cert_rub,
                    requires_cz=eff_cz,
                    cz_label_rub_per_unit=cat.cz_label_rub_per_unit,
                    is_radioelectronics=eff_re,
                    eaeu_broker_svh_rub=_estimate_eaeu_broker_svh_rub(cand_w),
                    key_rate_pct=key_rate_pct,
                )
            )
            diff_u = best.cost_per_unit_rub - cand_res.cost_per_unit_rub
            if diff_u > 1.0:
                consol_qty = cand_qty
                consol_save = round(diff_u, 2)

    need_unk = goods_rub >= 3_000_000.0
    if product.marketplace in ("1688", "taobao", "tmall", "pinduoduo"):
        incoterms_pick = "EXW (завод КНР) через экспорт-агента"
    elif best.route == "sea_rail":
        incoterms_pick = "FOB (порт КНР — Шанхай/Нинбо/Циндао)"
    else:
        incoterms_pick = "FCA (завод/склад консолидации КНР)"

    warnings: list[str] = []
    if product.has_sanction_risk:
        warnings.append("🚨 <b>САНКЦИОННЫЙ / DUAL-USE СТОП:</b> в названии найдены маркеры двойного назначения — обязательна ручная проверка юристом и экспортным комплаенсом ДО оплаты!")
    if product.has_dg_risk:
        warnings.append("🔋 <b>Опасный груз (DG):</b> литий-ионные АКБ / жидкости / магниты — для Авиа нужны MSDS + UN38.3; безопаснее ЖД/Авто.")
    if eff_re:
        warnings.append("⚡️ <b>Радиоэлектроника (ПП РФ № 1638):</b> фикс. таможенный сбор <b>73 860 ₽</b> за 1 ДТ независимо от суммы партии — консолидируйте заказы!")
    if eff_cz:
        warnings.append(f"🏷 <b>«Честный ЗНАК»:</b> {cat.cz_note} (заложено {fmt_rub(best.cz_codes_rub + best.cz_label_rub)}).")
    if consol_qty and consol_save:
        cq_fmt = f"{consol_qty:,}".replace(",", " ")
        warnings.append(
            f"📦 <b>Эффект масштаба:</b> сейчас фикс. расходы (сбор + сертификация + брокер) раздувают наценку до "
            f"<b>+{fmt_pct(best.overhead_pct_of_goods, 1)}</b>. При укрупнении до <b>{cq_fmt} шт.</b> цена 1 шт. снизится на <b>{fmt_rub(consol_save)}</b>!"
        )
    if product.unit_price is None:
        warnings.append("ℹ️ Цена на странице не найдена (или сайт под капчей) — применён ориентир. Нажмите <b>«Уточнить цену / кол-во / вес»</b>!")
    elif product.used_default_weight:
        warnings.append("ℹ️ Точный вес на странице не указан — заложен типовой вес категории. Уточните вес коробки у поставщика!")

    # Персональная схема действий (7 шагов)
    mp_extra = (
        " Площадка внутренняя (нет прямой экспорт-лицензии) → нужен экспорт-агент в КНР, чтобы оформить экспортную ДТ и сохранить возврат НДС (tui shui 9–13%)."
        if product.marketplace in ("1688", "taobao", "tmall", "pinduoduo")
        else " Запросите у поставщика экспортную лицензию, CNAPS (12 знаков), SWIFT и инвойс/упаковочный лист с весом брутто."
    )
    unk_text = (
        "<b>ОБЯЗАТЕЛЕН УНК</b> (контракт ≥ 3 млн ₽, Инструкция 181-И / № 7489-У — поставить на учёт до оплаты!)."
        if need_unk
        else "УНК не требуется (сумма &lt; 3 млн ₽), но сохраните инвойс/акт/ДТ для банка (запрос по 115-ФЗ возможен при любой сумме)."
    )
    vat_step = (
        f"принять к вычету ввозной и агентский НДС 22% (<b>{fmt_rub(best.recoverable_vat_total_rub)}</b>) в книге покупок"
        if best.deductible
        else "учесть ввозной НДС 22% в себестоимости товара (Дт 41), при импорте >70% закупок перепроверить переход на 22% vs УСН 5%/7%"
    )
    cz_step = (
        f"Пополнить ЛК ГИС МТ ({CZ_CODE_PRICE_GROSS_2026:.2f} ₽/код × {eff_qty} шт. = {fmt_rub(best.cz_codes_rub)}), нанести Data Matrix на фабрике или тамож. складе и сформировать АТК до подачи ДТ."
        if eff_cz
        else "Обязательная маркировка «Честный ЗНАК» предварительно не выявлена — перед букингом перепроверить код ТН ВЭД в перечне ГИС МТ."
    )

    action_steps = [
        f"<b>Шаг 1. Проверка поставщика и карточки ({product.marketplace_label}):</b> сверить MOQ, фактический вес брутто и габариты коробки (L×W×H см).{mp_extra}",
        f"<b>Шаг 2. Код ТН ВЭД и сертификация:</b> ориентир ТН ВЭД <code>{product.hs_hint}</code> (пошлина ~{eff_duty:g}%). Подготовить: <b>{cat.cert_label}</b> (~{fmt_rub(cert_rub)}) — документ обязан действовать на дату регистрации ДТ!",
        f"<b>Шаг 3. Договор и Инкотермс:</b> выбрать <b>{incoterms_pick}</b>. В счёте перевозчика явно разделить фрахт ДО и ПОСЛЕ границы ЕАЭС (ст. 40 ТК ЕАЭС — экономия пошлины и НДС 22%!). Добавить оговорку о платеже 3-му лицу (ВС РФ № 303-ЭС26-8542).",
        f"<b>Шаг 4. Оплата и валютный контроль:</b> Контур А (прямой ВТБ Шанхай / CIPS ~1%) или Контур Б (агент РФ, отчёт ст. 1008 ГК; без A7A5!). {unk_text}",
        f"<b>Шаг 5. Маркировка:</b> {cz_step}",
        f"<b>Шаг 6. Доставка и СВХ ({ROUTE_META[best.route]['short']}, {best.days_range}):</b> забронировать ставку с проверкой объёмного веса (авиа ÷6000, авто ÷4000), полис <code>All Risks 0,20%</code>. Пополнить ЕЛС ФТС РФ за 1–2 раб. дня до подачи ЭДТ (пошлина {fmt_rub(best.duty_rub)} + сбор {fmt_rub(best.customs_fee_rub)} + НДС {fmt_rub(best.import_vat_rub)}). На СВХ Ворсино — вывезти в первые <b>2 бесплатных дня</b>!",
        f"<b>Шаг 7. Учёт и закрытие сделки:</b> оприходовать товар на Дт 41 (чистая себестоимость <b>{fmt_rub(best.cost_per_unit_rub)}/шт.</b>), {vat_step}. Передать ДТ, SWIFT и отчёт агента в банк в срок <b>15 раб. дней</b>. <i>(Если везёте авто через ЕАЭС KZ/KG — СПОТ ФЗ № 101-ФЗ: ДОПП за 2 дня + ОП 22% на КБК <code>{SPOT_KBK_2026}</code>!)</i>",
    ]

    return LinkSchemeResult(
        product=product,
        qty=eff_qty,
        unit_price=eff_price,
        currency=eff_currency,
        unit_weight_kg=eff_weight,
        unit_volume_m3=eff_vol,
        total_weight_kg=total_weight,
        total_volume_m3=total_vol,
        tax_mode=tax_mode,
        cny_rate=cny_rate,
        usd_rate=usd_rate,
        eur_rate=eur_rate,
        key_rate_pct=key_rate_pct,
        amount_cny=amount_cny,
        goods_rub=goods_rub,
        duty_pct=eff_duty,
        is_radioelectronics=eff_re,
        requires_cz=eff_cz,
        cert_rub=cert_rub,
        routes=routes,
        recommended_route=best.route,
        recommendation_reason=reason,
        need_unk=need_unk,
        incoterms_pick=incoterms_pick,
        consolidation_qty_hint=consol_qty,
        consolidation_saving_per_unit_rub=consol_save,
        warnings=warnings,
        action_steps=action_steps,
    )


def format_link_scheme_html(res: LinkSchemeResult) -> str:
    """Форматирует компактное и наглядное Telegram-сообщение (HTML ≤ 4000 символов)."""
    p = res.product
    title = html_lib.escape(p.title or "Товар по ссылке (название не считано)")
    status_badge = {
        "ok": "✅ считано автоматически",
        "partial": "⚠️ считано частично",
        "blocked": "🛡 капча площадки (ориентиры)",
        "error": "⚠️ страница не открылась",
        "manual": "✏️ ручные параметры",
    }.get(p.fetch_status, "")

    tax_label = "ОСНО 22% (с вычетом НДС)" if res.tax_mode in ("osno22", "osno10", "art150") else "УСН (без вычета ввозного НДС)"
    by_code = {r.route: r for r in res.routes}
    best = by_code[res.recommended_route]

    lines = [
        f"🔗 <b>Расчёт по ссылке — {html_lib.escape(p.marketplace_label)}</b>",
        f"<i>{status_badge}</i>",
        f"<b>{title}</b>",
        f"Категория: {html_lib.escape(p.category_label)}",
        (
            f"Партия: <b>{res.qty:,} шт.</b> × {res.unit_price:g} {res.currency} = "
            f"<b>{fmt_rub(res.goods_rub)}</b> ({res.amount_cny:,.0f} CNY)\n"
            f"Вес/объём: <b>{res.total_weight_kg:,.1f} кг</b> ({res.unit_weight_kg:g} кг/шт.) · {res.total_volume_m3:.2f} м³\n"
            f"Режим: <b>{tax_label}</b> · пошлина {res.duty_pct:g}% · сбор ПП № 1638: <b>{fmt_rub(best.customs_fee_rub)}</b>"
        ).replace(",", " "),
        "",
        "<b>5 официальных маршрутов (полная цена в РФ):</b>",
    ]
    for r in res.routes:
        star = "⭐ " if r.route == res.recommended_route else "• "
        lines.append(
            f"{star}<b>{ROUTE_META[r.route]['short']}</b> ({r.days_range}): "
            f"<code>{fmt_rub(r.net_landed_cost_rub)}</code> · "
            f"<b>{fmt_rub(r.cost_per_unit_rub)}/шт.</b> (+{fmt_pct(r.overhead_pct_of_goods, 1)})"
        )

    lines.extend([
        "",
        f"🏆 <b>Рекомендуем: {ROUTE_META[best.route]['short']}</b> — {html_lib.escape(res.recommendation_reason)}",
    ])

    if res.warnings:
        lines.append("")
        lines.extend(res.warnings)

    lines.extend(["", "🧭 <b>Пошаговая схема действий:</b>"])
    lines.extend(res.action_steps)

    lines.append(
        "\n<i>Курсы ЦБ: CNY "
        f"{res.cny_rate:.4f} / USD {res.usd_rate:.4f} · КС {res.key_rate_pct:.2f}%. "
        "Расчёт ориентировочный — точный код ТН ВЭД и котировку сверьте с брокером.</i>"
    )
    msg = "\n".join(lines)
    if len(msg) > 4000:
        msg = msg[:3960] + "\n<i>…(полный расчёт в КП .docx)</i>"
    return msg
