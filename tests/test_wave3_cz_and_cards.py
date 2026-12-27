"""Тесты Волны 3: True API «Честный ЗНАК» (клиентская подпись УКЭП) + Dry-Run черновики WB/Ozon."""
from __future__ import annotations

import base64
import io
from unittest.mock import MagicMock, patch

import openpyxl
import pytest

from api.web import (
    _build_bootstrap,
    _handle_card_draft_build,
    _handle_cz_auth_signin,
    _handle_cz_order_spec,
)
from core.card_drafts import (
    CardDraftInput,
    build_card_drafts,
    build_card_drafts_xlsx,
    normalize_ean13,
)
from core.chestny_znak import (
    CZ_PRODUCT_GROUPS_2026,
    ChestnyZnakError,
    CzImportOrderInput,
    build_import_km_order_spec,
    check_cises_status,
    exchange_signed_challenge,
    get_auth_challenge,
)


def test_cz_true_api_auth_challenge_signin_and_cises_info():
    assert len(CZ_PRODUCT_GROUPS_2026) == 10

    key_resp = MagicMock(status_code=200)
    key_resp.json.return_value = {"uuid": "abc-123", "data": "CHALLENGE_STRING_XYZ"}

    signin_resp = MagicMock(status_code=200)
    signin_resp.json.return_value = {"token": "transient-jwt-token-10h"}

    cises_resp = MagicMock(status_code=200)
    cises_resp.json.return_value = [
        {
            "cisInfo": {
                "cis": "0104600000000017215testCIS123",
                "gtin": "04600000000017",
                "productName": "Футболка хлопок",
                "status": "EMITTED",
                "ownerInn": "7707083893",
                "productGroup": "lp",
                "emissionType": "FOREIGN",
            }
        }
    ]

    mock_client = MagicMock()
    mock_client.__enter__.return_value.get.return_value = key_resp
    mock_client.__enter__.return_value.post.side_effect = [signin_resp, cises_resp]

    with patch("core.chestny_znak.httpx.Client", return_value=mock_client):
        ch = get_auth_challenge()
        assert ch["uuid"] == "abc-123"
        assert ch["sign_mode"] == "attached_cades_bes_base64"

        auth = exchange_signed_challenge(uuid=ch["uuid"], signed_data_b64="MIAG CSqG\nSIb3", inn="7707083893")
        assert auth["token"] == "transient-jwt-token-10h"
        assert auth["persisted"] is False

        items = check_cises_status(token=auth["token"], cises=["0104600000000017215testCIS123"], product_group="lp")
        assert len(items) == 1
        assert items[0]["status"] == "EMITTED"
        assert items[0]["owner_inn"] == "7707083893"

    with pytest.raises(ChestnyZnakError):
        exchange_signed_challenge(uuid="", signed_data_b64="")


def test_cz_import_km_order_spec_cost_and_payloads():
    spec = build_import_km_order_spec(
        CzImportOrderInput(product_group="shoes", gtin="4601234567890", quantity=2000, tnved_code="640299")
    )
    assert spec["dry_run"] is True
    assert spec["gtin"] == "04601234567890"
    assert abs(spec["emission_cost_rub"] - 2000 * 0.61) < 0.01
    assert spec["suz_order_payload"]["releaseMethodType"] == "IMPORT"
    assert spec["fts_introduce_payload"]["type"] == "LP_INTRODUCE_GOODS_CROSSBORDER_FTS"
    assert len(spec["checklist"]) == 4


def test_card_drafts_validation_vat_and_xlsx():
    ean, fixed = normalize_ean13("4601234567899")
    assert len(ean) == 13
    assert fixed is True
    ean2, fixed2 = normalize_ean13(ean)
    assert ean2 == ean and fixed2 is False

    long_title = "Очень длинное SEO-название хлопковой футболки оверсайз из Китая премиум качества 2026"
    draft = build_card_drafts(
        CardDraftInput(
            title=long_title,
            vendor_code="TSHIRT-CN-01",
            barcode="4601234567899",
            tnved_code="6109100000",
            retail_price_rub=1490.0,
            tax_mode="usn5",
            requires_cz=False,
        )
    )
    assert draft["dry_run"] is True
    assert draft["wb_title_len"] <= 60
    assert draft["requires_cz_detected"] is True
    assert draft["ozon_v3_draft"]["body"]["items"][0]["vat"] == "0.05"
    assert len(draft["warnings"]) >= 3

    fname, xbytes = build_card_drafts_xlsx(draft)
    assert fname.endswith(".xlsx")
    wb = openpyxl.load_workbook(io.BytesIO(xbytes))
    assert wb.sheetnames == ["WB Card Draft", "Ozon Card Draft"]
    assert wb["WB Card Draft"]["B6"].value == draft["ean13"]


def test_web_api_wave3_endpoints():
    boot = _build_bootstrap()
    assert len(boot["cz_groups"]) == 10

    bad = _handle_cz_auth_signin({"uuid": "", "signed_data_b64": ""})
    assert bad["ok"] is False

    spec_res = _handle_cz_order_spec({"product_group": "lp", "quantity": 500})
    assert spec_res["ok"] is True
    assert abs(spec_res["spec"]["emission_cost_rub"] - 305.0) < 0.01

    card_res = _handle_card_draft_build(
        {"title": "Набор плечиков PP 10 шт", "retail_price_rub": 690, "tax_mode": "osno22", "include_xlsx": True}
    )
    assert card_res["ok"] is True
    assert card_res["filename"].endswith(".xlsx")
    raw = base64.b64decode(card_res["xlsx_base64"])
    assert raw[:2] == b"PK"
