"""Калькулятор юнит-экономики WB / Ozon 2026 поверх белого импорта из КНР.

Чистая собственная реализация (MIT, без GPL-зависимостей и тяжёлых БД) с учётом:
- Реальных налогов РФ 2026: ОСНО (НДС 22% с вычетом ввозного НДС и НДС услуг МП + налог на прибыль 25%),
  УСН без НДС (≤ 20 млн ₽), УСН + НДС 5% (5/105), УСН + НДС 7% (7/107);
- Точной математики % выкупа (покатушки: эффективная логистика = доставка / выкуп + возврат × (1 - выкуп) / выкуп);
- Сравнения WB FBO / WB FBS / Ozon FBO / Ozon FBS и расчёта точки безубыточности и ROI на вложенный кэш.
"""
from __future__ import annotations

import html
from dataclasses import asdict, dataclass
from typing import Any, Literal

from core.calculator import fmt_rub

MarketplacePresetCode = Literal["wb_fbo", "wb_fbs", "ozon_fbo", "ozon_fbs"]

MP_PRESETS: dict[str, dict[str, Any]] = {
    "wb_fbo": {
        "code": "wb_fbo",
        "marketplace": "Wildberries",
        "scheme": "FBO (склад WB)",
        "short": "WB FBO",
        "commission_pct": 19.5,
        "delivery_rub": 78.0,
        "return_rub": 50.0,
        "buyout_pct": 85.0,
        "acquiring_pct": 1.5,
        "storage_rub": 12.0,
        "drr_pct": 8.0,
        "fulfillment_rub": 18.0,
    },
    "wb_fbs": {
        "code": "wb_fbs",
        "marketplace": "Wildberries",
        "scheme": "FBS (со своего склада)",
        "short": "WB FBS",
        "commission_pct": 21.5,
        "delivery_rub": 95.0,
        "return_rub": 50.0,
        "buyout_pct": 85.0,
        "acquiring_pct": 1.5,
        "storage_rub": 0.0,
        "drr_pct": 8.0,
        "fulfillment_rub": 30.0,
    },
    "ozon_fbo": {
        "code": "ozon_fbo",
        "marketplace": "Ozon",
        "scheme": "FBO (склад Ozon)",
        "short": "Ozon FBO",
        "commission_pct": 18.0,
        "delivery_rub": 89.0,
        "return_rub": 65.0,
        "buyout_pct": 88.0,
        "acquiring_pct": 1.5,
        "storage_rub": 14.0,
        "drr_pct": 9.0,
        "fulfillment_rub": 20.0,
    },
    "ozon_fbs": {
        "code": "ozon_fbs",
        "marketplace": "Ozon",
        "scheme": "FBS (со своего склада)",
        "short": "Ozon FBS",
        "commission_pct": 20.0,
        "delivery_rub": 115.0,
        "return_rub": 65.0,
        "buyout_pct": 88.0,
        "acquiring_pct": 1.5,
        "storage_rub": 0.0,
        "drr_pct": 9.0,
        "fulfillment_rub": 32.0,
    },
}


@dataclass
class UnitEconInput:
    retail_price_rub: float
    net_landed_cost_per_unit_rub: float      # чистая белая себестоимость 1 шт. (после вычета ввозного НДС на ОСНО)
    cash_out_per_unit_rub: float             # живые деньги (Cash Out) на 1 шт. (для ROI на вложенный кэш)
    units: int = 1000
    preset: MarketplacePresetCode = "wb_fbo"
    tax_mode: str = "osno22"                 # osno22 | osno10 | usn_exempt | usn5 | usn7 | art150
    usn_income_rate_pct: float = 6.0         # ставка УСН Доходы (6%) — при УСН 15% можно передать 15 (упрощ. или Д-Р)
    commission_pct: float | None = None
    delivery_rub: float | None = None
    return_rub: float | None = None
    buyout_pct: float | None = None
    acquiring_pct: float | None = None
    storage_rub: float | None = None
    drr_pct: float | None = None
    fulfillment_rub: float | None = None
    defect_pct: float = 1.5                  # брак / потери на складе МП (%)


