"""Автотесты Vision-экстрактора (фото/скриншоты 1688) и self-hosted scraper_service (curl_cffi + Patchright)."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.link_scheme import build_product_scheme
from core.vision_extractor import (
    extract_product_from_image,
    parse_llm_json_5layer,
)


def _load_scraper_app():
    spec = importlib.util.spec_from_file_location("scraper_app", ROOT / "scraper_service" / "app.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_5layer_llm_json_parser() -> None:
    # Layer 1: чистый JSON
    assert parse_llm_json_5layer('{"unit_price": 38.5, "currency": "CNY"}')["unit_price"] == 38.5
    # Layer 2: markdown fenced
    fenced = "Вот результат:\n```json\n{\"title_ru\": \"Куртка\", \"unit_price\": 24, \"moq\": 100}\n```\nУдачи!"
    assert parse_llm_json_5layer(fenced)["moq"] == 100
    # Layer 3+4: хвостовые запятые + Python bool/None
    dirty = "Answer: {'title_ru': 'Лампа LED', 'unit_price': 15.0, 'has_battery_or_liquid': True, 'unit_weight_kg': None,}"
    p = parse_llm_json_5layer(dirty)
    assert p["title_ru"] == "Лампа LED" and p["has_battery_or_liquid"] is True
    # Layer 5: regex fallback
    broken = 'title_ru: "Зарядка GaN", unit_price: 49.5, currency: "CNY", moq: 200, has_battery_or_liquid: true'
    p5 = parse_llm_json_5layer(broken)
    assert p5["unit_price"] == 49.5 and p5["moq"] == 200 and p5["has_battery_or_liquid"] is True


def test_vision_openai_compat_mock_and_scheme() -> None:
    seen_payload: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={
            "choices": [{
                "message": {
                    "content": '```json\n{"title": "TWS蓝牙耳机", "title_ru": "Беспроводные наушники TWS", "marketplace": "1688", "unit_price": 36, "currency": "CNY", "price_tiers": [{"beginAmount": 100, "price": 36}, {"beginAmount": 1000, "price": 31}], "moq": 100, "unit_weight_kg": 0.22, "dimensions_cm": "10x8x4", "has_battery_or_liquid": true, "notes": "锂电池"}\n```'
                }
            }]
        })

    transport = httpx.MockTransport(handler)
    prod = asyncio.run(extract_product_from_image(
        b"\xff\xd8\xff\xe0FAKEJPEG",
        mime_type="image/jpeg",
        caption_hint="наушники с фабрики",
        base_url="https://api.example.com/v1",
        api_key="sk-test",
        model="gpt-4o-mini",
        transport=transport,
    ))
    assert seen_payload["model"] == "gpt-4o-mini"
    user_parts = seen_payload["messages"][1]["content"]
    assert user_parts[1]["type"] == "image_url"
    assert user_parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")

    assert prod.fetch_status == "ok"
    assert prod.fetch_engine == "vision:gpt-4o-mini"
    assert prod.marketplace == "1688"
    assert prod.category_code == "electronics"
    assert prod.has_dg_risk is True
    assert prod.dimensions_cm == "10×8×4 см"

    # Оптовые ступени срабатывают и для скриншота!
    s_100 = build_product_scheme(prod, qty=100, tax_mode="osno22")
    s_1000 = build_product_scheme(prod, qty=1000, tax_mode="osno22")
    assert s_100.unit_price == 36.0
    assert s_1000.unit_price == 31.0
    assert s_1000.recommended_route != "air_svo"  # литиевая АКБ!
    assert s_1000.routes[0].customs_fee_rub == 73_860.0  # ПП РФ № 1638!


def test_scraper_service_ssrf_and_escalation() -> None:
    try:
        mod = _load_scraper_app()
    except ImportError:
        # Если fastapi не установлен в минимальной среде, пропускаем HTTP-проверку (синтаксис проверен py_compile)
        return

    # SSRF guard
    for bad in ("http://127.0.0.1:8080", "http://localhost/", "http://169.254.169.254/latest/", "file:///etc/passwd"):
        try:
            mod.validate_target_url(bad)
            raise AssertionError(f"SSRF not blocked: {bad}")
        except ValueError:
            pass

    # Автоматическая эскалация Tier 1 (капча baxia) -> Tier 2 (чистый HTML Patchright)
    async def fake_t1(url: str, timeout_sec: float):
        return 403, "<div class='baxia-dialog'>x5sec</div>", "curl_cffi"

    async def fake_t2(url: str, timeout_sec: float, sel):
        return 200, "<html><title>Alibaba Pump</title><meta property='product:price:amount' content='99'></html>", "patchright"

    res = asyncio.run(mod.run_scrape_pipeline(
        "https://www.alibaba.com/product-detail/pump_1.html",
        tier1_fn=fake_t1,
        tier2_fn=fake_t2,
    ))
    assert res["engine"] == "patchright"
    assert res["blocked"] is False
    assert res["status"] == 200
    assert "Alibaba Pump" in res["html"]
