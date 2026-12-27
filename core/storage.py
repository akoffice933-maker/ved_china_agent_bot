"""SQLite хранилище заявок (лидов) клиентов и журнала расчётов."""
from __future__ import annotations

import csv
import io
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


VALID_LEAD_STATUSES: tuple[str, ...] = ("new", "in_progress", "won", "paid", "lost")


def csv_safe_cell(val: Any) -> Any:
    """Защита от CSV Formula Injection / Excel DDE (CWE-1236)."""
    if val is None:
        return ""
    if isinstance(val, (int, float)):
        return val
    s = str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


class Storage:
    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    tg_user_id INTEGER,
                    tg_username TEXT,
                    company_name TEXT,
                    contact TEXT NOT NULL,
                    amount REAL,
                    currency TEXT,
                    tax_mode TEXT,
                    channel TEXT,
                    comment TEXT,
                    status TEXT NOT NULL DEFAULT 'new',
                    utm_source TEXT DEFAULT '',
                    utm_campaign TEXT DEFAULT '',
                    client_inn TEXT DEFAULT '',
                    partner_name TEXT DEFAULT '',
                    deal_amount_rub REAL DEFAULT 0,
                    commission_rub REAL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS calc_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    tg_user_id INTEGER,
                    kind TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                """
            )
            # Мягкая миграция существующих локальных SQLite БД
            existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(leads)").fetchall()}
            for col_name, col_def in (
                ("utm_source", "TEXT DEFAULT ''"),
                ("utm_campaign", "TEXT DEFAULT ''"),
                ("client_inn", "TEXT DEFAULT ''"),
                ("partner_name", "TEXT DEFAULT ''"),
                ("deal_amount_rub", "REAL DEFAULT 0"),
                ("commission_rub", "REAL DEFAULT 0"),
            ):
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE leads ADD COLUMN {col_name} {col_def}")

    def add_lead(
        self,
        tg_user_id: int,
        tg_username: str,
        contact: str,
        company_name: str = "",
        amount: float | None = None,
        currency: str = "",
        tax_mode: str = "",
        channel: str = "",
        comment: str = "",
        utm_source: str = "",
        utm_campaign: str = "",
        client_inn: str = "",
        partner_name: str = "",
        deal_amount_rub: float = 0.0,
        commission_rub: float = 0.0,
    ) -> int:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO leads (
                    created_at, tg_user_id, tg_username, company_name,
                    contact, amount, currency, tax_mode, channel, comment,
                    utm_source, utm_campaign, client_inn, partner_name,
                    deal_amount_rub, commission_rub
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now, tg_user_id, tg_username or "", company_name, contact,
                    amount, currency, tax_mode, channel, comment,
                    utm_source or "", utm_campaign or "", client_inn or "",
                    partner_name or "", float(deal_amount_rub or 0.0), float(commission_rub or 0.0),
                ),
            )
            return int(cur.lastrowid or 0)

    def log_calc(self, tg_user_id: int, kind: str, payload: dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO calc_logs (created_at, tg_user_id, kind, payload_json) VALUES (?, ?, ?, ?)",
                (now, tg_user_id, kind, json.dumps(payload, ensure_ascii=False, default=str)),
            )

    def list_leads(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM leads ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_lead(self, lead_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM leads WHERE id = ?", (int(lead_id),)).fetchone()
            return dict(row) if row else None

    def update_lead_status(self, lead_id: int, status: str) -> bool:
        if status not in VALID_LEAD_STATUSES:
            raise ValueError(f"Недопустимый статус заявки: {status}")
        with self._connect() as conn:
            cur = conn.execute("UPDATE leads SET status = ? WHERE id = ?", (status, int(lead_id)))
            return cur.rowcount > 0

    def update_lead_details(
        self,
        lead_id: int,
        *,
        contact: str | None = None,
        company_name: str | None = None,
        client_inn: str | None = None,
    ) -> bool:
        fields: list[str] = []
        vals: list[Any] = []
        if contact is not None and contact.strip():
            fields.append("contact = ?")
            vals.append(contact.strip()[:160])
        if company_name is not None and company_name.strip():
            fields.append("company_name = ?")
            vals.append(company_name.strip()[:160])
        if client_inn is not None and client_inn.strip():
            fields.append("client_inn = ?")
            vals.append(client_inn.strip()[:12])
        if not fields:
            return False
        vals.append(int(lead_id))
        with self._connect() as conn:
            cur = conn.execute(f"UPDATE leads SET {', '.join(fields)} WHERE id = ?", vals)
            return cur.rowcount > 0

    def update_lead_partner(
        self,
        lead_id: int,
        partner_name: str,
        commission_rub: float = 0.0,
        deal_amount_rub: float = 0.0,
        status: str | None = None,
    ) -> bool:
        if status is not None and status not in VALID_LEAD_STATUSES:
            raise ValueError(f"Недопустимый статус заявки: {status}")
        with self._connect() as conn:
            if status:
                cur = conn.execute(
                    "UPDATE leads SET partner_name = ?, commission_rub = ?, deal_amount_rub = ?, status = ? WHERE id = ?",
                    (partner_name, float(commission_rub), float(deal_amount_rub), status, int(lead_id)),
                )
            else:
                cur = conn.execute(
                    "UPDATE leads SET partner_name = ?, commission_rub = ?, deal_amount_rub = ? WHERE id = ?",
                    (partner_name, float(commission_rub), float(deal_amount_rub), int(lead_id)),
                )
            return cur.rowcount > 0

    def get_partner_summary(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    COALESCE(NULLIF(utm_source, ''), 'direct') AS utm_source,
                    COUNT(*) AS total_leads,
                    SUM(CASE WHEN status IN ('won', 'paid') THEN 1 ELSE 0 END) AS closed_deals,
                    COALESCE(SUM(deal_amount_rub), 0) AS total_deal_volume_rub,
                    COALESCE(SUM(commission_rub), 0) AS total_commission_rub
                FROM leads
                GROUP BY COALESCE(NULLIF(utm_source, ''), 'direct')
                ORDER BY total_commission_rub DESC, total_leads DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def stats(self) -> dict[str, int]:
        with self._connect() as conn:
            leads_cnt = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            calcs_cnt = conn.execute("SELECT COUNT(*) FROM calc_logs").fetchone()[0]
            uniq_users = conn.execute("SELECT COUNT(DISTINCT tg_user_id) FROM calc_logs").fetchone()[0]
            return {"leads": leads_cnt, "calcs": calcs_cnt, "unique_users": uniq_users}

    def export_leads_csv(self) -> bytes:
        rows = self.list_leads(limit=5000)
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")
        writer.writerow([
            "ID", "Дата", "TG_ID", "Username", "Компания", "ИНН", "Контакт",
            "Сумма", "Валюта", "Режим НДС", "Контур", "UTM_Source", "UTM_Campaign",
            "Партнёр", "Сумма сделки ₽", "Комиссия ₽", "Комментарий", "Статус"
        ])
        for r in rows:
            writer.writerow([
                csv_safe_cell(r.get("id")), csv_safe_cell(r.get("created_at")), csv_safe_cell(r.get("tg_user_id")),
                csv_safe_cell(r.get("tg_username")), csv_safe_cell(r.get("company_name")), csv_safe_cell(r.get("client_inn")),
                csv_safe_cell(r.get("contact")), csv_safe_cell(r.get("amount")), csv_safe_cell(r.get("currency")),
                csv_safe_cell(r.get("tax_mode")), csv_safe_cell(r.get("channel")),
                csv_safe_cell(r.get("utm_source")), csv_safe_cell(r.get("utm_campaign")),
                csv_safe_cell(r.get("partner_name")), csv_safe_cell(r.get("deal_amount_rub")),
                csv_safe_cell(r.get("commission_rub")), csv_safe_cell(r.get("comment")), csv_safe_cell(r.get("status")),
            ])
        # UTF-8 BOM для корректного открытия в Microsoft Excel
        return buf.getvalue().encode("utf-8-sig")


def get_storage(db_path: str = "data/ved_agent.db", supabase_url: str = "", supabase_service_role_key: str = ""):
    """Фабрика хранилища: Supabase Postgres (при наличии ключей) → иначе локальный SQLite."""
    if supabase_url and supabase_service_role_key:
        from core.supabase_storage import SupabaseStorage
        return SupabaseStorage(supabase_url, supabase_service_role_key)
    return Storage(db_path)