@dataclass
class UnitEconResult:
    preset: str
    marketplace: str
    scheme: str
    short: str
    tax_mode: str
    retail_price_rub: float
    units: int
    # Себестоимость и вложения
    net_landed_cost_per_unit_rub: float
    cash_out_per_unit_rub: float
    defect_rub: float
    # Расходы маркетплейса (на 1 выкупленную единицу)
    commission_pct: float
    commission_rub: float
    buyout_pct: float
    effective_logistics_rub: float
    acquiring_rub: float
    storage_rub: float
    fulfillment_rub: float
    ads_drr_rub: float
    mp_total_costs_rub: float
    # Налоги РФ 2026
    output_vat_rub: float                    # исходящий НДС с розничной цены
    mp_services_vat_credit_rub: float        # вычет НДС 22/122 с услуг МП (только на ОСНО)
    vat_payable_on_sale_rub: float           # доплата НДС с наценки на продаже (на ОСНО) или полный НДС 5%/7%
    income_tax_rub: float                    # налог на прибыль 25% (ОСНО) или УСН 6%
    total_taxes_rub: float
    # Итоги
    net_profit_per_unit_rub: float
    net_profit_batch_rub: float
    batch_revenue_rub: float
    batch_investment_cash_rub: float
    margin_pct: float                        # чистая прибыль / розничная цена × 100%
    roi_pct: float                           # чистая прибыль / Cash Out на 1 шт. × 100%
    breakeven_price_rub: float               # минимальная безубыточная розничная цена
    target_price_25pct_rub: float            # рекомендуемая цена для чистой маржи 25%

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _solve_profit_for_price(
    price: float,
    *,
    net_cost: float,
    defect_pct: float,
    commission_pct: float,
    delivery_rub: float,
    return_rub: float,
    buyout_pct: float,
    acquiring_pct: float,
    storage_rub: float,
    fulfillment_rub: float,
    drr_pct: float,
    tax_mode: str,
    usn_income_rate_pct: float,
) -> dict[str, float]:
    p = max(1.0, float(price))
    b = max(0.15, min(1.0, float(buyout_pct) / 100.0))

    defect_rub = net_cost * max(0.0, defect_pct) / 100.0
    commission_rub = p * max(0.0, commission_pct) / 100.0
    effective_logistics_rub = (max(0.0, delivery_rub) / b) + (max(0.0, return_rub) * (1.0 - b) / b)
    acquiring_rub = p * max(0.0, acquiring_pct) / 100.0
    ads_drr_rub = p * max(0.0, drr_pct) / 100.0
    mp_total = (
        commission_rub
        + effective_logistics_rub
        + acquiring_rub
        + max(0.0, storage_rub)
        + max(0.0, fulfillment_rub)
        + ads_drr_rub
    )

    # Налоги РФ 2026
    vat_credit_mp = 0.0
    if tax_mode in ("osno22", "osno10", "art150"):
        vat_rate = 0.10 if tax_mode == "osno10" else 0.22
        output_vat = p * vat_rate / (1.0 + vat_rate)
        # Услуги WB/Ozon (комиссия, логистика, хранение, реклама) облагаются НДС 22% → вычет 22/122 на ОСНО
        vatable_mp_services = commission_rub + effective_logistics_rub + max(0.0, storage_rub) + ads_drr_rub
        vat_credit_mp = vatable_mp_services * (0.22 / 1.22)
        # Ввозной НДС уже вычтен в net_cost; здесь остаётся чистая нагрузка НДС с продажи минус НДС услуг МП
        vat_payable = max(0.0, output_vat - vat_credit_mp)
        rev_net = p - output_vat
        mp_net = mp_total - vat_credit_mp
        ebt = rev_net - (net_cost + defect_rub) - mp_net
        # Налог на прибыль организаций в РФ с 2025–2026 гг. = 25% (ФЗ № 176-ФЗ)
        income_tax = max(0.0, ebt * 0.25)
        net_profit = ebt - income_tax
        total_taxes = vat_payable + income_tax
    elif tax_mode in ("usn5", "usn7"):
        vat_rate = 0.05 if tax_mode == "usn5" else 0.07
        output_vat = p * vat_rate / (1.0 + vat_rate)
        vat_payable = output_vat
        rev_ex_vat = p - output_vat
        income_tax = rev_ex_vat * max(0.0, usn_income_rate_pct) / 100.0
        total_taxes = vat_payable + income_tax
        net_profit = p - (net_cost + defect_rub) - mp_total - total_taxes
    else:
        # usn_exempt (≤ 20 млн ₽ в 2026, без НДС)
        output_vat = 0.0
        vat_payable = 0.0
        income_tax = p * max(0.0, usn_income_rate_pct) / 100.0
        total_taxes = income_tax
        net_profit = p - (net_cost + defect_rub) - mp_total - total_taxes

    return {
        "defect_rub": defect_rub,
        "commission_rub": commission_rub,
        "effective_logistics_rub": effective_logistics_rub,
        "acquiring_rub": acquiring_rub,
        "ads_drr_rub": ads_drr_rub,
        "mp_total": mp_total,
        "output_vat": output_vat,
        "vat_credit_mp": vat_credit_mp,
        "vat_payable": vat_payable,
        "income_tax": income_tax,
        "total_taxes": total_taxes,
        "net_profit": net_profit,
    }


