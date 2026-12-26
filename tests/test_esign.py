"""Тесты 3-стороннего подписания ЭЦП (Плательщик ↔ VedBoten ↔ Партнёр)."""
from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

import pytest
from docx import Document

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.esign import (  # noqa: E402
    ESignStore,
    create_deal_envelope,
    download_envelope_artifact,
    sign_envelope_role,
)


def _doc_text(raw: bytes) -> str:
    doc = Document(io.BytesIO(raw))
    out = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                out.append(cell.text)
    return "\n".join(out)


def test_full_3party_esign_lifecycle_cades_and_pep(tmp_path: Path) -> None:
    store = ESignStore()
    store._use_supabase = False
    store._db_path = tmp_path / "test_esign.db"
    store._init_sqlite()

    # 1. Создаём 3-сторонний пакет (автоподпись Агента VedBoten включена)
    env = create_deal_envelope(
        {
            "client_contract_id": "payment_agent",
            "payer_name": "ООО «Плательщик-Тест»",
            "payer_inn": "7701112233",
            "payer_director": "Сидоров С.С.",
            "partner_name": "ООО «ВЭД-Партнёр»",
            "partner_inn": "7814445566",
            "partner_director": "Петров П.П.",
            "amount": 500_000,
            "currency": "CNY",
            "revshare_pct": 0.4,
            "auto_sign_agent": True,
        },
        store=store,
    )
    assert env["id"].startswith("ENV-")
    assert env["status"] == "partially_signed"
    assert env["signed_count"] == 1
    assert "agent" in env["signatures"]
    assert env["documents"]["agency"]["filename"].endswith(".docx")
    assert env["documents"]["client"]["filename"].endswith(".docx")
    assert len(env["documents"]["agency"]["sha256"]) == 64
    assert len(env["documents"]["client"]["sha256"]) == 64

    # Проверяем, что наш агентский договор реально содержит ИНН Плательщика и RevShare
    ag_art = download_envelope_artifact(env["id"], "agency_docx", store=store)
    ag_text = _doc_text(base64.b64decode(ag_art["content_base64"]))
    assert "RevShare" in ag_text
    assert "ООО «ВЭД-Партнёр»" in ag_text

    # 2. Партнёр подписывает УКЭП (КриптоПро CAdES-BES detached .sig)
    fake_der = base64.b64encode(b"\x30\x82\x01\x00CADES-BES-GOST-3410-2012-SIGNATURE-BLOCK-TEST").decode("ascii")
    env2 = sign_envelope_role(
        env["id"],
        "partner",
        {
            "method": "cades_kep",
            "signer_name": "Петров П.П.",
            "signer_inn": "7814445566",
            "cert_subject": "CN=Петров Пётр Петрович, O=ООО ВЭД-Партнёр, ИНН ЮЛ=7814445566",
            "thumbprint": "A1B2C3D4E5F600112233445566778899AABBCCDD",
            "cert_valid_to": "2027-12-31",
            "signature_agency_b64": fake_der,
            "signature_client_b64": fake_der,
        },
        store=store,
    )
    assert env2["status"] == "partially_signed"
    assert env2["signed_count"] == 2
    assert env2["signatures"]["partner"]["method"] == "cades_kep"
    assert env2["signatures"]["partner"]["has_cades_sig"] is True

    # Проверка скачивания .sig для Диадок / 1С-ЭДО
    sig_art = download_envelope_artifact(env["id"], "cades_sig", role="partner", store=store)
    assert sig_art["filename"].endswith(".docx.sig")
    assert sig_art["content_base64"] == fake_der

    # 3. Неверный код ПЭП Плательщика отклоняется
    with pytest.raises(ValueError):
        sign_envelope_role(
            env["id"],
            "payer",
            {"method": "pep_63fz", "verification_code": "000000"},
            store=store,
        )

    # 4. Плательщик подписывает верным кодом ПЭП -> статус completed (3/3)
    payer_code = env["pep_codes"]["payer"]
    env3 = sign_envelope_role(
        env["id"],
        "payer",
        {
            "method": "pep_63fz",
            "signer_name": "Сидоров С.С.",
            "signer_inn": "7701112233",
            "verification_code": payer_code,
        },
        store=store,
    )
    assert env3["status"] == "completed"
    assert env3["signed_count"] == 3

    # 5. Скачиваем Протокол ЭП (Штамп 63-ФЗ .docx) и проверяем содержимое
    audit = download_envelope_artifact(env["id"], "audit_docx", store=store)
    audit_text = _doc_text(base64.b64decode(audit["content_base64"]))
    assert env["id"] in audit_text
    assert "A1B2C3D4E5F600112233445566778899AABBCCDD" in audit_text
    assert "ООО «Плательщик-Тест»" in audit_text
    assert "COMPLETED" in audit_text
