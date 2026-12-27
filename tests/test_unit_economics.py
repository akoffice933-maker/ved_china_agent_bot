"""Тесты юнит-экономики WB / Ozon 2026 поверх белого импорта из КНР."""
from __future__ import annotations

from api.web import _build_bootstrap, _handle_unit_economics
from core.unit_economics import (
    UnitEconInput,
    calculate_unit_economics,
    compare_marketplaces,
    format_unit_econ_html,
)
from handlers.partners_flow import _partner_card_kb
from handlers.unit_econ_flow import _parse_unit_overrides
from keyboards.menus import link_result_kb, logistics_custom_result_kb, post_calc_cta_kb


def test_buyout_rate_increases_effective_logistics():
    r85 = calculate_unit_economics(
        UnitEconInput(
            retail_price_rub=1500,
            net_landed_cost_per_unit_rub=400,
            cash_out_per_unit_rub=470,
            preset="wb_fbo",
            buyout_pct=85.0,
        )
    )
    r50 = calculate_unit_economics(
        UnitEconInput(
            retail_price_rub=1500,
            net_landed_cost_per_unit_rub=400,
            cash_out_per_unit_rub=470,
            preset="wb_fbo",
            buyout_pct=50.0,
        )
    )
    assert r50.effective_logistics_rub > r85.effective_logistics_rub
    assert r50.net_profit_per_unit_rub < r85.net_profit_per_unit_rub


def test_breakeven_and_target_margin_prices_are_accurate():
    base = calculate_unit_economics(
        UnitEconInput(
            retail_price_rub=1490,
            net_landed_cost_per_unit_rub=420,
            cash_out_per_unit_rub=490,
            preset="ozon_fbo",
            tax_mode="osno22",
        )
    )
    at_be = calculate_unit_economics(
        UnitEconInput(
            retail_price_rub=base.breakeven_price_rub,
            net_landed_cost_per_unit_rub=420,
            cash_out_per_unit_rub=490,
            preset="ozon_fbo",
            tax_mode="osno22",
        )
    )
    assert abs(at_be.net_profit_per_unit_rub) < 2.0

    at_25 = calculate_unit_economics(
        UnitEconInput(
            retail_price_rub=base.target_price_25pct_rub,
            net_landed_cost_per_unit_rub=420,
            cash_out_per_unit_rub=490,
            preset="ozon_fbo",
            tax_mode="osno22",
        )
    )
    assert abs(at_25.margin_pct - 25.0) < 0.3


def test_all_2026_rf_tax_modes_and_marketplace_comparison():
    for mode in ("osno22", "usn5", "usn7", "usn_exempt"):
        res = compare_marketplaces(
            retail_price_rub=1690,
            net_landed_cost_per_unit_rub=380,
            cash_out_per_unit_rub=450,
            units=1000,
            tax_mode=mode,
        )
        assert len(res) == 4
        # Отсортировано по убыванию чистой прибыли
        profits = [r.net_profit_per_unit_rub for r in res]
        assert profits == sorted(profits, reverse=True)
        if mode == "osno22":
            assert res[0].mp_services_vat_credit_rub > 0
        elif mode == "usn_exempt":
            assert res[0].output_vat_rub == 0.0
        else:
            assert res[0].output_vat_rub > 0 and res[0].mp_services_vat_credit_rub == 0.0


def test_bot_parser_keyboards_and_web_api():
    ov = _parse_unit_overrides("цена 1890, выкуп 75%, комиссия 21.5%, дрр 10%")
    assert ov["retail_price_rub"] == 1890.0
    assert ov["buyout_pct"] == 75.0
    assert ov["commission_override_pct"] == 21.5
    assert ov["drr_pct"] == 10.0

    simple = _parse_unit_overrides("1250")
    assert simple["retail_price_rub"] == 1250.0

    # Проверка CTA кнопок во всех ключевых экранах бота
    for kb in (link_result_kb(), logistics_custom_result_kb(), post_calc_cta_kb()):
        cbs = [b.callback_data for row in kb.inline_keyboard for b in row if b.callback_data]
        assert "ue:open" in cbs

    card_cbs = [b.callback_data for row in _partner_card_kb("whiteroute", 100_000).inline_keyboard for b in row if b.callback_data]
    assert "ue:partner:whiteroute" in card_cbs

    # HTML карточка для Telegram
    res = compare_marketplaces(
        retail_price_rub=1490,
        net_landed_cost_per_unit_rub=350,
        cash_out_per_unit_rub=420,
        units=500,
    )
    msg = format_unit_econ_html(res, title="Плечики PP (набор 10 шт.)", partner_name="WhiteRoute")
    assert "WB FBO" in msg and "Ozon FBO" in msg and "WhiteRoute" in msg

    # /api/web
    boot = _build_bootstrap()
    assert "mp_presets" in boot and len(boot["mp_presets"]) == 4

    api_res = _handle_unit_economics(
        {
            "retail_price_rub": 1490,
            "net_landed_cost_per_unit_rub": 350,
            "cash_out_per_unit_rub": 420,
            "units": 500,
            "tax_mode": "osno22",
        }
    )
    assert api_res["ok"] is True
    assert len(api_res["results"]) == 4
