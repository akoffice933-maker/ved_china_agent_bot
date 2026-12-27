"""Drop-in адаптер хранения данных в Supabase (PostgREST API через httpx — без тяжёлого supabase-py).

Полностью совместим с интерфейсом `core/storage.py`:
`add_lead`, `log_calc`, `list_leads`, `stats`, `export_leads_csv`
плюс методы `save_session` / `load_session` для stateless Vercel Serverless!
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from core.storage import VALID_LEAD_STATUSES, csv_safe_cell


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
        utm_source: str = "",
        utm_campaign: str = "",
        client_inn: str = "",
        partner_name: str = "",
        deal_amount_rub: float = 0.0,
        commission_rub: float = 0.0,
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
            "utm_source": utm_source or "",
            "utm_campaign": utm_campaign or "",
            "client_inn": client_inn or "",
            "partner_name": partner_name or "",
            "deal_amount_rub": float(deal_amount_rub or 0.0),
            "commission_rub": float(commission_rub or 0.0),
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

    def get_lead(self, lead_id: int) -> dict[str, Any] | None:
        with self._client() as cli:
            r = cli.get(
                f"{self.rest_url}/leads",
                headers=self._headers(),
                params={"select": "*", "id": f"eq.{int(lead_id)}", "limit": "1"},
            )
            r.raise_for_status()
            rows = r.json()
            return rows[0] if isinstance(rows, list) and rows else None

    def update_lead_status(self, lead_id: int, status: str) -> bool:
        if status not in VALID_LEAD_STATUSES:
            raise ValueError(f"Недопустимый статус заявки: {status}")
        with self._client() as cli:
            r = cli.patch(
                f"{self.rest_url}/leads",
                headers=self._headers(prefer="return=representation"),
                params={"id": f"eq.{int(lead_id)}"},
                json={"status": status},
            )
            r.raise_for_status()
            rows = r.json()
            return bool(isinstance(rows, list) and rows)

    def update_lead_details(
        self,
        lead_id: int,
        *,
        contact: str | None = None,
        company_name: str | None = None,
        client_inn: str | None = None,
    ) -> bool:
        patch: dict[str, Any] = {}
        if contact is not None and contact.strip():
            patch["contact"] = contact.strip()[:160]
        if company_name is not None and company_name.strip():
            patch["company_name"] = company_name.strip()[:160]
        if client_inn is not None and client_inn.strip():
            patch["client_inn"] = client_inn.strip()[:12]
        if not patch:
            return False
        with self._client() as cli:
            r = cli.patch(
                f"{self.rest_url}/leads",
                headers=self._headers(prefer="return=representation"),
                params={"id": f"eq.{int(lead_id)}"},
                json=patch,
            )
            r.raise_for_status()
            rows = r.json()
            return bool(isinstance(rows, list) and rows)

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
        body: dict[str, Any] = {
            "partner_name": partner_name,
            "commission_rub": round(float(commission_rub), 2),
            "deal_amount_rub": round(float(deal_amount_rub), 2),
        }
        if status:
            body["status"] = status
        with self._client() as cli:
            r = cli.patch(
                f"{self.rest_url}/leads",
                headers=self._headers(prefer="return=representation"),
                params={"id": f"eq.{int(lead_id)}"},
                json=body,
            )
            r.raise_for_status()
            rows = r.json()
            return bool(isinstance(rows, list) and rows)

    def get_partner_summary(self) -> list[dict[str, Any]]:
        with self._client() as cli:
            r = cli.get(
                f"{self.rest_url}/v_partner_summary",
                headers=self._headers(),
                params={"select": "*", "limit": "50"},
            )
            if r.status_code == 200:
                rows = r.json()
                return rows if isinstance(rows, list) else []
            return []

    def get_cached_cbr_rates(self, max_age_sec: int = 14400) -> dict[str, Any] | None:
        with self._client() as cli:
            r = cli.get(
                f"{self.rest_url}/cbr_rates_cache",
                headers=self._headers(),
                params={"select": "rate_date,cny,usd,eur,key_rate,updated_at", "id": "eq.1", "limit": "1"},
            )
            r.raise_for_status()
            rows = r.json()
            if not isinstance(rows, list) or not rows:
                return None
            row = rows[0]
            updated_raw = str(row.get("updated_at") or "")
            if updated_raw:
                try:
                    dt = datetime.fromisoformat(updated_raw.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    age = (datetime.now(timezone.utc) - dt).total_seconds()
                    if age > max_age_sec:
                        return None
                except ValueError:
                    return None
            return row

    def save_cached_cbr_rates(
        self,
        *,
        rate_date: str,
        cny: float,
        usd: float,
        eur: float,
        key_rate: float,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._client() as cli:
            r = cli.post(
                f"{self.rest_url}/cbr_rates_cache",
                headers=self._headers(prefer="resolution=merge-duplicates,return=minimal"),
                params={"on_conflict": "id"},
                json={
                    "id": 1,
                    "rate_date": rate_date,
                    "cny": round(cny, 6),
                    "usd": round(usd, 6),
                    "eur": round(eur, 6),
                    "key_rate": round(key_rate, 3),
                    "updated_at": now_iso,
                },
            )
            r.raise_for_status()

    def search_tnved(self, query: str, *, limit: int = 3) -> list[dict[str, Any]]:
        clean = re.sub(r"[^\w\sа-яА-ЯёЁ-]", " ", query or "").strip()
        if not clean:
            return []
        tokens = [t for t in clean.split() if len(t) >= 2][:6]
        if not tokens:
            return []
        with self._client() as cli:
            # 1. Полнотекстовый индекс PostgreSQL (russian tsvector)
            r = cli.get(
                f"{self.rest_url}/tnved_codes",
                headers=self._headers(),
                params={
                    "select": "code,title,duty_rate_raw,duty_pct,source",
                    "search_vec": f"plfts(russian).{' '.join(tokens)}",
                    "limit": str(limit),
                },
            )
            if r.status_code == 200:
                rows = r.json()
                if isinstance(rows, list) and rows:
                    return rows

            # 2. Fallback: поиск по подстроке токенов (работает для английских названий и кодов)
            or_clauses: list[str] = []
            for tok in tokens[:4]:
                safe_tok = tok.replace(",", "").replace("(", "").replace(")", "").replace("*", "")
                if not safe_tok:
                    continue
                if safe_tok.isdigit():
                    or_clauses.append(f"code.ilike.{safe_tok}*")
                else:
                    or_clauses.append(f"title.ilike.*{safe_tok}*")
            if not or_clauses:
                return []
            r2 = cli.get(
                f"{self.rest_url}/tnved_codes",
                headers=self._headers(),
                params={
                    "select": "code,title,duty_rate_raw,duty_pct,source",
                    "or": f"({','.join(or_clauses)})",
                    "limit": str(limit),
                },
            )
            if r2.status_code == 200:
                rows2 = r2.json()
                return rows2 if isinstance(rows2, list) else []
            return []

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
