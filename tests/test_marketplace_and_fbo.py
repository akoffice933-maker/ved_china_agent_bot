"""Тесты Волны 2: Read-Only адаптеры Ozon / WB API + расчёт и Excel-генератор FBO Packing List."""
from __future__ import annotations

import base64
import io
from unittest.mock import MagicMock, patch

import openpyxl
import pytest

from api.web import _build_bootstrap, _handle_fbo_packing_list, _handle_mp_fetch_readonly
from core.fbo_packing import (
    FBO_WAREHOUSES,
    FboPackingInput,
    build_fbo_packing_xlsx,
    calculate_fbo_packing,
)
from core.marketplace_adapter import (
    MP_CATEGORY_TARIFFS_2026,
    MarketplaceAdapterError,
    OzonReadOnlyAdapter,
    WildberriesReadOnlyAdapter,
    fetch_marketplace_readonly,
)


def test_category_tariffs_and_readonly_validation():
    assert len(MP_CATEGORY_TARIFFS_2026) == 12
    assert OzonReadOnlyAdapter.read_only is True
    assert WildberriesReadOnlyAdapter.read_only is True

    with pytest.raises(MarketplaceAdapterError):
        OzonReadOnlyAdapter(client_id="", api_key="key")

    with pytest.raises(MarketplaceAdapterError):
        WildberriesReadOnlyAdapter(api_token="")

    with pytest.raises(MarketplaceAdapterError):
        fetch_marketplace_readonly(marketplace="amazon", api_key="x")


def test_ozon_readonly_adapter_parses_v4_prices():
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "items": [
            {
                "product_id": 123456,
                "offer_id": "HANGER-PP-10",
                "price": {"marketing_price": "690.00", "price": "750.00"},
                "commissions": {
                    "sales_percent_fbo": 18.0,
                    "sales_percent_fbs": 20.0,
                    "fbo_direct_flow_trans_max_amount": 64.0,
                    "fbo_deliv_to_customer_amount": 25.0,
                },
            }
        ]
    }
    mock_client = MagicMock()
    mock_client.__enter__.return_value.post.return_value = fake_resp

    with patch("core.marketplace_adapter.httpx.Client", return_value=mock_client):
        skus = fetch_marketplace_readonly(marketplace="ozon", client_id="999", api_key="secret-ro", limit=5)

    assert len(skus) == 1
    assert skus[0]["vendor_code"] == "HANGER-PP-10"
    assert skus[0]["retail_price_rub"] == 690.0
    assert skus[0]["commission_fbo_pct"] == 18.0
    assert skus[0]["logistics_fbo_rub"] == 89.0


def test_wb_readonly_adapter_parses_cards_and_commissions():
    comm_resp = MagicMock(status_code=200)
    comm_resp.json.return_value = {
        "report": [{"subjectName": "Вешалки", "kgvpMarketplace": 19.5, "kgvpSupplier": 21.5}]
    }
    box_resp = MagicMock(status_code=200)
    box_resp.json.return_value = {
        "response": {"data": {"warehouseList": [{"boxDeliveryBase": "46,0"}]}}
    }
    cards_resp = MagicMock(status_code=200)
    cards_resp.json.return_value = {
        "cards": [
            {
                "nmID": 778899,
                "vendorCode": "WB-HANGER-10",
                "title": "Вешалки-плечики PP 10 шт",
                "subjectName": "Вешалки",
                "dimensions": {"length": 42, "width": 22, "height": 8},
                "sizes": [{"skus": ["2039485712345"]}],
            }
        ]
    }

    def _side_effect(method, url, **kwargs):
        if "tariffs/commission" in url:
            return comm_resp
        if "tariffs/box" in url:
            return box_resp
        return cards_resp

    mock_client = MagicMock()
    mock_client.__enter__.return_value.request.side_effect = _side_effect

    with patch("core.marketplace_adapter.httpx.Client", return_value=mock_client):
        skus = fetch_marketplace_readonly(marketplace="wb", api_key="wb-ro-token", limit=5)

    assert len(skus) == 1
    assert skus[0]["sku_id"] == "778899"
    assert skus[0]["barcode"] == "2039485712345"
    assert skus[0]["commission_fbo_pct"] == 19.5
    assert skus[0]["logistics_fbo_rub"] == 46.0


def test_fbo_packing_boxes_pallets_cz_and_xlsx():
    # Малая партия -> Короба
    small_inp = FboPackingInput(total_units=200, units_per_box=50, box_length_cm=50, box_width_cm=40, box_height_cm=30)
    small_res = calculate_fbo_packing(small_inp)
    assert small_res.total_boxes == 4
    assert "Короба" in small_res.shipment_type
    assert small_res.palletizing_rub == 0.0

    # Крупная партия с ЧЗ -> Монопаллеты + валидный .xlsx с формулами
    big_inp = FboPackingInput(
        sku_title="Плечики PP Иу",
        vendor_code="YIWU-PP-200",
        barcode="4601234567890",
        total_units=40_000,
        units_per_box=200,
        box_length_cm=70,
        box_width_cm=48,
        box_height_cm=30,
        box_gross_kg=10.0,
        warehouse_id="wb_koledino",
        requires_cz=True,
    )
    big_res = calculate_fbo_packing(big_inp)
    assert big_res.total_boxes == 200
    assert big_res.pallets_required >= 14
    assert "Монопаллеты" in big_res.shipment_type
    assert abs(big_res.cz_codes_rub - 40_000 * 0.61) < 1.0

    fname, xbytes = build_fbo_packing_xlsx(big_inp, big_res)
    assert fname.endswith(".xlsx")
    wb = openpyxl.load_workbook(io.BytesIO(xbytes), data_only=False)
    ws = wb["FBO Packing List"]
    assert str(ws["F8"].value).startswith("=ROUNDUP(")
    assert str(ws["E18"].value).startswith("=SUM(")


def test_web_api_wave2_endpoints():
    boot = _build_bootstrap()
    assert len(boot["mp_categories"]) == 12
    assert len(boot["fbo_warehouses"]) == len(FBO_WAREHOUSES)

    bad_mp = _handle_mp_fetch_readonly({"marketplace": "ozon", "client_id": "", "api_key": ""})
    assert bad_mp["ok"] is False

    fbo = _handle_fbo_packing_list({"total_units": 1000, "units_per_box": 50, "include_xlsx": True})
    assert fbo["ok"] is True
    assert fbo["packing"]["total_boxes"] == 20
    assert fbo["filename"].endswith(".xlsx")
    raw = base64.b64decode(fbo["xlsx_base64"])
    assert raw[:2] == b"PK"
