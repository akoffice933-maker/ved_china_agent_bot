"""Автотесты детерминированного ядра, советника, хранилища, LLM tool-calling и генерации .docx."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.advisor import match_faq_offline, recommend_payment_contour, try_quick_calc_offline
from core.calculator import (
    QuoteInput,
    calculate_agent_margin,
    calculate_foreign_agent_vat_risk,
    calculate_import_quote,
    calculate_usn_breakeven,
    compare_channels_for_client,
)
from core.cbr_rates import RatesSnapshot
from core.documents import build_agent_report_docx, build_quote_docx
from core.llm_agent import execute_tool
from core.storage import Storage

BASE_RATES = RatesSnapshot(date="23.12.2026", cny=12.3063, usd=82.7624, eur=88.6137, key_rate=14.0, source="fallback")


def _base_input(channel: str, tax_mode: str, fee: float, spr: float) -> QuoteInput:
    return QuoteInput(
        amount=500_000,
        currency="CNY",
        fx_rate=12.3063,
        channel=channel,
        tax_mode=tax_mode,
        freight_rub=400_000,
        duty_pct=10.0,
        customs_fee_rub=21_000.0,
        agent_fee_pct=fee,
        fx_spread_pct=spr,
    )


def test_500k_cny_matches_2026_pdf_memo() -> None:
    # S1: ОСНО · VTB/CIPS (прямой банк: 1.0% + 0.5%)
    s1 = calculate_import_quote(_base_input("bank_a", "osno22", 1.0, 0.5))
    assert round(s1.goods_rub) == 6_153_150
    assert round(s1.import_vat_rub) == 1_585_862
    assert round(s1.cash_out_rub) == 8_907_932
    assert round(s1.net_cost_rub) == 7_322_070
    assert round(s1.pay_infra_pct, 2) == 1.51
    assert s1.need_unk is True

    # S2: ОСНО · Агент РФ на ОСНО (2.5% + 1.0%, НДС 22%)
    s2 = calculate_import_quote(_base_input("agent_osno", "osno22", 2.5, 1.0))
    assert round(s2.agent_vat_rub) == 34_181
    assert round(s2.cash_out_rub) == 9_066_407
    assert round(s2.net_cost_rub) == 7_446_364
    assert round(s2.pay_infra_pct, 2) == 3.53
    assert round(s2.st40_delta_duty_rub) == 15_537
    assert round(s2.st40_delta_vat_rub) == 37_599

    # S3: УСН ≤20 млн · Агент ОСНО (НДС 22% на комиссию уходит в себестоимость)
    s3 = calculate_import_quote(_base_input("agent_osno", "usn_exempt", 2.5, 1.0))
    assert round(s3.net_cost_rub) == 9_066_407
    assert round(s3.pay_infra_pct, 2) == 4.08
    assert s3.deductible is False

    # S4: УСН ≤20 млн · Агент УСН (2.8% + 1.0%, экономия 15 537 ₽ vs S3)
    s4 = calculate_import_quote(_base_input("agent_usn", "usn_exempt", 2.8, 1.0))
    assert round(s4.net_cost_rub) == 9_050_870
    assert round(s3.net_cost_rub - s4.net_cost_rub) == 15_537

    # S6: ОСНО · ФЗ № 282-ФЗ (2.2% + 0.8%, через 3-ю страну)
    s6 = calculate_import_quote(_base_input("crypto_v", "osno22", 2.2, 0.8))
    assert round(s6.cash_out_rub) == 9_001_005
    assert round(s6.net_cost_rub) == 7_415_142
    assert round(s6.pay_infra_pct, 2) == 3.02

    # S150: ОСНО · ст. 150 НК РФ (0% ввозного НДС)
    s150 = calculate_import_quote(_base_input("agent_osno", "art150", 2.5, 1.0))
    assert round(s150.import_vat_rub) == 0
    assert round(s150.cash_out_rub) == 7_480_544
    assert round(s150.net_cost_rub) == 7_446_364


def test_usn_breakeven_matches_memo() -> None:
    be_dr = calculate_usn_breakeven(50_000_000, 20_000_000, sales_type="b2c", usn_tax_object="dr15")
    assert round(be_dr.be_5_vs_22_pct, 2) == 73.59
    assert round(be_dr.be_7_vs_22_pct, 2) == 63.72
    assert be_dr.recommended_rate == "5%"

    be_d6 = calculate_usn_breakeven(50_000_000, 20_000_000, sales_type="b2c", usn_tax_object="d6")
    assert round(be_d6.be_5_vs_22_pct, 2) == 69.18
    assert round(be_d6.be_7_vs_22_pct, 2) == 59.90

    be_b2b = calculate_usn_breakeven(50_000_000, 10_000_000, sales_type="b2b", usn_tax_object="dr15")
    assert be_b2b.recommended_rate == "22%"

    be_high = calculate_usn_breakeven(80_000_000, 64_000_000, sales_type="b2c", usn_tax_object="dr15")
    assert be_high.recommended_rate == "22%"


def test_foreign_agent_risk_and_margin() -> None:
    risk = calculate_foreign_agent_vat_risk(155_367)
    assert round(risk["vat_22_122_inside"]) == 28_017
    assert round(risk["penalty_st123_20pct"]) == 5_603
    assert round(risk["withholding_25_worst"]) == 38_842

    m_osno = calculate_agent_margin(500_000, 12.3063, 2.5, 1.0, 1.4, 0.3, agent_on_osno=True)
    m_usn = calculate_agent_margin(500_000, 12.3063, 2.5, 1.0, 1.4, 0.3, agent_on_osno=False)
    assert round(m_osno.client_agent_vat_rub) == 34_181
    assert m_usn.client_agent_vat_rub == 0.0
    assert m_osno.gross_profit_rub > 0


def test_advisor_contours_and_offline_nlp() -> None:
    assert recommend_payment_contour("sanct", "big4", "osno22").contour_code == "manual"
    assert recommend_payment_contour("clean", "vtb", "osno22").contour_code == "bank_a"
    assert recommend_payment_contour("clean", "big4", "usn5").contour_code == "agent_usn"
    assert recommend_payment_contour("dual", "regional", "osno22").contour_code == "agent_osno"
    assert recommend_payment_contour("clean", "big4", "osno22", amount_rub=25_000_000, need_speed=True).contour_code == "agent_osno"

    assert match_faq_offline("можно ли платить через A7A5?") is not None
    assert "20 млн" in (match_faq_offline("какой лимит УСН в 2026?") or "")
    assert "Trading Co." in (match_faq_offline("если в Китае продавец просит перевести на физ лицо") or "")
    assert "дунка" in (match_faq_offline("оплата на Alipay или личную карту директора в КНР") or "")
    assert "НБК" in (match_faq_offline("можно ли оплатить в USDT китайскому заводу?") or "")
    q = try_quick_calc_offline("500000 юаней осн", BASE_RATES)
    assert q is not None and "6\u00a0153\u00a0150" in q


def test_docx_generation_and_storage(tmp_path: Path) -> None:
    inp = _base_input("agent_osno", "osno22", 2.5, 1.0)
    res = calculate_import_quote(inp)
    comp = compare_channels_for_client(
        amount=500_000, currency="CNY", fx_rate=12.3063, tax_mode="osno22", freight_rub=400_000, duty_pct=10.0
    )
    kp_bytes = build_quote_docx(res, comparison=comp, client_name="ООО Тест", recommendation_title="Контур Б (Агент ОСНО)")
    rep_bytes = build_agent_report_docx(res, principal_name="ООО Тест")
    assert kp_bytes[:2] == b"PK" and len(kp_bytes) > 10_000
    assert rep_bytes[:2] == b"PK" and len(rep_bytes) > 10_000

    st = Storage(str(tmp_path / "test.db"))
    lid = st.add_lead(1, "user", "+79990001122", "ООО Тест", 500_000, "CNY", "osno22", "agent_osno", "Тест")
    st.log_calc(1, "quote", {"amount": 500_000, "net_cost_rub": res.net_cost_rub})
    assert lid == 1
    assert st.stats() == {"leads": 1, "calcs": 1, "unique_users": 1}
    csv_data = st.export_leads_csv()
    assert csv_data.startswith(b"\xef\xbb\xbf") and "ООО Тест".encode("utf-8") in csv_data


def test_llm_tool_dispatcher() -> None:
    raw = asyncio.run(execute_tool(
        "calculate_import_quote",
        {"amount": 500000, "currency": "CNY", "tax_mode": "osno22", "freight_rub": 400000, "customs_fee_rub": 21000, "agent_fee_pct": 2.5, "fx_spread_pct": 1.0},
        BASE_RATES,
    ))
    parsed = json.loads(raw)
    assert parsed["need_unk"] is True
    assert parsed["deductible"] is True
    assert "7\u00a0446\u00a0364" in parsed["net_cost_rub"]
