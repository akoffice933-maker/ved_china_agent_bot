"""Автотесты SupabaseStorage (PostgREST mock), get_storage() фабрики и конфигурации Vercel."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.storage import Storage, get_storage
from core.supabase_storage import SupabaseStorage


def test_supabase_storage_postgrest_contract() -> None:
    calls: list[tuple[str, str, dict]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, str(req.url), dict(req.headers)))
        assert req.headers.get("apikey") == "sr-secret-key"
        assert req.headers.get("authorization") == "Bearer sr-secret-key"
        path = req.url.path
        if req.method == "POST" and path.endswith("/leads"):
            return httpx.Response(201, json=[{"id": 42}])
        if req.method == "GET" and path.endswith("/leads"):
            return httpx.Response(200, json=[{
                "id": 42, "created_at": "2026-12-23T10:00:00Z", "tg_user_id": 1001,
                "tg_username": "ivan", "company_name": "ООО Тест", "contact": "@ivan",
                "amount": 500000, "currency": "CNY", "tax_mode": "osno22",
                "channel": "link_calc", "comment": "ok", "status": "new",
            }])
        if req.method == "POST" and path.endswith("/calc_logs"):
            return httpx.Response(201)
        if req.method == "GET" and path.endswith("/v_bot_stats"):
            return httpx.Response(200, json=[{"leads_count": 7, "calcs_count": 25, "unique_users": 5}])
        if req.method == "POST" and path.endswith("/bot_sessions"):
            return httpx.Response(201)
        if req.method == "GET" and path.endswith("/bot_sessions"):
            return httpx.Response(200, json=[{"state_name": "LinkFSM:waiting_refine", "data_json": {"qty": 500}}])
        return httpx.Response(404)

    store = SupabaseStorage(
        "https://demo-proj.supabase.co",
        "sr-secret-key",
        transport=httpx.MockTransport(handler),
    )
    assert store.ping() is True
    assert store.add_lead(1001, "ivan", "@ivan", "ООО Тест", 500000, "CNY", "osno22", "link_calc", "ok") == 42
    store.log_calc(1001, "product_link", {"qty": 500})
    assert store.list_leads(limit=5)[0]["contact"] == "@ivan"
    assert store.stats() == {"leads": 7, "calcs": 25, "unique_users": 5}
    csv_bytes = store.export_leads_csv()
    assert csv_bytes.startswith(b"\xef\xbb\xbf") and b"@ivan" in csv_bytes

    store.save_session("1:2:3:0:default", "LinkFSM:waiting_refine", {"qty": 500})
    st_name, st_data = store.load_session("1:2:3:0:default")
    assert st_name == "LinkFSM:waiting_refine" and st_data == {"qty": 500}


def test_get_storage_factory_and_vercel_files(tmp_path: Path) -> None:
    local = get_storage(db_path=str(tmp_path / "test.db"))
    assert isinstance(local, Storage)

    remote = get_storage(
        supabase_url="https://demo.supabase.co",
        supabase_service_role_key="sr-key",
    )
    assert isinstance(remote, SupabaseStorage)

    vj = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert vj["version"] == 2
    assert any(r["source"] == "/webhook" for r in vj["rewrites"])
    assert any(r["source"] == "/mcp" for r in vj["rewrites"])
    sql = (ROOT / "supabase" / "migrations" / "001_init.sql").read_text(encoding="utf-8")
    assert "enable row level security" in sql.lower()
    assert "public.bot_sessions" in sql.lower()


def test_webhook_singleton_dispatcher_reusable() -> None:
    """Проверяет, что тёплый Vercel-контейнер не падает с RuntimeError: Router is already attached."""
    import importlib.util

    if importlib.util.find_spec("aiogram") is None:
        return

    from api import webhook

    webhook.reset_dispatcher_cache()
    dp1 = webhook._get_dispatcher()
    dp2 = webhook._get_dispatcher()
    assert dp1 is dp2

