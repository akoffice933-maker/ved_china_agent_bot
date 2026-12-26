"""Детерминированное расчётное ядро ВЭД (ООО РФ → Китай, нормы 2026 г.)."""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Literal

TaxMode = Literal["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"]
ChannelCode = Literal["bank_a", "agent_osno", "agent_usn", "crypto_v"]

TAX_META: dict[str, dict[str, str]] = {
    "osno22": {"label": "ОСНО · НДС 22% (с вычетом)"},
    "osno10": {"label": "ОСНО · НДС 10% (льготные товары)"},
    "usn_exempt": {"label": "УСН до 20 млн (освобожд. ст. 145)"},
    "usn5": {"label": "УСН 5% (без вычета ввозного НДС)"},
    "usn7": {"label": "УСН 7% (без вычета ввозного НДС)"},
    "art150": {"label": "ОСНО · ст. 150 НК (0% ввозн. НДС)"},
}

CHANNEL_META: dict[str, dict[str, str]] = {
    "bank_a": {"short": "Контур А · Прямой банк (ВТБ/CIPS)"},
    "agent_osno": {"short": "Контур Б · Агент РФ ОСНО (+НДС 22%)"},
    "agent_usn": {"short": "Контур Б · Агент РФ УСН (0% НДС)"},
    "crypto_v": {"short": "Контур В · ФЗ № 282-ФЗ (≠A7A5)"},
}


def fmt_rub(val: float) -> str:
    return f"{round(val):,}".replace(",", "\u00a0") + "\u00a0₽"


def fmt_pct(val: float, digits: int = 2) -> str:
    return f"{val:.{digits}f}".replace(".", ",") + "%"


@dataclass
class QuoteInput:
    amount: float
    currency: str = "CNY"             # CNY | USD | EUR | RUB
    fx_rate: float = 12.3063          # Официальный курс ЦБ к RUB
    channel: ChannelCode = "agent_osno"
    tax_mode: TaxMode = "osno22"
    freight_rub: float = 0.0          # Доставка до границы ЕАЭС + страховка
    duty_pct: float = 10.0            # Ввозная пошлина (%)
    customs_fee_rub: float = 0.0      # Таможенный сбор (по ПП РФ — вручную)
    agent_fee_pct: float = 2.5        # Комиссия канала / агента (без НДС)
    fx_spread_pct: float = 1.0        # Спред к курсу ЦБ (%)
    include_fee_in_tc: bool = False   # Консервативно: ст. 40 ТК ЕАЭС
    key_rate_pct: float = 14.0        # КС ЦБ для оценки кэш-разрыва НДС
    vat_hold_months: float = 3.0      # Средний срок заморозки ввозного НДС на ОСНО
    agent_fee_includes_vat: bool = False  # True = ставка агента уже включает НДС 22%


@dataclass
class QuoteResult:
    input: QuoteInput
    goods_rub: float
    spread_rub: float
    fee_net_rub: float
    agent_vat_rub: float
    freight_rub: float
    customs_value_rub: float
    duty_rub: float
    vat_base_rub: float
    import_vat_rub: float
    import_vat_rate_pct: float
    customs_fee_rub: float
    cash_out_rub: float
    recoverable_vat_rub: float
    net_cost_rub: float
    pay_infra_nonrecov_rub: float
    pay_infra_pct: float
    deductible: bool
    need_unk: bool
    vat_cash_gap_cost_rub: float      # Цена заморозки ввозного НДС по КС ЦБ
    st40_delta_duty_rub: float        # Доп. пошлина, если ФТС включит комиссию в ТС
    st40_delta_vat_rub: float         # Доп. ввозной НДС при ст. 40 ТК ЕАЭС

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


