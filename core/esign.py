"""3-сторонний электронный документооборот и подписание ЭЦП (Плательщик ↔ VedBoten ↔ Партнёр).

Опирается на проверенные open-source GitHub-паттерны:
- `elapouya/python-docx-template` (docxtpl) + `pallets/jinja` (SandboxedEnvironment) — сборка .docx
- `vgoma/crypto-pro` (`cadesplugin`) — браузерная УКЭП/КЭП (ГОСТ Р 34.10-2012, detached CAdES-BES .sig)
- `documenso/documenso` & `docusealco/docuseal` — конверты подписания, SHA-256 цепочка и Протокол ЭП
- `code-agent-43824/pdf-signing-demo` — серверная фиксация хэшей и метаданных сертификата

В КАЖДЫЙ 3-сторонний конверт автоматически включены оба договора:
  1. Наш Партнёрский агентский договор VedBoten (`06_partner_revshare.docx`, ИНН 24 ч. + RevShare 24 мес.)
  2. Клиентский ВЭД-договор (`01`–`05`: Платёжный агент / Логистика / Таможня / Белый выкуп / ФСА)
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Cm, Pt, RGBColor

from config import settings
from core.contract_builder import CONTRACT_CATALOG, render_contract_docx

_MSK = timezone(timedelta(hours=3))
_VALID_ROLES = ("payer", "agent", "partner")
_ROLE_LABELS = {
    "payer": "Плательщик (Клиент РФ)",
    "agent": "Агент (VedBoten · Мы)",
    "partner": "Партнёр (ВЭД-оператор)",
}
_CLIENT_CONTRACT_IDS = {c["id"] for c in CONTRACT_CATALOG if c["id"] != "partner_revshare"}

DEFAULT_AGENT_PROFILE = {
    "agent_name": os.getenv("VEDBOTEN_AGENT_NAME", "ИП / ООО «ВедБотен Партнёр» (Платформа VedBoten)"),
    "agent_inn": os.getenv("VEDBOTEN_AGENT_INN", "7700000000"),
    "agent_director": os.getenv("VEDBOTEN_AGENT_DIRECTOR", "Генеральный директор / Уполномоченный представитель"),
}


def _now_iso() -> str:
    return datetime.now(_MSK).isoformat(timespec="seconds")


def _clean_inn(raw: Any) -> str:
    return re.sub(r"\D+", "", str(raw or ""))[:12]


def _clean_str(raw: Any, fallback: str = "", max_len: int = 180) -> str:
    s = re.sub(r"[\r\n\t]+", " ", str(raw or "")).strip()
    return s[:max_len] if s else fallback


def _signing_secret() -> bytes:
    secret = (
        os.getenv("ESIGN_SECRET")
        or getattr(settings, "telegram_webhook_secret", "")
        or os.getenv("MCP_AUTH_TOKEN", "")
        or "vedboten-2026-esign-audit-key"
    )
    return secret.encode("utf-8")


def generate_pep_code(envelope_id: str, role: str) -> str:
    """Детерминированный 6-значный код подтверждения ПЭП (ч. 2 ст. 6 63-ФЗ) для конкретной стороны."""
    digest = hmac.new(
        _signing_secret(),
        f"pep:{envelope_id}:{role}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{int(digest[:8], 16) % 1_000_000:06d}"


def compute_audit_seal(envelope: dict[str, Any]) -> str:
    """Вычисляет криптографическую печать SHA-256 всей цепочки документов и подписей."""
    canonical = json.dumps(
        {
            "id": envelope["id"],
            "agency_sha256": envelope["agency_contract_sha256"],
            "client_sha256": envelope["client_contract_sha256"],
            "payer_inn": envelope["payer_inn"],
            "agent_inn": envelope["agent_inn"],
            "partner_inn": envelope["partner_inn"],
            "signatures": {
                role: {
                    "method": sig.get("method"),
                    "signer_inn": sig.get("signer_inn"),
                    "thumbprint": sig.get("thumbprint"),
                    "signed_at": sig.get("signed_at"),
                    "sig_sha256": sig.get("sig_sha256"),
                }
                for role, sig in sorted((envelope.get("signatures_json") or {}).items())
            },
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hmac.new(_signing_secret(), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def render_envelope_contracts(
    payload: dict[str, Any],
    *,
    fx_rate: float = 12.2364,
    rates_date: str = "26.12.2026",
) -> dict[str, Any]:
    """Генерирует ОБА .docx договора 3-сторонней сделки и их SHA-256 хэши.

    1) Наш Партнёрский агентский договор (`partner_revshare`: Мы ↔ Партнёр, ИНН 24 ч., RevShare 24 мес.)
    2) Клиентский ВЭД-договор (`client_contract_id`: Плательщик ↔ Партнёр)
    """
    client_cid = str(payload.get("client_contract_id") or "payment_agent")
    if client_cid not in _CLIENT_CONTRACT_IDS:
        client_cid = "payment_agent"

    contract_date = _clean_str(payload.get("contract_date"), datetime.now(_MSK).strftime("«%d» %m.%Y г."), 40)
    base_num = _clean_str(payload.get("contract_number"), datetime.now(_MSK).strftime("%d%m/2026"), 32)
    city = _clean_str(payload.get("city"), "Москва", 60)

    # 1. Наш Партнёрский агентский договор (Агент = Мы [VedBoten], Принципал = Партнёр)
    agency_params = {
        "city": city,
        "contract_date": contract_date,
        "contract_number": f"АГ-{base_num}",
        "client_name": payload["agent_name"],
        "client_inn": payload["agent_inn"],
        "client_director": payload["agent_director"],
        "counterparty_name": payload["partner_name"],
        "counterparty_inn": payload["partner_inn"],
        "counterparty_director": payload["partner_director"],
        "amount": payload["amount"],
        "currency": payload["currency"],
        "tax_mode": payload["tax_mode"],
        "agent_fee_pct": payload["revshare_pct"],
        "goods_description": f"Привлечение и закрепление ИНН Плательщика {payload['payer_name']} (ИНН {payload['payer_inn']})",
    }
    agency_fname, agency_bytes, _ = render_contract_docx(
        "partner_revshare",
        agency_params,
        fx_rate=fx_rate,
        rates_date=rates_date,
    )

    # 2. Клиентский ВЭД-договор (Клиент/Принципал = Плательщик, Исполнитель/Агент = Партнёр)
    client_params = {
        "city": city,
        "contract_date": contract_date,
        "contract_number": f"ВД-{base_num}",
        "client_name": payload["payer_name"],
        "client_inn": payload["payer_inn"],
        "client_director": payload["payer_director"],
        "counterparty_name": payload["partner_name"],
        "counterparty_inn": payload["partner_inn"],
        "counterparty_director": payload["partner_director"],
        "amount": payload["amount"],
        "currency": payload["currency"],
        "tax_mode": payload["tax_mode"],
        "agent_fee_pct": payload["agent_fee_pct"],
        "china_bank": payload.get("china_bank") or "ICBC / Bank of China (КНР)",
        "goods_description": payload.get("goods_description") or "товары гражданского назначения согласно Инвойсу",
        "include_st40": bool(payload.get("include_st40", True)),
        "include_third_party_ru_en": bool(payload.get("include_third_party_ru_en", True)),
        "include_spot": bool(payload.get("include_spot", True)),
        "include_cz": bool(payload.get("include_cz", True)),
        "include_fsa_guarantee": bool(payload.get("include_fsa_guarantee", True)),
    }
    client_fname, client_bytes, applied_clauses = render_contract_docx(
        client_cid,
        client_params,
        fx_rate=fx_rate,
        rates_date=rates_date,
    )

    return {
        "agency_filename": agency_fname,
        "agency_bytes": agency_bytes,
        "agency_sha256": hashlib.sha256(agency_bytes).hexdigest(),
        "client_filename": client_fname,
        "client_bytes": client_bytes,
        "client_sha256": hashlib.sha256(client_bytes).hexdigest(),
        "applied_clauses": applied_clauses,
    }


def build_audit_certificate_docx(envelope: dict[str, Any]) -> tuple[str, bytes]:
    """Генерирует официальный Протокол электронного подписания (Штамп ЭП · 63-ФЗ) в .docx."""
    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Cm(1.6)
        sec.bottom_margin = Cm(1.6)
        sec.left_margin = Cm(1.8)
        sec.right_margin = Cm(1.6)

    st = doc.styles["Normal"]
    st.font.name = "DejaVu Sans"
    st.font.size = Pt(9.2)
    st.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)

    banner = doc.add_table(rows=1, cols=1)
    banner.alignment = WD_TABLE_ALIGNMENT.CENTER
    c = banner.cell(0, 0)
    c.width = Cm(17.6)
    c._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="0F172A"/>'))
    p0 = c.paragraphs[0]
    r0 = p0.add_run("ФЕДЕРАЛЬНЫЙ ЗАКОН № 63-ФЗ · ПРОТОКОЛ ЭЛЕКТРОННОГО ПОДПИСАНИЯ (ШТАМП ЭП)")
    r0.font.bold = True
    r0.font.size = Pt(8.5)
    r0.font.color.rgb = RGBColor(0x34, 0xD3, 0x99)
    p1 = c.add_paragraph()
    r1 = p1.add_run(f"3-сторонний пакет сделки {envelope['id']}")
    r1.font.bold = True
    r1.font.size = Pt(13.5)
    r1.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    p2 = c.add_paragraph()
    r2 = p2.add_run(
        f"Статус: {envelope['status'].upper()}  |  Создан: {envelope.get('created_at', '')}  |  "
        f"Сумма: {envelope.get('amount', 0):,.0f} {envelope.get('currency', 'CNY')}  |  "
        f"RevShare: {envelope.get('revshare_pct', 0.4)}%"
    )
    r2.font.size = Pt(8.5)
    r2.font.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)

    doc.add_paragraph().paragraph_format.space_after = Pt(2)

    h1 = doc.add_paragraph()
    rh1 = h1.add_run("1. Подписываемые документы и контрольные хэши SHA-256")
    rh1.bold = True
    rh1.font.size = Pt(10.5)

    t1 = doc.add_table(rows=3, cols=3)
    t1.alignment = WD_TABLE_ALIGNMENT.CENTER
    headers1 = ["Документ в пакете", "Стороны", "SHA-256 (контрольная сумма)"]
    rows1 = [
        [
            f"1) Наш Агентский договор\n{envelope['agency_contract_filename']}",
            f"Мы ({envelope['agent_name']}, ИНН {envelope['agent_inn']})\n↔ Партнёр ({envelope['partner_name']}, ИНН {envelope['partner_inn']})",
            envelope["agency_contract_sha256"],
        ],
        [
            f"2) Клиентский ВЭД-договор\n{envelope['client_contract_filename']}",
            f"Плательщик ({envelope['payer_name']}, ИНН {envelope['payer_inn']})\n↔ Партнёр ({envelope['partner_name']}, ИНН {envelope['partner_inn']})",
            envelope["client_contract_sha256"],
        ],
    ]
    for j, text in enumerate(headers1):
        cell = t1.rows[0].cells[j]
        cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="0F172A"/>'))
        r = cell.paragraphs[0].add_run(text)
        r.bold = True
        r.font.size = Pt(8.2)
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    for i, rdata in enumerate(rows1, start=1):
        for j, val in enumerate(rdata):
            cell = t1.rows[i].cells[j]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            r = cell.paragraphs[0].add_run(val)
            r.font.size = Pt(8.0)

    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    h2 = doc.add_paragraph()
    rh2 = h2.add_run("2. Штампы электронных подписей 3 сторон (63-ФЗ)")
    rh2.bold = True
    rh2.font.size = Pt(10.5)

    sigs = envelope.get("signatures_json") or {}
    t2 = doc.add_table(rows=4, cols=4)
    t2.alignment = WD_TABLE_ALIGNMENT.CENTER
    headers2 = ["Роль стороны", "Организация / ИНН", "Тип ЭП / Сертификат", "Время и статус"]
    for j, text in enumerate(headers2):
        cell = t2.rows[0].cells[j]
        cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="059669"/>'))
        r = cell.paragraphs[0].add_run(text)
        r.bold = True
        r.font.size = Pt(8.2)
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

    role_meta = [
        ("agent", envelope["agent_name"], envelope["agent_inn"]),
        ("partner", envelope["partner_name"], envelope["partner_inn"]),
        ("payer", envelope["payer_name"], envelope["payer_inn"]),
    ]
    for i, (role, org_name, org_inn) in enumerate(role_meta, start=1):
        sig = sigs.get(role)
        if sig:
            m_label = (
                f"УКЭП / КЭП (КриптоПро CAdES-BES)\nОтпечаток: {sig.get('thumbprint', '—')}\nВладелец: {sig.get('cert_subject', '—')}"
                if sig.get("method") == "cades_kep"
                else f"ПЭП / УНЭП (ч. 2 ст. 6 63-ФЗ)\nАттестация: {sig.get('sig_sha256', '')[:24]}..."
            )
            st_label = f"ПОДПИСАНО\n{sig.get('signed_at', '')}\nПодписант: {sig.get('signer_name', '')}"
        else:
            m_label = "Ожидает подписания"
            st_label = "НЕ ПОДПИСАНО"

        row_vals = [_ROLE_LABELS[role], f"{org_name}\nИНН: {org_inn}", m_label, st_label]
        for j, val in enumerate(row_vals):
            r = t2.rows[i].cells[j].paragraphs[0].add_run(val)
            r.font.size = Pt(8.0)

    doc.add_paragraph().paragraph_format.space_after = Pt(3)
    p_seal = doc.add_paragraph()
    p_seal.alignment = WD_ALIGN_PARAGRAPH.LEFT
    rs = p_seal.add_run(
        f"Контрольная криптопечать пакета (HMAC-SHA256): {envelope.get('audit_seal_sha256', '')}\n"
        "Откреплённые файлы подписи (.sig / CAdES-BES) пригодны для загрузки в 1С-ЭДО, Контур.Диадок и СБИС."
    )
    rs.font.size = Pt(8.2)
    rs.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    buf = io.BytesIO()
    doc.save(buf)
    return f"Protokol_ECP_{envelope['id']}.docx", buf.getvalue()


class ESignStore:
    """Хранилище конвертов подписания: Supabase REST (прод) с автоматическим SQLite fallback (локально/тесты)."""

    def __init__(self) -> None:
        self._use_supabase = bool(settings.supabase_url and settings.supabase_service_role_key)
        self._base_url = settings.supabase_url.rstrip("/") + "/rest/v1/sign_envelopes"
        self._headers = {
            "apikey": settings.supabase_service_role_key,
            "Authorization": f"Bearer {settings.supabase_service_role_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }
        self._db_path = Path(__file__).resolve().parent.parent / "data" / "ved_agent.db"
        if not self._use_supabase:
            self._init_sqlite()

    def _init_sqlite(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sign_envelopes (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    client_contract_id TEXT NOT NULL,
                    payer_name TEXT NOT NULL,
                    payer_inn TEXT NOT NULL,
                    payer_director TEXT NOT NULL,
                    agent_name TEXT NOT NULL,
                    agent_inn TEXT NOT NULL,
                    agent_director TEXT NOT NULL,
                    partner_name TEXT NOT NULL,
                    partner_inn TEXT NOT NULL,
                    partner_director TEXT NOT NULL,
                    amount REAL NOT NULL,
                    currency TEXT NOT NULL,
                    tax_mode TEXT NOT NULL,
                    agent_fee_pct REAL NOT NULL,
                    revshare_pct REAL NOT NULL,
                    agency_contract_filename TEXT NOT NULL,
                    agency_contract_sha256 TEXT NOT NULL,
                    client_contract_filename TEXT NOT NULL,
                    client_contract_sha256 TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    signatures_json TEXT NOT NULL,
                    audit_seal_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def save_new(self, env: dict[str, Any]) -> dict[str, Any]:
        if self._use_supabase:
            r = httpx.post(self._base_url, headers=self._headers, json=env, timeout=10.0)
            r.raise_for_status()
            rows = r.json()
            return rows[0] if isinstance(rows, list) and rows else env

        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                INSERT INTO sign_envelopes (
                    id, status, client_contract_id,
                    payer_name, payer_inn, payer_director,
                    agent_name, agent_inn, agent_director,
                    partner_name, partner_inn, partner_director,
                    amount, currency, tax_mode, agent_fee_pct, revshare_pct,
                    agency_contract_filename, agency_contract_sha256,
                    client_contract_filename, client_contract_sha256,
                    payload_json, signatures_json, audit_seal_sha256,
                    created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    env["id"], env["status"], env["client_contract_id"],
                    env["payer_name"], env["payer_inn"], env["payer_director"],
                    env["agent_name"], env["agent_inn"], env["agent_director"],
                    env["partner_name"], env["partner_inn"], env["partner_director"],
                    env["amount"], env["currency"], env["tax_mode"], env["agent_fee_pct"], env["revshare_pct"],
                    env["agency_contract_filename"], env["agency_contract_sha256"],
                    env["client_contract_filename"], env["client_contract_sha256"],
                    json.dumps(env["payload_json"], ensure_ascii=False),
                    json.dumps(env["signatures_json"], ensure_ascii=False),
                    env["audit_seal_sha256"],
                    env["created_at"], env["updated_at"],
                ),
            )
            conn.commit()
        return env

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["payload_json"] = json.loads(d["payload_json"]) if isinstance(d["payload_json"], str) else d["payload_json"]
        d["signatures_json"] = json.loads(d["signatures_json"]) if isinstance(d["signatures_json"], str) else d["signatures_json"]
        return d

    def get(self, envelope_id: str) -> dict[str, Any] | None:
        if self._use_supabase:
            r = httpx.get(
                self._base_url,
                headers=self._headers,
                params={"id": f"eq.{envelope_id}", "limit": "1"},
                timeout=10.0,
            )
            r.raise_for_status()
            rows = r.json()
            return rows[0] if rows else None

        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM sign_envelopes WHERE id = ?", (envelope_id,)).fetchone()
            return self._row_to_dict(row) if row else None

    def list_recent(self, limit: int = 12) -> list[dict[str, Any]]:
        if self._use_supabase:
            r = httpx.get(
                self._base_url,
                headers=self._headers,
                params={"order": "created_at.desc", "limit": str(limit)},
                timeout=10.0,
            )
            r.raise_for_status()
            return r.json() or []

        with sqlite3.connect(self._db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM sign_envelopes ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]

    def update_signatures(
        self,
        envelope_id: str,
        *,
        status: str,
        signatures_json: dict[str, Any],
        audit_seal_sha256: str,
    ) -> dict[str, Any] | None:
        updated_at = _now_iso()
        if self._use_supabase:
            r = httpx.patch(
                self._base_url,
                headers=self._headers,
                params={"id": f"eq.{envelope_id}"},
                json={
                    "status": status,
                    "signatures_json": signatures_json,
                    "audit_seal_sha256": audit_seal_sha256,
                    "updated_at": updated_at,
                },
                timeout=10.0,
            )
            r.raise_for_status()
            rows = r.json()
            return rows[0] if rows else None

        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                UPDATE sign_envelopes
                SET status = ?, signatures_json = ?, audit_seal_sha256 = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    json.dumps(signatures_json, ensure_ascii=False),
                    audit_seal_sha256,
                    updated_at,
                    envelope_id,
                ),
            )
            conn.commit()
        return self.get(envelope_id)


def create_deal_envelope(
    params: dict[str, Any],
    *,
    fx_rate: float = 12.2364,
    rates_date: str = "26.12.2026",
    store: ESignStore | None = None,
) -> dict[str, Any]:
    """Создаёт 3-сторонний пакет (Плательщик ↔ Мы [VedBoten] ↔ Партнёр) с нашим агентским договором внутри."""
    client_cid = str(params.get("client_contract_id") or "payment_agent")
    if client_cid not in _CLIENT_CONTRACT_IDS:
        client_cid = "payment_agent"

    currency = str(params.get("currency") or "CNY").upper()
    if currency not in {"CNY", "USD", "EUR", "RUB"}:
        currency = "CNY"
    try:
        amount = max(100.0, min(1_000_000_000.0, float(params.get("amount") or 500_000.0)))
    except (TypeError, ValueError):
        amount = 500_000.0
    try:
        agent_fee_pct = max(0.0, min(30.0, float(params.get("agent_fee_pct", 2.5))))
    except (TypeError, ValueError):
        agent_fee_pct = 2.5
    try:
        revshare_pct = max(0.05, min(20.0, float(params.get("revshare_pct", 0.4))))
    except (TypeError, ValueError):
        revshare_pct = 0.4

    now_iso = _now_iso()
    env_id = f"ENV-{datetime.now(_MSK).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"

    payload = {
        "client_contract_id": client_cid,
        "city": _clean_str(params.get("city"), "Москва", 60),
        "contract_date": datetime.now(_MSK).strftime("«%d» %m.%Y г."),
        "contract_number": f"{datetime.now(_MSK).strftime('%d%m')}-{env_id[-6:]}",
        "payer_name": _clean_str(params.get("payer_name"), "ООО «Плательщик-Импорт»"),
        "payer_inn": _clean_inn(params.get("payer_inn")) or "7701234567",
        "payer_director": _clean_str(params.get("payer_director"), "Генеральный директор"),
        "agent_name": _clean_str(params.get("agent_name"), DEFAULT_AGENT_PROFILE["agent_name"]),
        "agent_inn": _clean_inn(params.get("agent_inn")) or DEFAULT_AGENT_PROFILE["agent_inn"],
        "agent_director": _clean_str(params.get("agent_director"), DEFAULT_AGENT_PROFILE["agent_director"]),
        "partner_name": _clean_str(params.get("partner_name"), "ООО «Белый ВЭД-Партнёр»"),
        "partner_inn": _clean_inn(params.get("partner_inn")) or "7812345678",
        "partner_director": _clean_str(params.get("partner_director"), "Генеральный директор"),
        "amount": amount,
        "currency": currency,
        "tax_mode": _clean_str(params.get("tax_mode"), "osno22", 20),
        "agent_fee_pct": agent_fee_pct,
        "revshare_pct": revshare_pct,
        "china_bank": _clean_str(params.get("china_bank"), "ICBC / Bank of China (КНР)", 100),
        "goods_description": _clean_str(params.get("goods_description"), "товары гражданского назначения по Инвойсу", 160),
        "fx_rate": fx_rate,
        "rates_date": rates_date,
    }

    rendered = render_envelope_contracts(payload, fx_rate=fx_rate, rates_date=rates_date)

    env: dict[str, Any] = {
        "id": env_id,
        "status": "pending",
        "client_contract_id": client_cid,
        "payer_name": payload["payer_name"],
        "payer_inn": payload["payer_inn"],
        "payer_director": payload["payer_director"],
        "agent_name": payload["agent_name"],
        "agent_inn": payload["agent_inn"],
        "agent_director": payload["agent_director"],
        "partner_name": payload["partner_name"],
        "partner_inn": payload["partner_inn"],
        "partner_director": payload["partner_director"],
        "amount": amount,
        "currency": currency,
        "tax_mode": payload["tax_mode"],
        "agent_fee_pct": agent_fee_pct,
        "revshare_pct": revshare_pct,
        "agency_contract_filename": rendered["agency_filename"],
        "agency_contract_sha256": rendered["agency_sha256"],
        "client_contract_filename": rendered["client_filename"],
        "client_contract_sha256": rendered["client_sha256"],
        "payload_json": payload,
        "signatures_json": {},
        "audit_seal_sha256": "",
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    env["audit_seal_sha256"] = compute_audit_seal(env)

    # Опциональная автоподпись с нашей стороны (Агент VedBoten), если включён флаг auto_sign_agent
    if params.get("auto_sign_agent"):
        sig_record = _make_pep_signature(
            env,
            role="agent",
            signer_name=payload["agent_director"],
            signer_inn=payload["agent_inn"],
            ip="server-auto",
            user_agent="VedBoten Auto-Agent Signer",
        )
        env["signatures_json"]["agent"] = sig_record
        env["status"] = "partially_signed"
        env["audit_seal_sha256"] = compute_audit_seal(env)

    db = store or ESignStore()
    saved = db.save_new(env)
    return _format_public_envelope(saved, include_codes=True)


def _make_pep_signature(
    env: dict[str, Any],
    *,
    role: str,
    signer_name: str,
    signer_inn: str,
    ip: str,
    user_agent: str,
) -> dict[str, Any]:
    signed_at = _now_iso()
    token_material = f"{env['id']}|{role}|{env['agency_contract_sha256']}|{env['client_contract_sha256']}|{signer_inn}|{signed_at}"
    attestation = hmac.new(_signing_secret(), token_material.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "role": role,
        "method": "pep_63fz",
        "signer_name": _clean_str(signer_name, _ROLE_LABELS[role], 120),
        "signer_inn": _clean_inn(signer_inn),
        "signed_at": signed_at,
        "ip": ip[:64],
        "user_agent": user_agent[:180],
        "agency_sha256": env["agency_contract_sha256"],
        "client_sha256": env["client_contract_sha256"],
        "sig_sha256": attestation,
    }


def sign_envelope_role(
    envelope_id: str,
    role: str,
    params: dict[str, Any],
    *,
    ip: str = "",
    user_agent: str = "",
    store: ESignStore | None = None,
) -> dict[str, Any]:
    """Подписывает 3-сторонний конверт выбранной ролью (УКЭП КриптоПро CAdES-BES или ПЭП 63-ФЗ)."""
    if role not in _VALID_ROLES:
        raise ValueError("Некорректная роль подписанта (ожидается payer / agent / partner)")

    db = store or ESignStore()
    env = db.get(envelope_id)
    if not env:
        raise ValueError(f"Пакет подписания {envelope_id} не найден")

    method = str(params.get("method") or "pep_63fz").strip().lower()
    if method not in {"cades_kep", "pep_63fz"}:
        raise ValueError("Поддерживаются методы: cades_kep (КриптоПро) или pep_63fz (ПЭП 63-ФЗ)")

    default_name = env.get(f"{role}_director") or _ROLE_LABELS[role]
    default_inn = env.get(f"{role}_inn") or ""
    signer_name = _clean_str(params.get("signer_name"), default_name, 120)
    signer_inn = _clean_inn(params.get("signer_inn")) or default_inn

    if method == "cades_kep":
        sig_agency_b64 = str(params.get("signature_agency_b64") or "").strip()
        sig_client_b64 = str(params.get("signature_client_b64") or "").strip()
        primary_sig = sig_client_b64 or sig_agency_b64
        if len(primary_sig) < 40:
            raise ValueError("Пустая или некорректная откреплённая подпись CAdES-BES от КриптоПро")
        # Проверяем валидность Base64
        try:
            raw_sig = base64.b64decode(primary_sig, validate=False)
        except Exception as exc:
            raise ValueError("Подпись CAdES-BES не является корректным Base64") from exc
        if len(raw_sig) < 32:
            raise ValueError("Слишком короткий бинарный блок подписи CAdES-BES")

        sig_record = {
            "role": role,
            "method": "cades_kep",
            "signer_name": signer_name,
            "signer_inn": signer_inn,
            "cert_subject": _clean_str(params.get("cert_subject"), signer_name, 220),
            "cert_issuer": _clean_str(params.get("cert_issuer"), "УЦ ФНС / Аккредитованный УЦ РФ", 180),
            "thumbprint": _clean_str(params.get("thumbprint"), "", 64).upper(),
            "cert_valid_to": _clean_str(params.get("cert_valid_to"), "", 40),
            "signature_agency_b64": sig_agency_b64[:120_000],
            "signature_client_b64": sig_client_b64[:120_000],
            "sig_sha256": hashlib.sha256(raw_sig).hexdigest(),
            "agency_sha256": env["agency_contract_sha256"],
            "client_sha256": env["client_contract_sha256"],
            "signed_at": _now_iso(),
            "ip": ip[:64],
            "user_agent": user_agent[:180],
        }
    else:
        code = re.sub(r"\D+", "", str(params.get("verification_code") or ""))
        expected = generate_pep_code(envelope_id, role)
        if code != expected:
            raise ValueError("Неверный 6-значный код подтверждения ПЭП (проверьте код для вашей роли)")
        sig_record = _make_pep_signature(
            env,
            role=role,
            signer_name=signer_name,
            signer_inn=signer_inn,
            ip=ip,
            user_agent=user_agent,
        )

    sigs = dict(env.get("signatures_json") or {})
    sigs[role] = sig_record
    all_signed = all(r in sigs for r in _VALID_ROLES)
    new_status = "completed" if all_signed else "partially_signed"

    env["signatures_json"] = sigs
    env["status"] = new_status
    new_seal = compute_audit_seal(env)
    updated = db.update_signatures(
        envelope_id,
        status=new_status,
        signatures_json=sigs,
        audit_seal_sha256=new_seal,
    )
    return _format_public_envelope(updated or env, include_codes=False)


def _format_public_envelope(env: dict[str, Any], *, include_codes: bool = False) -> dict[str, Any]:
    sigs = env.get("signatures_json") or {}
    # Не отдаём огромные base64-блоки в обзорном JSON (отдаются отдельным download-запросом)
    clean_sigs: dict[str, Any] = {}
    for role, sig in sigs.items():
        clean_sigs[role] = {
            "role": role,
            "method": sig.get("method"),
            "signer_name": sig.get("signer_name"),
            "signer_inn": sig.get("signer_inn"),
            "cert_subject": sig.get("cert_subject", ""),
            "thumbprint": sig.get("thumbprint", ""),
            "cert_valid_to": sig.get("cert_valid_to", ""),
            "signed_at": sig.get("signed_at"),
            "sig_sha256": sig.get("sig_sha256", ""),
            "has_cades_sig": bool(sig.get("signature_client_b64") or sig.get("signature_agency_b64")),
        }

    base_url = (os.getenv("PUBLIC_BASE_URL", "").strip() or "https://ved-china-agent-bot.vercel.app").rstrip("/")
    signing_links = {
        role: f"{base_url}/?tab=esign&envelope={env['id']}&role={role}"
        for role in _VALID_ROLES
    }
    res: dict[str, Any] = {
        "id": env["id"],
        "status": env["status"],
        "client_contract_id": env["client_contract_id"],
        "payer": {"name": env["payer_name"], "inn": env["payer_inn"], "director": env["payer_director"]},
        "agent": {"name": env["agent_name"], "inn": env["agent_inn"], "director": env["agent_director"]},
        "partner": {"name": env["partner_name"], "inn": env["partner_inn"], "director": env["partner_director"]},
        "amount": float(env["amount"]),
        "currency": env["currency"],
        "tax_mode": env["tax_mode"],
        "agent_fee_pct": float(env["agent_fee_pct"]),
        "revshare_pct": float(env["revshare_pct"]),
        "documents": {
            "agency": {
                "title": "Партнёрский агентский договор VedBoten (ИНН 24 ч. + RevShare 24 мес.)",
                "filename": env["agency_contract_filename"],
                "sha256": env["agency_contract_sha256"],
            },
            "client": {
                "title": "Клиентский ВЭД-договор (Плательщик ↔ Партнёр)",
                "filename": env["client_contract_filename"],
                "sha256": env["client_contract_sha256"],
            },
        },
        "signatures": clean_sigs,
        "signed_count": len(clean_sigs),
        "audit_seal_sha256": env.get("audit_seal_sha256", ""),
        "signing_links": signing_links,
        "created_at": env.get("created_at", ""),
        "updated_at": env.get("updated_at", ""),
    }
    if include_codes:
        res["pep_codes"] = {role: generate_pep_code(env["id"], role) for role in _VALID_ROLES}
    return res


def download_envelope_artifact(
    envelope_id: str,
    artifact: str,
    *,
    role: str = "",
    store: ESignStore | None = None,
) -> dict[str, Any]:
    """Отдаёт выбранный файл из конверта в Base64: agency_docx | client_docx | audit_docx | cades_sig."""
    db = store or ESignStore()
    env = db.get(envelope_id)
    if not env:
        raise ValueError(f"Пакет {envelope_id} не найден")

    payload = env.get("payload_json") or {}
    fx_rate = float(payload.get("fx_rate") or 12.2364)
    rates_date = str(payload.get("rates_date") or "26.12.2026")

    if artifact == "agency_docx":
        rendered = render_envelope_contracts(payload, fx_rate=fx_rate, rates_date=rates_date)
        return {
            "filename": rendered["agency_filename"],
            "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "sha256": rendered["agency_sha256"],
            "content_base64": base64.b64encode(rendered["agency_bytes"]).decode("ascii"),
        }
    if artifact == "client_docx":
        rendered = render_envelope_contracts(payload, fx_rate=fx_rate, rates_date=rates_date)
        return {
            "filename": rendered["client_filename"],
            "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "sha256": rendered["client_sha256"],
            "content_base64": base64.b64encode(rendered["client_bytes"]).decode("ascii"),
        }
    if artifact == "audit_docx":
        fname, raw = build_audit_certificate_docx(env)
        return {
            "filename": fname,
            "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "content_base64": base64.b64encode(raw).decode("ascii"),
        }
    if artifact == "cades_sig":
        sigs = env.get("signatures_json") or {}
        sig = sigs.get(role) if role in sigs else next(iter(sigs.values()), None)
        if not sig or sig.get("method") != "cades_kep":
            raise ValueError("Откреплённая подпись КриптоПро (.sig) для этой роли отсутствует")
        b64_sig = sig.get("signature_client_b64") or sig.get("signature_agency_b64") or ""
        return {
            "filename": f"{envelope_id}_{sig.get('role', 'signer')}.docx.sig",
            "mime": "application/pkcs7-signature",
            "sha256": sig.get("sig_sha256", ""),
            "content_base64": b64_sig,
        }
    raise ValueError(f"Неизвестный артефакт: {artifact}")
