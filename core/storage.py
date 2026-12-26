"""SQLite хранилище заявок (лидов) клиентов и журнала расчётов."""
from __future__ import annotations

import csv
import io
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


VALID_LEAD_STATUSES: tuple[str, ...] = ("new", "in_progress", "won", "lost")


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
                    status TEXT NOT NULL DEFAULT 'new'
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
    ) -> int:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO leads (
                    created_at, tg_user_id, tg_username, company_name,
                    contact, amount, currency, tax_mode, channel, comment
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, tg_user_id, tg_username or "", company_name, contact,
                 amount, currency, tax_mode, channel, comment),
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
            "ID", "Дата", "TG_ID", "Username", "Компания", "Контакт",
            "Сумма", "Валюта", "Режим НДС", "Контур", "Комментарий", "Статус"
        ])
        for r in rows:
            writer.writerow([
                csv_safe_cell(r["id"]), csv_safe_cell(r["created_at"]), csv_safe_cell(r["tg_user_id"]),
                csv_safe_cell(r["tg_username"]), csv_safe_cell(r["company_name"]), csv_safe_cell(r["contact"]),
                csv_safe_cell(r["amount"]), csv_safe_cell(r["currency"]), csv_safe_cell(r["tax_mode"]),
                csv_safe_cell(r["channel"]), csv_safe_cell(r["comment"]), csv_safe_cell(r["status"]),
            ])
        # UTF-8 BOM для корректного открытия в Microsoft Excel
        return buf.getvalue().encode("utf-8-sig")


def get_storage(db_path: str = "data/ved_agent.db", supabase_url: str = "", supabase_service_role_key: str = ""):
    """Фабрика хранилища: Supabase Postgres (при наличии ключей) → иначе локальный SQLite."""
    if supabase_url and supabase_service_role_key:
        from core.supabase_storage import SupabaseStorage
        return SupabaseStorage(supabase_url, supabase_service_role_key)
    return Storage(db_path)