def calculate_import_quote(inp: QuoteInput) -> QuoteResult:
    """Точный расчёт партии импорта из КНР (с НДС / без НДС / ст. 150 / ст. 40)."""
    if inp.amount <= 0 or inp.fx_rate <= 0:
        raise ValueError("Сумма инвойса и курс валюты должны быть больше 0")

    goods = inp.amount * inp.fx_rate
    spread = goods * max(0.0, inp.fx_spread_pct) / 100.0
    raw_fee = (goods + spread) * max(0.0, inp.agent_fee_pct) / 100.0

    # НДС на вознаграждение агента
    if inp.channel == "agent_osno":
        if inp.agent_fee_includes_vat:
            agent_vat = raw_fee * (22.0 / 122.0)
            fee_net = raw_fee - agent_vat
        else:
            fee_net = raw_fee
            agent_vat = fee_net * 0.22
    else:
        # Банк (ст. 149 НК), агент на УСН (ст. 145 НК), передача ЦВ (ст. 146 НК) — без НДС
        fee_net = raw_fee
        agent_vat = 0.0

    # Ставка ввозного НДС и право на вычет
    if inp.tax_mode == "osno22":
        imp_vat_rate, deductible = 0.22, True
    elif inp.tax_mode == "osno10":
        imp_vat_rate, deductible = 0.10, True
    elif inp.tax_mode == "art150":
        imp_vat_rate, deductible = 0.0, True   # Освобождение ввоза по ст. 150 НК РФ
    else:
        # usn_exempt | usn5 | usn7 — ввозной НДС 22% БЕЗ права на вычет!
        imp_vat_rate, deductible = 0.22, False

    duty_rate = max(0.0, inp.duty_pct) / 100.0
    tc = goods + max(0.0, inp.freight_rub) + (fee_net if inp.include_fee_in_tc else 0.0)
    duty = tc * duty_rate
    vat_base = tc + duty
    imp_vat = vat_base * imp_vat_rate

    cash_out = goods + spread + fee_net + agent_vat + max(0.0, inp.freight_rub) + duty + imp_vat + max(0.0, inp.customs_fee_rub)
    recov = (imp_vat + agent_vat) if deductible else 0.0
    net_cost = cash_out - recov

    pay_infra = spread + fee_net + (0.0 if deductible else agent_vat)
    pay_infra_pct = (pay_infra / goods * 100.0) if goods > 0 else 0.0

    # Цена кассового разрыва (только для возмещаемого ввозного НДС)
    vat_gap_cost = (
        imp_vat * (max(0.0, inp.key_rate_pct) / 100.0) * (max(0.0, inp.vat_hold_months) / 12.0)
        if deductible and imp_vat > 0
        else 0.0
    )

    # Чувствительность к ст. 40 ТК ЕАЭС (если комиссия не была включена в ТС)
    if inp.channel in ("agent_osno", "agent_usn") and not inp.include_fee_in_tc:
        st40_duty = fee_net * duty_rate
        st40_vat = (fee_net + st40_duty) * imp_vat_rate
    else:
        st40_duty = 0.0
        st40_vat = 0.0

    return QuoteResult(
        input=inp,
        goods_rub=goods,
        spread_rub=spread,
        fee_net_rub=fee_net,
        agent_vat_rub=agent_vat,
        freight_rub=max(0.0, inp.freight_rub),
        customs_value_rub=tc,
        duty_rub=duty,
        vat_base_rub=vat_base,
        import_vat_rub=imp_vat,
        import_vat_rate_pct=imp_vat_rate * 100.0,
        customs_fee_rub=max(0.0, inp.customs_fee_rub),
        cash_out_rub=cash_out,
        recoverable_vat_rub=recov,
        net_cost_rub=net_cost,
        pay_infra_nonrecov_rub=pay_infra,
        pay_infra_pct=pay_infra_pct,
        deductible=deductible,
        need_unk=(goods >= 3_000_000.0),
        vat_cash_gap_cost_rub=vat_gap_cost,
        st40_delta_duty_rub=st40_duty,
        st40_delta_vat_rub=st40_vat,
    )


