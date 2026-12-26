"""Тесты конструктора ВЭД-договоров 2026 (docxtpl + Jinja2 SandboxedEnvironment)."""
from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.web import _build_bootstrap, _handle_contract  # noqa: E402
from core.contract_builder import CONTRACT_CATALOG, render_contract_docx  # noqa: E402


def _extract_text(raw: bytes) -> str:
    doc = Document(io.BytesIO(raw))
    parts = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


def test_all_six_contracts_render_cleanly() -> None:
    assert len(CONTRACT_CATALOG) == 6
    for meta in CONTRACT_CATALOG:
        fname, raw, _clauses = render_contract_docx(
            meta["id"],
            {
                "client_name": "ООО «Тест-ВЭД»",
                "client_inn": "7709988776",
                "counterparty_name": "ООО «Партнёр-Оператор»",
                "amount": 500_000,
                "currency": "CNY",
                "tax_mode": "osno22",
            },
            fx_rate=12.2364,
            rates_date="26.12.2026",
        )
        assert fname.endswith(".docx")
        assert len(raw) > 20_000
        text = _extract_text(raw)
        assert "{{" not in text and "{%" not in text
        assert "ООО «Тест-ВЭД»" in text
        assert "7709988776" in text


def test_conditional_clause_toggle_and_ssti_protection() -> None:
    # Проверка отключения условной оговорки ст. 40 + защита от SSTI-инъекции
    _, raw_off, clauses_off = render_contract_docx(
        "payment_agent",
        {
            "client_name": "{{ 7 * 7 }} ООО «Безопасность»",
            "include_st40": False,
            "include_third_party_ru_en": False,
        },
    )
    txt = _extract_text(raw_off)
    assert "49" not in txt
    assert "303-ЭС26-8542" not in txt
    assert clauses_off == []


def test_web_api_contract_bootstrap_and_generation() -> None:
    boot = _build_bootstrap()
    assert boot["ok"] is True
    assert len(boot["contracts"]) == 6

    res = _handle_contract({
        "contract_id": "white_buyout",
        "client_name": "ИП Селлер ВБ",
        "client_inn": "500112233445",
        "amount": 300_000,
        "currency": "CNY",
        "include_cz": True,
    })
    assert res["ok"] is True
    assert res["filename"].endswith(".docx")
    raw = base64.b64decode(res["docx_base64"])
    txt = _extract_text(raw)
    assert "ИП Селлер ВБ" in txt
    assert "ЧЕСТНЫЙ ЗНАК" in txt.upper()
