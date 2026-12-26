"""Автотесты модуля доставки, таможенных сборов ПП РФ № 1638, «Честного ЗНАКа» и СПОТ ЕАЭС."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.logistics import (
    calculate_chestny_znak_rub,
    calculate_customs_fee_2026,
    compare_all_routes_for_profile,
)


def test_customs_fee_pp1638_tiers() -> None:
    assert calculate_customs_fee_2026(150_000) == 1_231.0
    assert calculate_customs_fee_2026(450_000) == 2_462.0
    assert calculate_customs_fee_2026(1_200_000) == 4_924.0
    assert calculate_customs_fee_2026(2_500_000) == 13_541.0
    assert calculate_customs_fee_2026(4_000_000) == 18_465.0
    assert calculate_customs_fee_2026(5_000_000) == 21_344.0
    assert calculate_customs_fee_2026(6_246_062) == 49_240.0
    assert calculate_customs_fee_2026(25_000_000) == 73_860.0
    # Радиоэлектроника: фикс. 73 860 ₽ независимо от стоимости!
    assert calculate_customs_fee_2026(100_000, is_radioelectronics=True) == 73_860.0


def test_chestny_znak_2026_vat22() -> None:
    codes, label, total = calculate_chestny_znak_rub(2_000, 2.0)
    assert round(codes, 2) == 1_220.00  # 2000 * 0.61 ₽
    assert round(label, 2) == 4_000.00
    assert round(total, 2) == 5_220.00


def test_all_profiles_and_routes_consistency() -> None:
    small = {r.route: r for r in compare_all_routes_for_profile("small_500kg", "osno22")}
    assert len(small) == 5
    assert small["sea_rail"].customs_fee_rub == 73_860.0
    assert small["auto_eaeu"].net_landed_cost_rub > small["auto_rf"].net_landed_cost_rub
    assert small["auto_eaeu"].spot_security_deposit_rub == small["auto_eaeu"].import_vat_rub

    lcl = {r.route: r for r in compare_all_routes_for_profile("lcl_500k", "osno22")}
    assert lcl["direct_rail"].customs_fee_rub == 49_240.0
    assert round(lcl["direct_rail"].net_landed_cost_rub) == 7_290_456

    fcl = {r.route: r for r in compare_all_routes_for_profile("fcl_40hq", "osno22")}
    assert fcl["sea_rail"].customs_fee_rub == 73_860.0
    assert round(fcl["sea_rail"].net_landed_cost_rub) == 28_816_172
    assert round(fcl["direct_rail"].net_landed_cost_rub) == 28_902_284
    # Арбитраж капитала 13 дн. при 14% > разницы тарифа (+86 112 ₽)
    cap_saved = fcl["sea_rail"].net_landed_cost_rub * 0.14 * (13 / 365)
    assert cap_saved > (fcl["direct_rail"].net_landed_cost_rub - fcl["sea_rail"].net_landed_cost_rub)