def compare_channels_for_client(
    amount: float,
    currency: str,
    fx_rate: float,
    tax_mode: TaxMode,
    freight_rub: float = 0.0,
    duty_pct: float = 10.0,
    customs_fee_rub: float = 0.0,
    agent_fee_pct: float = 2.5,
    fx_spread_pct: float = 1.0,
) -> list[tuple[str, QuoteResult]]:
    """Сравнивает 4 канала (А / Б-ОСНО / Б-УСН / В-ФЗ282) для одной сделки клиента."""
    configs: list[tuple[str, ChannelCode, float, float]] = [
        ("Контур А · Прямой банк (ВТБ Шанхай / CIPS)", "bank_a", 1.0, 0.5),
        ("Контур Б · Агент РФ на ОСНО (+НДС 22%)", "agent_osno", agent_fee_pct, fx_spread_pct),
        ("Контур Б · Агент РФ на УСН (0% НДС)", "agent_usn", round(agent_fee_pct + 0.3, 2), fx_spread_pct),
        ("Контур В · Цифровой ВЭД (ФЗ-282, ≠A7A5)", "crypto_v", 2.2, 0.8),
    ]
    out: list[tuple[str, QuoteResult]] = []
    for label, ch, fee, spr in configs:
        res = calculate_import_quote(
            QuoteInput(
                amount=amount,
                currency=currency,
                fx_rate=fx_rate,
                channel=ch,
                tax_mode=tax_mode,
                freight_rub=freight_rub,
                duty_pct=duty_pct,
                customs_fee_rub=customs_fee_rub,
                agent_fee_pct=fee,
                fx_spread_pct=spr,
            )
        )
        out.append((label, res))
    return out


@dataclass
class AgentMarginResult:
    """Внутренняя юнит-экономика платёжного агента по сделке."""
    goods_rub: float
    client_total_rub: float
    client_fee_net_rub: float
    client_agent_vat_rub: float
    client_fx_spread_rub: float
    subagent_cost_rub: float
    subagent_spread_rub: float
    bank_cost_rub: float
    gross_profit_rub: float
    gross_margin_pct: float        # % от инвойса


def calculate_agent_margin(
    amount: float,
    fx_rate: float,
    client_fee_pct: float,
    client_spread_pct: float,
    subagent_cost_pct: float,
    subagent_spread_pct: float,
    bank_cost_rub: float = 0.0,
    agent_on_osno: bool = True,
) -> AgentMarginResult:
    """Считает чистую маржу агента (выручка от клиента минус себестоимость субагента)."""
    goods = amount * fx_rate
    client_spread = goods * client_spread_pct / 100.0
    client_fee_net = (goods + client_spread) * client_fee_pct / 100.0
    client_vat = client_fee_net * 0.22 if agent_on_osno else 0.0
    client_total = goods + client_spread + client_fee_net + client_vat

    sub_spread = goods * subagent_spread_pct / 100.0
    sub_cost = (goods + sub_spread) * subagent_cost_pct / 100.0

    # Маржа до налога на прибыль (НДС уходит в бюджет)
    gross_profit = (client_spread - sub_spread) + (client_fee_net - sub_cost) - bank_cost_rub
    margin_pct = (gross_profit / goods * 100.0) if goods > 0 else 0.0

    return AgentMarginResult(
        goods_rub=goods,
        client_total_rub=client_total,
        client_fee_net_rub=client_fee_net,
        client_agent_vat_rub=client_vat,
        client_fx_spread_rub=client_spread,
        subagent_cost_rub=sub_cost,
        subagent_spread_rub=sub_spread,
        bank_cost_rub=bank_cost_rub,
        gross_profit_rub=gross_profit,
        gross_margin_pct=margin_pct,
    )


@dataclass
class BreakevenResult:
    sales_type: str                 # "b2b" | "b2c"
    usn_tax_object: str             # "dr15" | "d6"
    revenue_gross_rub: float        # Годовая/партийная выручка P (с НДС)
    vatable_costs_gross_rub: float  # Импорт + облагаемые закупки/логистика с НДС 22%
    cost_share_pct: float
    be_5_vs_22_pct: float
    be_7_vs_22_pct: float
    profit_on_5_rub: float
    profit_on_7_rub: float
    profit_on_22_rub: float
    recommended_rate: str           # "22%" | "5%" | "7%"
    rationale: str


