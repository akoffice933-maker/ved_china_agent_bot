"""Wave 4 tests: RF Marketplace Price Comparator (WB/Ozon/YM) & 1688 Factory Price Finder."""

from __future__ import annotations

import asyncio
import json

import pytest

from core.price_compare_rf import (
    RfOffer,
    _find_ozon_products,
    build_rf_search_links,
    merge_and_analyze_rf_offers,
)
from core.sourcing_1688_compare import (
    Supplier1688Candidate,
    build_negotiation_script_cn,
    compare_1688_sourcing,
    extract_1688_offer_id,
    normalize_and_rank_1688_candidates,
    search_1688_via_dataxapi,
)
from api.web import _handle_rf_price_compare, _handle_sourcing_1688_compare
from handlers import price_compare_flow


def test_rf_merge_outlier_filtering_and_stats():
    offers = [
        RfOffer(marketplace="wb", sku_id="1", title="Вешалки 10 шт", price_rub=590),
        RfOffer(marketplace="wb", sku_id="1", title="Вешалки 10 шт (дубль)", price_rub=590),
        RfOffer(marketplace="ozon", sku_id="2", title="Вешалки набор 10", price_rub=560),
        RfOffer(marketplace="ym", sku_id="3", title="Плечики пластиковые 10 шт", price_rub=640),
        RfOffer(marketplace="wb", sku_id="4", title="Вешалки 10 шт усиленные", price_rub=610),
        # Suspicious accessory outlier (<35% of median)
        RfOffer(marketplace="ozon", sku_id="99", title="Крючок для вешалки 1 шт", price_rub=85),
    ]
    report = merge_and_analyze_rf_offers(offers, "вешалки 10 шт")

    assert report["total_offers"] == 5  # duplicate wb:1 removed
    assert report["clean_offers"] == 4  # 85 ₽ flagged as outlier
    assert report["best_deal"]["price_rub"] == 560
    assert report["best_deal"]["marketplace"] == "ozon"
    assert report["stats"]["min"] == 560
    assert report["stats"]["median"] == 600.0
    assert report["stats"]["max"] == 640
    assert "wb" in report["by_marketplace"]
    assert "ozon" in report["by_marketplace"]
    assert "ym" in report["by_marketplace"]
    outliers = [o for o in report["offers"] if o["is_outlier"]]
    assert len(outliers) == 1
    assert outliers[0]["price_rub"] == 85

    links = build_rf_search_links("вешалки 10 шт")
    assert "wildberries.ru" in links["wb"]
    assert "ozon.ru" in links["ozon"]
    assert "market.yandex.ru" in links["ym"]


def test_ozon_widget_states_recursive_parser():
    fake_payload = {
        "widgetStates": {
            "searchResultsV2-12345": json.dumps(
                {
                    "items": [
                        {
                            "action": {"link": "/product/veshalki-plastikovye-987654/"},
                            "mainState": [
                                {"id": "name", "atom": {"textAtom": {"text": "Вешалки пластиковые 10 шт"}}},
                                {"id": "price", "atom": {"priceV2": {"price": [{"text": "549 ₽"}]}}},
                            ],
                        }
                    ]
                }
            )
        }
    }
    found: list[RfOffer] = []
    _find_ozon_products(fake_payload, found, limit=5)
    assert len(found) == 1
    assert found[0].marketplace == "ozon"
    assert found[0].price_rub == 549.0
    assert "ozon.ru/product/veshalki-plastikovye-987654/" in found[0].url