def _find_price_for_target_margin(target_margin_ratio: float, kwargs: dict[str, Any]) -> float:
    """Бинарный поиск точной розничной цены, при которой net_profit / price == target_margin_ratio."""
    lo = max(1.0, float(kwargs["net_cost"]))
    hi = max(lo * 4.0, 5_000.0)
    # Расширяем верхнюю границу при необходимости
    for _ in range(12):
        res_hi = _solve_profit_for_price(hi, **kwargs)
        if (res_hi["net_profit"] / hi) >= target_margin_ratio:
            break
        hi *= 2.0
    else:
        return round(hi, 2)

    for _ in range(40):
        mid = (lo + hi) / 2.0
        res_mid = _solve_profit_for_price(mid, **kwargs)
        if (res_mid["net_profit"] / mid) >= target_margin_ratio:
            hi = mid
        else:
            lo = mid
    return round(hi, 2)


def calculate_unit_economics(inp: UnitEconInput) -> UnitEconResult:
    """Рассчитывает полную юнит-экономику 1 SKU и партии на WB / Ozon по правилам 2026 года."""
    meta = MP_PRESETS.get(inp.preset, MP_PRESETS["wb_fbo"])
    commission_pct = float(inp.commission_pct if inp.commission_pct is not None else meta["commission_pct"])
    delivery_rub = float(inp.delivery_rub if inp.delivery_rub is not None else meta["delivery_rub"])
    return_rub = float(inp.return_rub if inp.return_rub is not None else meta["return_rub"])
    buyout_pct = float(inp.buyout_pct if inp.buyout_pct is not None else meta["buyout_pct"])
    acquiring_pct = float(inp.acquiring_pct if inp.acquiring_pct is not None else meta["acquiring_pct"])
    storage_rub = float(inp.storage_rub if inp.storage_rub is not None else meta["storage_rub"])
    drr_pct = float(inp.drr_pct if inp.drr_pct is not None else meta["drr_pct"])
    fulfillment_rub = float(inp.fulfillment_rub if inp.fulfillment_rub is not None else meta["fulfillment_rub"])

    price = max(1.0, float(inp.retail_price_rub))
    units = max(1, int(inp.units))
    net_cost = max(0.01, float(inp.net_landed_cost_per_unit_rub))
    cash_cost = max(0.01, float(inp.cash_out_per_unit_rub or net_cost))

    common_kw = dict(
        net_cost=net_cost,
        defect_pct=float(inp.defect_pct),
        commission_pct=commission_pct,
        delivery_rub=delivery_rub,
        return_rub=return_rub,
        buyout_pct=buyout_pct,
        acquiring_pct=acquiring_pct,
        storage_rub=storage_rub,
        fulfillment_rub=fulfillment_rub,
        drr_pct=drr_pct,
        tax_mode=str(inp.tax_mode),
        usn_income_rate_pct=float(inp.usn_income_rate_pct),
    )
    calc = _solve_profit_for_price(price, **common_kw)
    be_price = _find_price_for_target_margin(0.0, common_kw)
    target25_price = _find_price_for_target_margin(0.25, common_kw)

    net_profit = calc["net_profit"]
    margin_pct = (net_profit / price) * 100.0
    roi_pct = (net_profit / cash_cost) * 100.0

    return UnitEconResult(
        preset=meta["code"],
        marketplace=meta["marketplace"],
        scheme=meta["scheme"],
        short=meta["short"],
        tax_mode=str(inp.tax_mode),
        retail_price_rub=round(price, 2),
        units=units,
        net_landed_cost_per_unit_rub=round(net_cost, 2),
        cash_out_per_unit_rub=round(cash_cost, 2),
        defect_rub=round(calc["defect_rub"], 2),
        commission_pct=round(commission_pct, 2),
        commission_rub=round(calc["commission_rub"], 2),
        buyout_pct=round(buyout_pct, 1),
        effective_logistics_rub=round(calc["effective_logistics_rub"], 2),
        acquiring_rub=round(calc["acquiring_rub"], 2),
        storage_rub=round(storage_rub, 2),
        fulfillment_rub=round(fulfillment_rub, 2),
        ads_drr_rub=round(calc["ads_drr_rub"], 2),
        mp_total_costs_rub=round(calc["mp_total"], 2),
        output_vat_rub=round(calc["output_vat"], 2),
        mp_services_vat_credit_rub=round(calc["vat_credit_mp"], 2),
        vat_payable_on_sale_rub=round(calc["vat_payable"], 2),
        income_tax_rub=round(calc["income_tax"], 2),
        total_taxes_rub=round(calc["total_taxes"], 2),
        net_profit_per_unit_rub=round(net_profit, 2),
        net_profit_batch_rub=round(net_profit * units, 2),
        batch_revenue_rub=round(price * units, 2),
        batch_investment_cash_rub=round(cash_cost * units, 2),
        margin_pct=round(margin_pct, 1),
        roi_pct=round(roi_pct, 1),
        breakeven_price_rub=be_price,
        target_price_25pct_rub=target25_price,
    )