def calculate_usn_breakeven(
    revenue_gross_rub: float,
    vatable_costs_gross_rub: float,
    sales_type: Literal["b2b", "b2c"] = "b2c",
    usn_tax_object: Literal["dr15", "d6"] = "dr15",
) -> BreakevenResult:
    """Точное сравнение УСН 5% / 7% (без вычета НДС) vs общая 22% (с вычетом)."""
    if revenue_gross_rub <= 0:
        raise ValueError("Выручка должна быть больше 0")

    p = revenue_gross_rub
    c_gross = max(0.0, vatable_costs_gross_rub)
    c_net = c_gross / 1.22
    share = c_gross / p * 100.0

    # Коэффициент (1 - налог УСН с выручки) для D6 vs единый множитель для DR15
    k = 0.94 if usn_tax_object == "d6" else 1.0
    be5 = (k * (1 / 1.05 - 1 / 1.22) / 0.22) * 1.22 * 100.0
    be7 = (k * (1 / 1.07 - 1 / 1.22) / 0.22) * 1.22 * 100.0

    if sales_type == "b2b":
        # B2B на ОСНО оплачивает цену без НДС R = P / 1.22 (вычитает любой предъявленный НДС)
        r_net = p / 1.22
        if usn_tax_object == "dr15":
            prof5 = (r_net - c_gross) * 0.85
            prof7 = (r_net - c_gross) * 0.85
            prof22 = (r_net - c_net) * 0.85
        else:
            prof5 = r_net * 0.94 - c_gross
            prof7 = r_net * 0.94 - c_gross
            prof22 = r_net * 0.94 - c_net
        rec = "22%"
        rat = (
            "Для B2B-клиентов на ОСНО общая ставка 22% ВСЕГДА выгоднее спецставок 5%/7%: "
            "клиент вычитает ваш НДС, а вы возвращаете весь ввозной НДС 22%!"
        )
    else:
        # B2C / маркетплейсы: фиксированная цена с НДС P
        if usn_tax_object == "dr15":
            prof5 = (p / 1.05 - c_gross) * 0.85
            prof7 = (p / 1.07 - c_gross) * 0.85
            prof22 = (p / 1.22 - c_net) * 0.85
        else:
            prof5 = (p / 1.05) * 0.94 - c_gross
            prof7 = (p / 1.07) * 0.94 - c_gross
            prof22 = (p / 1.22) * 0.94 - c_net

        # Выбор лучшей ставки с учётом лимита дохода (≤ 272.5 млн — доступна 5%; выше — 7%)
        if p <= 272_500_000:
            if prof22 > prof5:
                rec = "22%"
                rat = (
                    f"Доля облагаемых закупок ({fmt_pct(share, 1)}) выше точки безубыточности "
                    f"({fmt_pct(be5, 1)}) — выгоднее ОБЩАЯ ставка 22% с вычетом!"
                )
            else:
                rec = "5%"
                rat = (
                    f"Доля облагаемых закупок ({fmt_pct(share, 1)}) ниже точки безубыточности "
                    f"({fmt_pct(be5, 1)}) — при обороте до 272,5 млн ₽ выгоднее спецставка 5% "
                    f"(помните о фиксации на 12 кварталов!)."
                )
        else:
            if prof22 > prof7:
                rec = "22%"
                rat = (
                    f"При выручке > 272,5 млн ₽ (лимит 5% исчерпан) доля закупок "
                    f"({fmt_pct(share, 1)}) выше порога {fmt_pct(be7, 1)} — выгоднее 22%!"
                )
            else:
                rec = "7%"
                rat = (
                    f"Доля закупок ({fmt_pct(share, 1)}) ниже порога {fmt_pct(be7, 1)} — "
                    f"при обороте 272,5–490,5 млн ₽ выгоднее спецставка 7% (фиксация 12 кварталов)."
                )

    return BreakevenResult(
        sales_type=sales_type,
        usn_tax_object=usn_tax_object,
        revenue_gross_rub=p,
        vatable_costs_gross_rub=c_gross,
        cost_share_pct=share,
        be_5_vs_22_pct=be5,
        be_7_vs_22_pct=be7,
        profit_on_5_rub=prof5,
        profit_on_7_rub=prof7,
        profit_on_22_rub=prof22,
        recommended_rate=rec,
        rationale=rat,
    )


def calculate_foreign_agent_vat_risk(fee_rub: float) -> dict[str, float]:
    """Расчёт риска агентского НДС (22/122) по ст. 148/161 НК РФ и ст. 309/310 НК при договоре с нерезидентом."""
    vat_inside = fee_rub * (22.0 / 122.0)
    vat_top = fee_rub * 0.22
    penalty_20 = vat_inside * 0.20
    withholding_25 = fee_rub * 0.25
    return {
        "fee_rub": fee_rub,
        "vat_22_122_inside": vat_inside,
        "vat_22_on_top": vat_top,
        "penalty_st123_20pct": penalty_20,
        "withholding_25_worst": withholding_25,
    }
