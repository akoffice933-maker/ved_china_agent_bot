"""Тесты модуля шорт-листа 5 экспорт-партнёров КНР + интеграции в бот и /api/web."""
from __future__ import annotations

from types import SimpleNamespace

from api.web import _build_bootstrap, _handle_partners_quote
from core.partners import (
    EXPORT_PARTNERS,
    PARTNERS_BY_ID,
    calculate_partner_quotes,
    format_partner_card_html,
    format_partners_comparison_html,
)
from handlers.partners_flow import _extract_shipment_context
from keyboards.menus import (
    BTN_PARTNERS,
    MAIN_MENU_BUTTONS,
    link_result_kb,
    logistics_custom_result_kb,
    logistics_profiles_kb,
    main_menu_kb,
    quote_actions_kb,
)


def test_shortlist_has_five_verified_partners():
    assert len(EXPORT_PARTNERS) == 5
    expected_ids = {"whiteroute", "logs", "rupoint", "dtod", "selby_impos"}
    assert set(PARTNERS_BY_ID.keys()) == expected_ids
    assert PARTNERS_BY_ID["whiteroute"]["inn"] == "9718294459"
    assert "1168" in PARTNERS_BY_ID["logs"]["fts_license"]
    assert "1676" in PARTNERS_BY_ID["rupoint"]["fts_license"]


def test_calculate_partner_quotes_osno_vs_usn():
    quotes_osno = calculate_partner_quotes(
        amount_cny=100_000.0,
        cny_rate=12.2364,
        usd_rate=81.9040,
        weight_kg=2000.0,
        volume_m3=20.16,
        units=40_000,
        duty_pct=6.5,
        tax_mode="osno22",
        route="direct_rail",
    )
    assert len(quotes_osno) == 5
    best_flags = [q for q in quotes_osno if q["is_best_net"]]
    assert len(best_flags) == 1
    assert quotes_osno[0]["is_best_net"] is True
    # На ОСНО чистая себестоимость ниже Cash Out за счёт вычета ввозного НДС 22%
    for q in quotes_osno:
        assert q["net_landed_cost_rub"] < q["cash_out_rub"]
        assert q["buyout_fee_rub"] > 0
        assert q["vedboten_revshare_rub"] > 0
        assert q["cost_per_unit_rub"] > 0

    quotes_usn = calculate_partner_quotes(
        amount_cny=100_000.0,
        cny_rate=12.2364,
        usd_rate=81.9040,
        weight_kg=2000.0,
        volume_m3=20.16,
        units=40_000,
        duty_pct=6.5,
        tax_mode="usn_exempt",
        route="direct_rail",
    )
    for q in quotes_usn:
        assert abs(q["net_landed_cost_rub"] - q["cash_out_rub"]) < 1.0


def test_small_order_flags_min_order_and_html_formatting():
    quotes = calculate_partner_quotes(
        amount_cny=5_000.0,
        cny_rate=12.2364,
        usd_rate=81.9040,
        weight_kg=200.0,
        volume_m3=1.0,
        units=1000,
        duty_pct=6.5,
        tax_mode="osno22",
    )
    # 5 000 CNY (~$747) ниже минималок всех 5 операторов
    assert all(q["below_min_order"] for q in quotes)

    comp_html = format_partners_comparison_html(
        quotes,
        title="Плечики PP 1688",
        amount_cny=5_000.0,
        weight_kg=200.0,
        volume_m3=1.0,
        units=1000,
        tax_mode="osno22",
        rates_date="26.12.2026",
    )
    assert "WhiteRoute" in comp_html
    assert "Log-S" in comp_html
    assert "Ру-Поинт" in comp_html

    card_html = format_partner_card_html(quotes[0], units=1000, tax_mode="osno22")
    assert quotes[0]["name"] in card_html
    assert "RevShare" in card_html or "Cash Out" in card_html


def test_extract_shipment_context_from_all_bot_flows():
    fake_rates = SimpleNamespace(
        cny=12.2364,
        usd=81.9040,
        eur=89.0,
        rate_for=lambda cur: {"CNY": 12.2364, "USD": 81.9040, "EUR": 89.0, "RUB": 1.0}[cur],
    )

    # 1. link_flow
    ctx_link = _extract_shipment_context(
        {
            "last_link_product": {"title": "Вешалки пластиковые PP"},
            "last_link_overrides": {
                "currency": "USD",
                "unit_price": 0.04,
                "qty": 40_000,
                "unit_weight_kg": 0.05,
                "duty_pct": 6.5,
                "tax_mode": "osno22",
            },
        },
        fake_rates,
    )
    assert "Вешалки" in ctx_link["title"]
    assert ctx_link["units"] == 40_000
    assert abs(ctx_link["amount_cny"] - (1600.0 * 81.9040 / 12.2364)) < 1.0

    # 2. logistics_flow
    ctx_log = _extract_shipment_context(
        {
            "last_custom_logistics": {
                "amount": 250_000,
                "currency": "CNY",
                "weight_kg": 1800,
                "volume_m3": 8.5,
                "units": 5000,
                "duty_pct": 8.0,
                "tax_mode": "usn_exempt",
            }
        },
        fake_rates,
    )
    assert ctx_log["amount_cny"] == 250_000.0
    assert ctx_log["tax_mode"] == "usn_exempt"

    # 3. calc_flow
    ctx_q = _extract_shipment_context(
        {"last_quote_input": {"amount": 500_000, "currency": "CNY", "tax_mode": "osno22", "duty_pct": 10.0}},
        fake_rates,
    )
    assert ctx_q["amount_cny"] == 500_000.0


def test_keyboards_and_web_api_expose_partners():
    assert BTN_PARTNERS in MAIN_MENU_BUTTONS
    menu_texts = [btn.text for row in main_menu_kb().keyboard for btn in row]
    assert BTN_PARTNERS in menu_texts

    for kb in (link_result_kb(), logistics_profiles_kb(), logistics_custom_result_kb(), quote_actions_kb()):
        cbs = [b.callback_data for row in kb.inline_keyboard for b in row if b.callback_data]
        assert "ptr:open" in cbs

    boot = _build_bootstrap()
    assert "export_partners" in boot
    assert len(boot["export_partners"]) == 5

    resp = _handle_partners_quote(
        {
            "amount": 200_000,
            "currency": "CNY",
            "weight_kg": 1500,
            "volume_m3": 6.0,
            "units": 1000,
            "duty_pct": 10.0,
            "tax_mode": "osno22",
        }
    )
    assert resp["ok"] is True
    assert len(resp["quotes"]) == 5
