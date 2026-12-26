"""Модуль логистики, таможенных сборов (ПП РФ № 1638, 2026), СПОТ ЕАЭС и полного Landed Cost (РФ → КНР)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

RouteCode = Literal["sea_rail", "direct_rail", "auto_rf", "auto_eaeu", "air_svo"]
ProfileCode = Literal["small_500kg", "lcl_500k", "fcl_40hq"]
TaxRegime = Literal["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"]

# ПП РФ от 23.10.2025 № 1638 (ред. ПП РФ № 1637), действует с 01.01.2026
CUSTOMS_FEE_TIERS_2026: list[tuple[float, float]] = [
    (200_000.0, 1_231.0),
    (450_000.0, 2_462.0),
    (1_200_000.0, 4_924.0),
    (2_700_000.0, 13_541.0),
    (4_200_000.0, 18_465.0),
    (5_500_000.0, 21_344.0),
    (10_000_000.0, 49_240.0),
    (float("inf"), 73_860.0),
]

RADIOELECTRONICS_FIXED_FEE_2026 = 73_860.0  # ПП РФ № 1638: фикс. ставка независимо от ТС
CZ_CODE_PRICE_NET_2026 = 0.50                # ПП РФ № 577: 50 коп. без НДС
CZ_CODE_PRICE_GROSS_2026 = 0.61              # 50 коп. + НДС 22% (с 01.01.2026)
VAT_RATE_BASE_2026 = 0.22
SPOT_KBK_2026 = "182 1 04 03000 01 1000 110" # ФЗ от 17.04.2026 № 101-ФЗ

# Реалистичные ориентиры 2026 (USD = 82.7624 ₽, CNY = 12.3063 ₽, проверка 23.12.2026)
ROUTE_META: dict[RouteCode, dict] = {
    "sea_rail": {
        "name": "Море (Владивосток) + ЖД до Москвы",
        "short": "Море+ЖД (VVO)",
        "border_point": "порт Владивосток / ВМТП / VSC",
        "days_min": 35,
        "days_max": 45,
        "pre_border_share": 0.60,   # доля фрахта до границы ЕАЭС (входит в ТС!)
        "is_eaeu_transit": False,
        "vol_factor_kg_per_m3": 1000.0,
    },
    "direct_rail": {
        "name": "Прямое ЖД (Сиань/Шанхай → Ворсино)",
        "short": "Прямое ЖД",
        "border_point": "Забайкальск / Наушки",
        "days_min": 22,
        "days_max": 32,
        "pre_border_share": 0.48,
        "is_eaeu_transit": False,
        "vol_factor_kg_per_m3": 333.0,
    },
    "auto_rf": {
        "name": "Авто прямой (Маньчжурия → Забайкальск → МСК)",
        "short": "Авто РФ (Забайкальск)",
        "border_point": "МАПП Забайкальск",
        "days_min": 16,
        "days_max": 25,
        "pre_border_share": 0.30,
        "is_eaeu_transit": False,
        "vol_factor_kg_per_m3": 250.0,  # объёмный вес 1 м³ = 250 кг (L×W×H/4000)
    },
    "auto_eaeu": {
        "name": "Авто через ЕАЭС (Хоргос → KZ/KG → РФ, СПОТ)",
        "short": "Авто ЕАЭС (KZ/KG+СПОТ)",
        "border_point": "Хоргос (граница CN-KZ)",
        "days_min": 22,
        "days_max": 32,
        "pre_border_share": 0.22,
        "is_eaeu_transit": True,
        "vol_factor_kg_per_m3": 250.0,
    },
    "air_svo": {
        "name": "Авиа (Шанхай/Гуанчжоу → Шереметьево SVO-2)",
        "short": "Авиа (SVO-2)",
        "border_point": "а/п Шереметьево (SVO-2)",
        "days_min": 5,
        "days_max": 9,
        "pre_border_share": 0.96,   # почти весь авиафрахт до аэропорта прибытия РФ!
        "is_eaeu_transit": False,
        "vol_factor_kg_per_m3": 167.0,  # объёмный вес 1 м³ = 167 кг (L×W×H/6000)
    },
}

# 3 эталонных профиля груза (совпадают с запросом "Все вместе")
CARGO_PROFILES: dict[ProfileCode, dict] = {
    "small_500kg": {
        "label": "Малый / срочный (электроника, гр. 85)",
        "short": "Малый 500 кг",
        "origin_cn": "Шэньчжэнь / Гуанчжоу",
        "hs_code": "8517 / 8504 (радиоэлектроника)",
        "amount_cny": 200_000.0,
        "weight_kg": 500.0,
        "volume_m3": 2.0,
        "units": 2_000,
        "duty_pct": 5.0,
        "is_radioelectronics": True,   # ПП № 1638: фикс. 73 860 ₽!
        "requires_cz": True,           # Радиоэлектроника в ЧЗ с 01.05.2026
        "cert_type": "СС ТР ТС 004/020 (партия)",
        "cert_rub": 65_000.0,
        "freight_usd": {
            "sea_rail": 625.0,         # мин. LCL ставки
            "direct_rail": 775.0,
            "auto_rf": 1_200.0,
            "auto_eaeu": 1_100.0,
            "air_svo": 2_050.0,        # $4.10/кг × 500 кг
        },
        "svh_terminal_rub": {
            "sea_rail": 22_000.0,
            "direct_rail": 19_000.0,
            "auto_rf": 16_000.0,
            "auto_eaeu": 12_000.0,     # только выдача РФ (основной СВХ в KZ/KG ниже)
            "air_svo": 15_175.0,       # 500 × 28.54 + ДО1/ДО2 665 + телегр. 240
        },
        "eaeu_broker_svh_rub": 35_000.0,
    },
    "lcl_500k": {
        "label": "Эталон LCL (пром. приборы / запчасти, гр. 84/90)",
        "short": "Эталон 500k CNY (LCL)",
        "origin_cn": "Шанхай / Нинбо",
        "hs_code": "8481 / 9031 (арматура / приборы)",
        "amount_cny": 500_000.0,
        "weight_kg": 1_500.0,
        "volume_m3": 6.5,
        "units": 1_500,
        "duty_pct": 10.0,
        "is_radioelectronics": False,
        "requires_cz": False,
        "cert_type": "ДС ТР ТС 010/020 + госпошлина ФСА",
        "cert_rub": 21_500.0,
        "freight_usd": {
            "sea_rail": 1_575.0,       # $1.05/кг × 1500
            "direct_rail": 2_025.0,    # $1.35/кг × 1500
            "auto_rf": 3_150.0,        # $2.10/кг × 1500
            "auto_eaeu": 2_925.0,      # $1.95/кг × 1500
            "air_svo": 5_700.0,        # $3.80/кг × 1500
        },
        "svh_terminal_rub": {
            "sea_rail": 32_000.0,
            "direct_rail": 28_000.0,
            "auto_rf": 24_000.0,
            "auto_eaeu": 16_000.0,
            "air_svo": 43_715.0,       # 1500 × 28.54 + 665 + 240
        },
        "eaeu_broker_svh_rub": 55_000.0,
    },
    "fcl_40hq": {
        "label": "Контейнер FCL 40'HQ (оборудование / ТНП, гр. 84/94)",
        "short": "FCL 40'HQ (18 т)",
        "origin_cn": "Шанхай / Нинбо / Циндао",
        "hs_code": "8422 / 9403 (оборудование / мебель)",
        "amount_cny": 2_000_000.0,
        "weight_kg": 18_000.0,
        "volume_m3": 60.0,
        "units": 4_000,
        "duty_pct": 10.0,
        "is_radioelectronics": False,
        "requires_cz": True,           # пример ТНП/легпром/маркируемая партия
        "cert_type": "СС ТР ТС (серия/партия) + испытания",
        "cert_rub": 85_000.0,
        "freight_usd": {
            "sea_rail": 6_580.0,       # chinalogist.ru май 2026: 40HQ Шанхай→МСК
            "direct_rail": 7_700.0,    # chinalogist.ru май 2026: 40HQ прямое ЖД
            "auto_rf": 12_800.0,       # chinalogist.ru май 2026: еврофура Забайкальск
            "auto_eaeu": 11_600.0,     # транзит CN→KZ/KG→МСК
            "air_svo": 64_800.0,       # $3.60/кг экстренная консолидация/чартер
        },
        "svh_terminal_rub": {
            "sea_rail": 56_300.0,      # экспед. порт 7500 + Ворсино/МКАД 48800 (НВ Транс 2026)
            "direct_rail": 51_850.0,   # Ворсино 48800 + сопров. ДТ 3050 (НВ Транс 2026)
            "auto_rf": 45_000.0,       # СВХ + выгрузка/ПРР еврофуры
            "auto_eaeu": 25_000.0,     # РФ-часть + выдача
            "air_svo": 514_625.0,      # 18000 × 28.54 + 665 + 240
        },
        "eaeu_broker_svh_rub": 95_000.0,
    },
}


def calculate_customs_fee_2026(customs_value_rub: float, is_radioelectronics: bool = False) -> float:
    """Точная шкала таможенных сборов РФ с 01.01.2026 (ПП РФ от 23.10.2025 № 1638)."""
    if is_radioelectronics:
        return RADIOELECTRONICS_FIXED_FEE_2026
    tc = max(0.0, customs_value_rub)
    for ceiling, fee in CUSTOMS_FEE_TIERS_2026:
        if tc <= ceiling:
            return fee
    return RADIOELECTRONICS_FIXED_FEE_2026


def calculate_chestny_znak_rub(units: int, label_print_per_unit_rub: float = 2.0) -> tuple[float, float, float]:
    """Возвращает (коды_с_НДС_22%, печать_и_нанесение, итого_ЧЗ_₽)."""
    u = max(0, int(units))
    codes_gross = u * CZ_CODE_PRICE_GROSS_2026
    labeling = u * max(0.0, label_print_per_unit_rub)
    return codes_gross, labeling, codes_gross + labeling


@dataclass
class LandedCostInput:
    amount_cny: float
    cny_rate: float = 12.3063
    usd_rate: float = 82.7624
    route: RouteCode = "direct_rail"
    tax_mode: TaxRegime = "osno22"
    weight_kg: float = 1_500.0
    volume_m3: float = 6.5
    units: int = 1_500
    duty_pct: float = 10.0
    freight_total_usd: float = 2_025.0
    pre_border_share: float | None = None
    insurance_pct: float = 0.20
    # Платёжный контур (стыковка с core/calculator.py — Контур Б по умолчанию)
    agent_fee_pct: float = 2.5
    fx_spread_pct: float = 1.0
    agent_on_osno: bool = True
    # Сопутствующие расходы 2026
    broker_dt_rub: float = 17_000.0       # ДТ до 5 кодов (Declarant-Rus 2026)
    svh_terminal_rub: float = 28_000.0    # СВХ / терминальная обработка / ПРР
    rf_local_delivery_rub: float = 0.0    # доп. последняя миля (если не вкл. в СВХ/тариф)
    cert_rub: float = 21_500.0            # ДС / СС / отказное письмо
    requires_cz: bool = False             # Маркировка «Честный ЗНАК» (0,61 ₽/код + нанес.)
    cz_label_rub_per_unit: float = 2.0
    eco_recycling_rub: float = 0.0        # экосбор / утильсбор (если применимо)
    is_radioelectronics: bool = False     # фикс. сбор 73 860 ₽ по ПП РФ № 1638
    # Специфика ЕАЭС / СПОТ (ФЗ № 101-ФЗ)
    eaeu_broker_svh_rub: float = 95_000.0 # растаможка KZ/KG + СВХ + транзит
    spot_dopp_rub: float = 15_000.0       # ДОПП + QR + администрирование КНД 1151088
    key_rate_pct: float = 14.0            # для оценки цены заморозки НДС / ОП СПОТ
    vat_hold_months: float = 3.0


@dataclass
class LandedCostResult:
    route: RouteCode
    route_name: str
    days_range: str
    is_eaeu_transit: bool
    # База и платёжный блок
    goods_rub: float
    fx_spread_rub: float
    agent_fee_net_rub: float
    agent_vat_rub: float
    # Логистика (разделение ДО и ПОСЛЕ границы ЕАЭС — ст. 40 ТК ЕАЭС!)
    freight_total_rub: float
    freight_pre_border_rub: float
    freight_post_border_rub: float
    insurance_rub: float
    chargeable_weight_kg: float
    # Таможня
    customs_value_rub: float
    duty_rub: float
    customs_fee_rub: float
    import_vat_rate_pct: float
    import_vat_rub: float
    # Сопутствующие и ЕАЭС/СПОТ
    broker_dt_rub: float
    svh_terminal_rub: float
    rf_local_delivery_rub: float
    cert_rub: float
    cz_codes_rub: float
    cz_label_rub: float
    eco_recycling_rub: float
    eaeu_broker_svh_rub: float
    spot_dopp_rub: float
    spot_security_deposit_rub: float      # ОП в бюджет ДО въезда в РФ (КБК 182 1 04 03000 01 1000 110)
    # Итоги
    deductible: bool
    services_vat_recoverable_rub: float   # вычет НДС 22% с услуг РФ (брокер/СВХ/агент) — упрощ. оценка
    recoverable_vat_total_rub: float
    cash_out_rub: float                   # полный денежный отток до вычета НДС
    net_landed_cost_rub: float            # чистая себестоимость партии
    overhead_pct_of_goods: float          # (net_landed_cost - goods) / goods × 100%
    cost_per_kg_rub: float
    cost_per_unit_rub: float
    vat_cash_gap_cost_rub: float          # цена отвлечения оборотного капитала (КС 14%)

    def to_dict(self) -> dict:
        return asdict(self)


def calculate_landed_cost(inp: LandedCostInput) -> LandedCostResult:
    """Полный расчёт Landed Cost партии РФ → КНР с разделением до/после границы, ПП № 1638 и СПОТ."""
    meta = ROUTE_META[inp.route]
    goods = inp.amount_cny * inp.cny_rate
    fx_spread = goods * max(0.0, inp.fx_spread_pct) / 100.0
    agent_fee_net = (goods + fx_spread) * max(0.0, inp.agent_fee_pct) / 100.0
    agent_vat = agent_fee_net * VAT_RATE_BASE_2026 if inp.agent_on_osno else 0.0

    # Объёмный vs фактический вес (информативно)
    vol_weight = inp.volume_m3 * meta["vol_factor_kg_per_m3"]
    chargeable = max(inp.weight_kg, vol_weight) if inp.route == "air_svo" else inp.weight_kg

    freight_total = inp.freight_total_usd * inp.usd_rate
    pre_share = meta["pre_border_share"] if inp.pre_border_share is None else max(0.0, min(1.0, inp.pre_border_share))
    freight_pre = freight_total * pre_share
    freight_post = freight_total - freight_pre
    insurance = (goods + freight_pre) * max(0.0, inp.insurance_pct) / 100.0

    # Таможенная стоимость (Метод 1, ст. 39–40 ТК ЕАЭС): ТОЛЬКО плечо до границы ЕАЭС + страховка!
    # Комиссия агента покупателя НЕ входит (при правильном договоре, ВС РФ № 303-ЭС26-8542).
    tc = goods + freight_pre + insurance
    duty = tc * max(0.0, inp.duty_pct) / 100.0
    customs_fee = calculate_customs_fee_2026(tc, is_radioelectronics=inp.is_radioelectronics)

    if inp.tax_mode == "osno22":
        vat_rate, deductible = 0.22, True
    elif inp.tax_mode == "osno10":
        vat_rate, deductible = 0.10, True
    elif inp.tax_mode == "art150":
        vat_rate, deductible = 0.0, True
    else:
        vat_rate, deductible = 0.22, False

    imp_vat = (tc + duty) * vat_rate

    cz_codes, cz_label, _ = calculate_chestny_znak_rub(inp.units, inp.cz_label_rub_per_unit) if inp.requires_cz else (0.0, 0.0, 0.0)

    is_eaeu = bool(meta["is_eaeu_transit"])
    eaeu_extra = inp.eaeu_broker_svh_rub if is_eaeu else 0.0
    spot_dopp = inp.spot_dopp_rub if is_eaeu else 0.0
    # В режиме СПОТ (с 01.07.2026) ОП = предполагаемый ввозной НДС 22% (вносится ЗАРАНЕЕ, за 2 дня до границы РФ!)
    # Позже засчитывается в счёт косвенного НДС по КНД 1151088 — т.е. это не доп. налог, а заморозка кэша!
    spot_deposit = imp_vat if is_eaeu else 0.0

    # Справочно: НДС 22% внутри российских счетов (брокер, СВХ, последняя миля, коды ЧЗ — консервативно без выделения)
    rf_services_gross = inp.broker_dt_rub + inp.svh_terminal_rub + inp.rf_local_delivery_rub + cz_codes
    # Для честности и сопоставимости с прошлыми расчётами вычитаем только явно выделенный НДС: ввозной + агентский
    recov_vat = (imp_vat + agent_vat) if deductible else 0.0
    services_vat_hint = (rf_services_gross * 22.0 / 122.0) if deductible else 0.0

    cash_out = (
        goods + fx_spread + agent_fee_net + agent_vat
        + freight_total + insurance
        + duty + customs_fee + imp_vat
        + inp.broker_dt_rub + inp.svh_terminal_rub + inp.rf_local_delivery_rub
        + inp.cert_rub + cz_codes + cz_label + inp.eco_recycling_rub
        + eaeu_extra + spot_dopp
    )
    net_cost = cash_out - recov_vat
    overhead_pct = ((net_cost - goods) / goods * 100.0) if goods > 0 else 0.0
    per_kg = (net_cost / inp.weight_kg) if inp.weight_kg > 0 else 0.0
    per_unit = (net_cost / inp.units) if inp.units > 0 else 0.0

    # Цена заморозки ввозного НДС / ОП СПОТ по ключевой ставке ЦБ (на ЕАЭС +15 дн. дольше из-за резерва ДОПП!)
    hold_months = inp.vat_hold_months + (0.5 if is_eaeu else 0.0)
    vat_gap = imp_vat * (inp.key_rate_pct / 100.0) * (hold_months / 12.0) if (deductible and imp_vat > 0) else 0.0

    return LandedCostResult(
        route=inp.route,
        route_name=meta["name"],
        days_range=f"{meta['days_min']}–{meta['days_max']} дн.",
        is_eaeu_transit=is_eaeu,
        goods_rub=goods,
        fx_spread_rub=fx_spread,
        agent_fee_net_rub=agent_fee_net,
        agent_vat_rub=agent_vat,
        freight_total_rub=freight_total,
        freight_pre_border_rub=freight_pre,
        freight_post_border_rub=freight_post,
        insurance_rub=insurance,
        chargeable_weight_kg=chargeable,
        customs_value_rub=tc,
        duty_rub=duty,
        customs_fee_rub=customs_fee,
        import_vat_rate_pct=vat_rate * 100.0,
        import_vat_rub=imp_vat,
        broker_dt_rub=inp.broker_dt_rub,
        svh_terminal_rub=inp.svh_terminal_rub,
        rf_local_delivery_rub=inp.rf_local_delivery_rub,
        cert_rub=inp.cert_rub,
        cz_codes_rub=cz_codes,
        cz_label_rub=cz_label,
        eco_recycling_rub=inp.eco_recycling_rub,
        eaeu_broker_svh_rub=eaeu_extra,
        spot_dopp_rub=spot_dopp,
        spot_security_deposit_rub=spot_deposit,
        deductible=deductible,
        services_vat_recoverable_rub=services_vat_hint,
        recoverable_vat_total_rub=recov_vat,
        cash_out_rub=cash_out,
        net_landed_cost_rub=net_cost,
        overhead_pct_of_goods=overhead_pct,
        cost_per_kg_rub=per_kg,
        cost_per_unit_rub=per_unit,
        vat_cash_gap_cost_rub=vat_gap,
    )


def compare_all_routes_for_profile(
    profile_code: ProfileCode,
    tax_mode: TaxRegime = "osno22",
    cny_rate: float = 12.3063,
    usd_rate: float = 82.7624,
    agent_fee_pct: float = 2.5,
    fx_spread_pct: float = 1.0,
    key_rate_pct: float = 14.0,
) -> list[LandedCostResult]:
    """Считает все 5 официальных маршрутов для выбранного эталонного профиля груза."""
    prof = CARGO_PROFILES[profile_code]
    agent_on_osno = tax_mode in ("osno22", "osno10", "art150")
    out: list[LandedCostResult] = []
    for route in ("sea_rail", "direct_rail", "auto_rf", "auto_eaeu", "air_svo"):
        res = calculate_landed_cost(
            LandedCostInput(
                amount_cny=prof["amount_cny"],
                cny_rate=cny_rate,
                usd_rate=usd_rate,
                route=route,  # type: ignore[arg-type]
                tax_mode=tax_mode,
                weight_kg=prof["weight_kg"],
                volume_m3=prof["volume_m3"],
                units=prof["units"],
                duty_pct=prof["duty_pct"],
                freight_total_usd=prof["freight_usd"][route],
                agent_fee_pct=agent_fee_pct if agent_on_osno else round(agent_fee_pct + 0.3, 2),
                fx_spread_pct=fx_spread_pct,
                agent_on_osno=agent_on_osno,
                svh_terminal_rub=prof["svh_terminal_rub"][route],
                cert_rub=prof["cert_rub"],
                requires_cz=prof["requires_cz"],
                is_radioelectronics=prof["is_radioelectronics"],
                eaeu_broker_svh_rub=prof["eaeu_broker_svh_rub"],
                key_rate_pct=key_rate_pct,
            )
        )
        out.append(res)
    return out