def test_1688_candidate_ranking_verified_quote_and_moq_tiers():
    assert extract_1688_offer_id("https://detail.1688.com/offer/639356439463.html?spm=1") == "639356439463"

    cands = [
        Supplier1688Candidate(
            offer_id="ref-1",
            title="PP Hangers 10pcs (Перекуп)",
            supplier_name="Reseller Shop",
            list_price_cny=0.35,
            moq=100,
            match_tier="exact",
            is_reference_offer=True,
        ),
        Supplier1688Candidate(
            offer_id="fac-1",
            title="PP Hangers Factory Direct",
            supplier_name="Yiwu Direct Factory",
            list_price_cny=0.33,
            tier_prices=[{"min_qty": 100, "price_cny": 0.33}, {"min_qty": 1000, "price_cny": 0.28}, {"min_qty": 5000, "price_cny": 0.25}],
            verified_quote_cny=0.24,  # Verified quote must take precedence over tier list price
            moq=1000,
            has_fapiao_invoice=True,
            match_tier="exact",
        ),
        Supplier1688Candidate(
            offer_id="eq-1",
            title="Thin Hangers 10pcs (Equivalent)",
            supplier_name="Budget Factory",
            list_price_cny=0.19,
            moq=500,
            match_tier="equivalent",
        ),
        Supplier1688Candidate(
            offer_id="ex-1",
            title="Metal hook only",
            supplier_name="Wrong SKU",
            list_price_cny=0.05,
            moq=10,
            match_tier="excluded",
        ),
    ]
    ranked = normalize_and_rank_1688_candidates(
        cands,
        base_qty=5000,
        cny_rate=12.24,
        reference_price_cny=0.35,
    )
    assert ranked["exact_count"] == 2
    assert ranked["equivalent_count"] == 1
    assert ranked["excluded_count"] == 1
    # Must pick exact verified factory (0.24 CNY), NOT equivalent (0.19) or excluded (0.05)
    assert ranked["best_factory"]["offer_id"] == "fac-1"
    assert ranked["best_factory"]["normalized_price_cny"] == 0.24
    assert ranked["best_factory"]["price_source"] == "verified_quote"
    assert ranked["savings_per_unit_cny"] == pytest.approx(0.11, abs=0.001)
    assert ranked["savings_batch_rub"] > 6000


def test_1688_negotiation_script_and_dataxapi_skip():
    script = build_negotiation_script_cn(title="Вешалки PP", base_qty=2000, target_price_cny=0.25)
    assert "2000" in script["zh"]
    assert "13%增值税专用发票" in script["zh"]
    assert "0.25" in script["ru"]

    cands, diag = asyncio.run(search_1688_via_dataxapi(keyword="衣架", api_key=""))
    assert cands == []
    assert diag["status"] == "no_key"


def test_1688_compare_end_to_end_and_fingerprint_cache():
    extra = [
        {
            "offer_id": "a1",
            "supplier_name": "Factory A",
            "list_price_cny": 0.30,
            "verified_quote_cny": 0.27,
            "moq": 500,
            "match_tier": "exact",
        },
        {
            "offer_id": "a2",
            "supplier_name": "Shop B",
            "list_price_cny": 0.38,
            "moq": 100,
            "match_tier": "exact",
        },
    ]
    rep1 = asyncio.run(
        compare_1688_sourcing(
            keyword="вешалки пластиковые cache test",
            base_qty=1000,
            cny_rate=12.24,
            extra_candidates=extra,
        )
    )
    assert rep1["best_factory"]["offer_id"] == "a1"
    assert rep1["fingerprint"]
    assert rep1["fingerprint_cached"] is False

    # Repeat call hits fingerprint cache
    rep2 = asyncio.run(
        compare_1688_sourcing(
            keyword="вешалки пластиковые cache test",
            base_qty=1000,
            cny_rate=12.24,
            extra_candidates=extra,
        )
    )
    assert rep2["fingerprint_cached"] is True


def test_web_api_handlers_and_telegram_router_wave4():
    assert price_compare_flow.router is not None

    rf_res = _handle_rf_price_compare(
        {
            "query": "вешалки 10 шт api test",
            "client_offers": [
                {"marketplace": "wb", "sku_id": "123456", "title": "Вешалки WB Client", "price_rub": 520},
            ],
            "manual_offers": [
                {"marketplace": "wb", "title": "Вешалки WB", "price_rub": 590},
                {"marketplace": "ozon", "title": "Вешалки Ozon", "price_rub": 540},
                {"marketplace": "ym", "title": "Вешалки YM", "price_rub": 620},
            ],
        }
    )
    assert rf_res["ok"] is True
    assert rf_res["report"]["total_offers"] >= 4
    assert rf_res["report"]["best_deal"]["price_rub"] > 0
    assert rf_res["report"]["stats"]["median"] > 0
    assert rf_res["report"]["diagnostics"]["wb"]["status"] == "live_client_browser"

    s_res = _handle_sourcing_1688_compare(
        {
            "keyword": "PP hangers api test",
            "base_qty": 2000,
            "extra_candidates": [
                {"supplier_name": "F1", "list_price_cny": 0.32, "verified_quote_cny": 0.26, "moq": 500},
                {"supplier_name": "F2", "list_price_cny": 0.40, "moq": 50},
            ],
        }
    )
    assert s_res["ok"] is True
    assert s_res["report"]["best_factory"]["normalized_price_cny"] == 0.26
    assert "zh" in s_res["report"]["negotiation_script"]