def compare_marketplaces(
    *,
    retail_price_rub: float,
    net_landed_cost_per_unit_rub: float,
    cash_out_per_unit_rub: float,
    units: int = 1000,
    tax_mode: str = "osno22",
    buyout_pct: float | None = None,
    drr_pct: float | None = None,
    commission_override_pct: float | None = None,
) -> list[UnitEconResult]:
    """Сравнивает 4 модели продаж (WB FBO / WB FBS / Ozon FBO / Ozon FBS) и сортирует по чистой прибыли."""
    out: list[UnitEconResult] = []
    for code in ("wb_fbo", "wb_fbs", "ozon_fbo", "ozon_fbs"):
        out.append(
            calculate_unit_economics(
                UnitEconInput(
                    retail_price_rub=retail_price_rub,
                    net_landed_cost_per_unit_rub=net_landed_cost_per_unit_rub,
                    cash_out_per_unit_rub=cash_out_per_unit_rub,
                    units=units,
                    preset=code,  # type: ignore[arg-type]
                    tax_mode=tax_mode,
                    buyout_pct=buyout_pct,
                    drr_pct=drr_pct,
                    commission_pct=commission_override_pct,
                )
            )
        )
    out.sort(key=lambda r: r.net_profit_per_unit_rub, reverse=True)
    return out


def suggest_default_retail_price(net_cost_per_unit: float) -> float:
    """Подбирает стартовую розничную цену (ориентир ×3,2 от белой себестоимости, не ниже 290 ₽)."""
    raw = max(290.0, float(net_cost_per_unit) * 3.2)
    if raw < 1000:
        return float(round(raw / 10.0) * 10)
    return float(round(raw / 50.0) * 50)


def format_unit_econ_html(
    results: list[UnitEconResult],
    *,
    title: str,
    partner_name: str = "",
) -> str:
    best = results[0]
    tax_labels = {
        "osno22": "ОСНО (НДС 22% с вычетом + прибыль 25%)",
        "osno10": "ОСНО (НДС 10% + прибыль 25%)",
        "usn_exempt": "УСН без НДС (≤ 20 млн ₽, 6%)",
        "usn5": "УСН 6% + НДС 5% (без вычета)",
        "usn7": "УСН 6% + НДС 7% (без вычета)",
    }
    tax_lbl = tax_labels.get(best.tax_mode, best.tax_mode)
    partner_line = f"🤝 Партнёр КНР: <b>{html.escape(partner_name)}</b>\n" if partner_name else ""

    lines = [
        "📊 <b>Юнит-экономика WB / Ozon 2026 (поверх белого импорта)</b>",
        f"📦 Товар: <b>{html.escape(title)}</b> ({best.units:,} шт.)",
        partner_line
        + f"🏷 Розничная цена: <b>{fmt_rub(best.retail_price_rub)}</b> | Белая себест.: <code>{fmt_rub(best.net_landed_cost_per_unit_rub)}/шт.</code>\n"
        + f"🏛 Налоги 2026: <i>{tax_lbl}</i>\n",
    ]

    for idx, r in enumerate(results, start=1):
        badge = " 🏆" if idx == 1 else ""
        sign = "✅" if r.net_profit_per_unit_rub > 0 else "🔴"
        lines.append(
            f"<b>{idx}. {r.short}</b>{badge} (комис. {r.commission_pct:.1f}%, выкуп {r.buyout_pct:.0f}%, ДРР {r.ads_drr_rub / r.retail_price_rub * 100:.0f}%)\n"
            f"   • Расходы МП: <code>{fmt_rub(r.mp_total_costs_rub)}</code> (логист. с возврат. {fmt_rub(r.effective_logistics_rub)})\n"
            f"   • Налоги РФ: <code>{fmt_rub(r.total_taxes_rub)}</code>\n"
            f"   • {sign} Чистая прибыль: <b>{fmt_rub(r.net_profit_per_unit_rub)}/шт.</b> "
            f"(маржа <b>{r.margin_pct:.1f}%</b> · ROI <b>{r.roi_pct:.0f}%</b>)\n"
            f"   • Прибыль с партии: <b>{fmt_rub(r.net_profit_batch_rub)}</b>"
        )

    lines.append(
        f"\n🎯 <b>Ориентиры цены ({best.short}):</b>\n"
        f"• Точка безубыточности (0%): <code>{fmt_rub(best.breakeven_price_rub)}</code>\n"
        f"• Целевая цена под 25% чистой маржи: <b>{fmt_rub(best.target_price_25pct_rub)}</b>\n\n"
        f"<i>Нажмите «✏️ Задать свою цену / % выкупа», чтобы пересчитать под вашу карточку WB/Ozon, "
        f"или сразу закрепите белую поставку через партнёра!</i>"
    )
    return "\n".join(lines)
