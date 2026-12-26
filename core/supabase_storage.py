"""Drop-in адаптер хранения данных в Supabase (PostgREST API через httpx — без тяжёлого supabase-py).

Полностью совместим с интерфейсом `core/storage.py`:
`add_lead`, `log_calc`, `list_leads`, `stats`, `export_leads_csv`
плюс методы `save_session` / `load_session` для stateless Vercel Serverless!
"""
from __future__ import annotations

import csv
import io
import json
from typing import Any

import httpx

from core.storage import csv_safe_cell


class SupabaseStorage:
    def __init__(
        self,
        supabase_url: str,
        service_role_key: str,
        *,
        timeout_sec: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = supabase_url.rstrip("/")
        self.rest_url = f"{self.base_url}/rest/v1"
        self.service_role_key = service_role_key.strip()
        self.timeout_sec = timeout_sec
        self.transport = transport
        self.db_path = f"supabase://{self.base_url}"

    def _headers(self, *, prefer: str | None = None) -> dict[str, str]:
        h = {
            "apikey": self.service_role_key,
            "Authorization": f"Bearer {self.service_role_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if prefer:
            h["Prefer"] = prefer
        return h

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self.timeout_sec, transport=self.transport)

    def ping(self) -> bool:
        try:
            with self._client() as cli:
                r = cli.get(
                    f"{self.rest_url}/leads",
                    headers=self._headers(),
                    params={"select": "id", "limit": "1"},
                )
                return r.status_code == 200
        except Exception:
            return False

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
        payload: dict[str, Any] = {
            "tg_user_id": tg_user_id,
            "tg_username": tg_username or "",
            "company_name": company_name,
            "contact": contact,
            "amount": amount,
            "currency": currency,
            "tax_mode": tax_mode,
            "channel": channel,
            "comment": comment,
            "status": "new",
        }
        with self._client() as cli:
            r = cli.post(
                f"{self.rest_url}/leads",
                headers=self._headers(prefer="return=representation"),
                json=payload,
            )
            r.raise_for_status()
            rows = r.json()
            if isinstance(rows, list) and rows:
                return int(rows[0]["id"])
            return 0

    def log_calc(self, tg_user_id: int, kind: str, payload: dict[str, Any]) -> None:
        safe_payload = json.loads(json.dumps(payload, ensure_ascii=False, default=str))
        with self._client() as cli:
            r = cli.post(
                f"{self.rest_url}/calc_logs",
                headers=self._headers(prefer="return=minimal"),
                json={"tg_user_id": tg_user_id, "kind": kind, "payload_json": safe_payload},
            )
            r.raise_for_status()

    def list_leads(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._client() as cli:
            r = cli.get(
                f"{self.rest_url}/leads",
                headers=self._headers(),
                params={"select": "*", "order": "id.desc", "limit": str(limit)},
            )
            r.raise_for_status()
            rows = r.json()
            return rows if isinstance(rows, list) else []

    def stats(self) -> dict[str, int]:
        with self._client() as cli:
            r = cli.get(
                f"{self.rest_url}/v_bot_stats",
                headers=self._headers(),
                params={"select": "*", "limit": "1"},
            )
            if r.status_code == 200:
                rows = r.json()
                if isinstance(rows, list) and rows:
                    row = rows[0]
                    return {
                        "leads": int(row.get("leads_count") or 0),
                        "calcs": int(row.get("calcs_count") or 0),
                        "unique_users": int(row.get("unique_users") or 0),
                    }
            # Fallback через count=exact
            leads_r = cli.head(f"{self.rest_url}/leads", headers=self._headers(prefer="count=exact"))
            calcs_r = cli.head(f"{self.rest_url}/calc_logs", headers=self._headers(prefer="count=exact"))

            def _parse_total(hdr: str) -> int:
                if "/" in hdr:
                    tail = hdr.rsplit("/", 1)[-1]
                    return int(tail) if tail.isdigit() else 0
                return 0

            return {
                "leads": _parse_total(leads_r.headers.get("content-range", "")),
                "calcs": _parse_total(calcs_r.headers.get("content-range", "")),
                "unique_users": 0,
            }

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
                csv_safe_cell(r.get("id")), csv_safe_cell(r.get("created_at")), csv_safe_cell(r.get("tg_user_id")),
                csv_safe_cell(r.get("tg_username")), csv_safe_cell(r.get("company_name")), csv_safe_cell(r.get("contact")),
                csv_safe_cell(r.get("amount")), csv_safe_cell(r.get("currency")), csv_safe_cell(r.get("tax_mode")),
                csv_safe_cell(r.get("channel")), csv_safe_cell(r.get("comment")), csv_safe_cell(r.get("status")),
            ])
        return buf.getvalue().encode("utf-8-sig")

    # Персистентные сессии для Vercel Serverless (aiogram FSM state)
    def save_session(self, session_key: str, state_name: str | None, data: dict[str, Any]) -> None:
        safe_data = json.loads(json.dumps(data, ensure_ascii=False, default=str))
        with self._client() as cli:
            r = cli.post(
                f"{self.rest_url}/bot_sessions",
                headers=self._headers(prefer="resolution=merge-duplicates,return=minimal"),
                params={"on_conflict": "session_key"},
                json={"session_key": session_key, "state_name": state_name, "data_json": safe_data},
            )
            r.raise_for_status()

    def load_session(self, session_key: str) -> tuple[str | None, dict[str, Any]]:
        with self._client() as cli:
            r = cli.get(
                f"{self.rest_url}/bot_sessions",
                headers=self._headers(),
                params={"select": "state_name,data_json", "session_key": f"eq.{session_key}", "limit": "1"},
            )
            r.raise_for_status()
            rows = r.json()
            if isinstance(rows, list) and rows:
                return rows[0].get("state_name"), dict(rows[0].get("data_json") or {})
            return None, {}
