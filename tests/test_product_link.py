"""Автотесты парсера ссылок на товары (SSRF, JSON-LD, антибот 1688, классификация ВЭД, схема, DOCX)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.documents import generate_product_scheme_docx
from core.link_scheme import build_product_scheme, format_link_scheme_html
from core.product_parser import (
    UnsafeURLError,
    extract_1688_offer_id,
    extract_first_url,
    parse_1688_apify_item,
    parse_manual_overrides,
    parse_product_html,
    validate_public_url_sync,
)
from core.tnved_lookup import lookup_tnved


def test_ssrf_protection_blocks_internal_targets() -> None:
    for bad in (
        "file:///etc/passwd",
        "ftp://example.com/item",
        "http://127.0.0.1:8080/admin",
        "http://localhost/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://192.168.1.1/",
        "http://metadata.internal/",
    ):
        try:
            validate_public_url_sync(bad)
            raise AssertionError(f"SSRF check failed to block {bad}")
        except UnsafeURLError:
            pass

    assert extract_first_url("Посчитай https://www.alibaba.com/product-detail/tws_123.html 500 шт") == (
        "https://www.alibaba.com/product-detail/tws_123.html"
    )


def test_alibaba_jsonld_electronics_with_battery_warning() -> None:
    html = """
    <html><head>
      <title>TWS Wireless Earbuds Bluetooth 5.4 - Alibaba.com</title>
      <script type="application/ld+json">
      {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "TWS Wireless Earbuds Bluetooth 5.4 with Lithium Battery",
        "description": "Gross weight 0.25 kg per box, carton 10x8x5 cm, MOQ 500 pcs",
        "offers": {
          "@type": "AggregateOffer",
          "lowPrice": "4.20",
          "highPrice": "5.80",
          "priceCurrency": "USD",
          "eligibleQuantity": {"minValue": 500}
        }
      }
      </script>
    </head><body></body></html>
    """
    prod = parse_product_html("https://www.alibaba.com/product-detail/tws-earbuds_12345.html", html)
    assert prod.fetch_status == "ok"
    assert prod.marketplace == "alibaba"
    assert prod.unit_price == 4.20
    assert prod.currency == "USD"
    assert prod.moq == 500
    assert prod.unit_weight_kg == 0.25
    assert prod.dimensions_cm == "10×8×5 см"
    assert prod.category_code == "electronics"
    assert prod.is_radioelectronics is True
    assert prod.requires_cz is True
    assert prod.has_dg_risk is True  # Lithium Battery!

    scheme = build_product_scheme(prod, tax_mode="osno22")
    assert len(scheme.routes) == 5
    # Радиоэлектроника -> фикс. сбор 73 860 ₽
    assert scheme.routes[0].customs_fee_rub == 73_860.0
    # DG (lithium battery) -> не должен рекомендовать Авиа!
    assert scheme.recommended_route != "air_svo"
    assert any("Опасный груз" in w for w in scheme.warnings)
    assert any("73 860" in w for w in scheme.warnings)
    assert len(scheme.action_steps) == 7

    # Проверка генерации DOCX (валидный ZIP / PK)
    doc_bytes = generate_product_scheme_docx(scheme, client_name="ООО Тест")
    assert doc_bytes[:2] == b"PK" and len(doc_bytes) > 20_000

    # Проверка HTML для Telegram
    tg_html = format_link_scheme_html(scheme)
    assert len(tg_html) <= 4000
    assert "73 860" in tg_html


def test_1688_antibot_captcha_and_manual_override() -> None:
    captcha_html = "<html><head><title>验证码</title></head><body><div class='baxia-dialog'>请拖动滑块 x5sec</div></body></html>"
    prod = parse_product_html("https://detail.1688.com/offer/78901234.html", captcha_html)
    assert prod.fetch_status == "blocked"
    assert prod.marketplace == "1688"

    ov = parse_manual_overrides("цена 42 cny, 1000 шт, вес 0.35 кг, пошлина 12%, усн, куртки")
    assert ov["unit_price"] == 42.0
    assert ov["currency"] == "CNY"
    assert ov["qty"] == 1000
    assert ov["unit_weight_kg"] == 0.35
    assert ov["duty_pct"] == 12.0
    assert ov["tax_mode"] == "usn_exempt"

    scheme = build_product_scheme(
        prod,
        qty=ov["qty"],
        unit_price=ov["unit_price"],
        currency=ov["currency"],
        unit_weight_kg=ov["unit_weight_kg"],
        duty_pct=ov["duty_pct"],
        tax_mode=ov["tax_mode"],
        title_hint=ov.get("title_hint"),
    )
    assert scheme.product.category_code == "apparel"
    assert scheme.requires_cz is True
    assert scheme.tax_mode == "usn_exempt"
    assert scheme.need_unk is False  # 42 000 CNY ~ 517k ₽ < 3M ₽
    assert "EXW" in scheme.incoterms_pick  # 1688 внутренняя площадка!
    assert "tui shui" in scheme.action_steps[0]


def test_sanction_drone_warning_and_scale_effect() -> None:
    html = """
    <html><head>
      <meta property="og:title" content="Industrial Quadcopter Drone UAV Frame">
      <meta property="product:price:amount" content="120">
      <meta property="product:price:currency" content="USD">
      <meta name="description" content="Weight: 1.5 kg, MOQ: 20 pcs">
    </head><body></body></html>
    """
    prod = parse_product_html("https://www.made-in-china.com/product/uav-frame.html", html)
    assert prod.has_sanction_risk is True
    assert prod.currency == "USD"
    s_small = build_product_scheme(prod, qty=20, tax_mode="osno22")
    s_big = build_product_scheme(prod, qty=500, tax_mode="osno22")
    assert any("САНКЦИОННЫЙ" in w for w in s_small.warnings)
    # Эффект масштаба: цена 1 шт. при 500 шт. строго ниже, чем при 20 шт.!
    small_best = {r.route: r for r in s_small.routes}[s_small.recommended_route]
    big_best = {r.route: r for r in s_big.routes}[s_big.recommended_route]
    assert big_best.cost_per_unit_rub < small_best.cost_per_unit_rub
    assert s_big.need_unk is True  # 500 × $120 = $60k ≈ 4.96M ₽ >= 3M ₽!


def test_github_1688_apify_adapter_and_price_tiers() -> None:
    url = "https://detail.1688.com/offer/997267311734.html"
    assert extract_1688_offer_id(url) == "997267311734"
    sample_item = {
        "offerId": "997267311734",
        "title": "秋冬摇粒绒外套卫衣女加绒加厚拉链开衫立领抓绒衣休闲保暖上衣",
        "minOrderQuantity": 1,
        "price": {"min": 23, "max": 24, "currency": "CNY"},
        "priceTiers": [
            {"beginAmount": 1, "price": 24},
            {"beginAmount": 500, "price": 23},
        ],
        "weight_g": 550,
        "dimension": {"length_cm": 35, "width_cm": 30, "height_cm": 5, "volume_cm3": 5250},
    }
    prod = parse_1688_apify_item(url, sample_item)
    assert prod.fetch_status == "ok"
    assert prod.fetch_engine == "apify_1688"
    assert prod.category_code == "apparel"  # 外套/卫衣 -> одежда + ЧЗ!
    assert prod.unit_weight_kg == 0.55
    assert prod.dimensions_cm == "35×30×5 см"

    s_small = build_product_scheme(prod, qty=50, tax_mode="osno22")
    s_bulk = build_product_scheme(prod, qty=600, tax_mode="osno22")
    assert s_small.unit_price == 24.0
    assert s_bulk.unit_price == 23.0  # сработала оптовая ступень priceTiers!


def test_github_tnved_eec_lookup_integration(tmp_path: Path) -> None:
    import json
    db_file = tmp_path / "tnved_eec.json"
    db_file.write_text(json.dumps([
        {"code": "8413708100", "title": "Насосы центробежные прочие промышленные", "rate": "0%"},
        {"code": "8517620009", "title": "Машины для приема, преобразования и передачи голоса, Bluetooth наушники", "rate": "0%"},
    ], ensure_ascii=False), encoding="utf-8")

    hits = lookup_tnved("Промышленные центробежные насосы", db_file)
    assert len(hits) == 1
    assert hits[0].code == "8413708100"
    assert hits[0].duty_pct == 0.0

    html = "<html><head><title>Промышленные центробежные насосы</title><meta property='product:price:amount' content='500'><meta property='product:price:currency' content='USD'></head><body></body></html>"
    prod = parse_product_html("https://example.com/pump", html)
    scheme = build_product_scheme(prod, qty=5, tnved_db_path=str(db_file))
    assert scheme.product.tnved_match_code == "8413708100"
    assert scheme.duty_pct == 0.0
    assert "8413708100" in scheme.action_steps[1]

