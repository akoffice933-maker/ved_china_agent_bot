"""Регрессионные security- и логические тесты по итогам аудита GitHub-инструментами."""
from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.advisor import try_quick_calc_offline
from core.cbr_rates import _parse_cbr_xml, get_fallback_rates
from core.product_parser import UnsafeURLError, _fetch_via_apify_1688, validate_public_url
from core.storage import Storage, csv_safe_cell
from core.supabase_fsm import SupabaseFSMStorage
from core.supabase_storage import SupabaseStorage


def _load_api_module(name: str):
    spec = importlib.util.spec_from_file_location(f"api_{name}_sec", ROOT / "api" / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_csv_formula_injection_sanitization(tmp_path: Path) -> None:
    assert csv_safe_cell("=HYPERLINK(\"http://evil\",\"click\")").startswith("'")
    assert csv_safe_cell("+cmd|' /C calc'!A0").startswith("'")
    assert csv_safe_cell("-2+3").startswith("'")
    assert csv_safe_cell("@SUM(A1:A5)").startswith("'")
    assert csv_safe_cell("ООО Вектор") == "ООО Вектор"
    assert csv_safe_cell(500000) == 500000

    st = Storage(str(tmp_path / "sec.db"))
    st.add_lead(1, "user", "@evil_user", "=CMD|calc", 100000, "CNY", "osno22", "agent_osno", "+1+1")
    csv_text = st.export_leads_csv().decode("utf-8-sig")
    assert "'=CMD|calc" in csv_text
    assert "'@evil_user" in csv_text
    assert "'+1+1" in csv_text


def test_cbr_xml_blocks_xxe_doctype_and_parses_valid() -> None:
    xxe_payload = b"""<?xml version="1.0"?>
    <!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
    <ValCurs Date="23.12.2026"><Valute><CharCode>CNY</CharCode><Nominal>1</Nominal><Value>&xxe;</Value></Valute></ValCurs>
    """
    with pytest.raises(ValueError):
        _parse_cbr_xml(xxe_payload)

    valid_xml = b"""<?xml version="1.0" encoding="utf-8"?>
    <ValCurs Date="23.12.2026">
      <Valute><CharCode>CNY</CharCode><Nominal>1</Nominal><Value>12,3063</Value></Valute>
      <Valute><CharCode>USD</CharCode><Nominal>1</Nominal><Value>82,7624</Value></Valute>
      <Valute><CharCode>EUR</CharCode><Nominal>1</Nominal><Value>88,6137</Value></Valute>
    </ValCurs>"""
    snap = _parse_cbr_xml(valid_xml)
    assert snap.cny == 12.3063
    assert snap.usd == 82.7624
    assert snap.eur == 88.6137


def test_advisor_preserves_russian_decimal_commas_and_escapes_lt() -> None:
    rates = get_fallback_rates()
    out = try_quick_calc_offline("100000 cny осн", rates)
    assert out is not None
    assert "1,0%" in out
    assert "2,5%" in out
    assert "(усл. 10%, без доставки)" in out
    assert "&lt; 3 млн ₽" in out
    assert "< 3 млн" not in out


def test_ssrf_and_apify_actor_injection_blocked() -> None:
    with pytest.raises(UnsafeURLError):
        asyncio.run(validate_public_url("http://169.254.169.254/latest/meta-data/"))
    with pytest.raises(UnsafeURLError):
        asyncio.run(validate_public_url("http://metadata.internal/secret"))

    # Path traversal в имени актора Apify должен отвергаться до сетевого вызова
    res = asyncio.run(_fetch_via_apify_1688(
        "https://detail.1688.com/offer/712345678901.html",
        apify_token="dummy-value",  # noqa: S106
        actor="../../users/me",
        timeout_sec=1.0,
    ))
    assert res is None


def test_vercel_mcp_fail_closed_and_webhook_host_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    mcp_mod = _load_api_module("mcp")
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("MCP_ALLOW_UNAUTHENTICATED", raising=False)
    err = mcp_mod._check_mcp_auth("")
    assert err is not None and err[0] == 503

    monkeypatch.setenv("MCP_AUTH_TOKEN", "super-secret-token")
    assert mcp_mod._check_mcp_auth("Bearer wrong") == (401, "Unauthorized")
    assert mcp_mod._check_mcp_auth("Bearer super-secret-token") is None

    sw_mod = _load_api_module("set_webhook")
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.delenv("VERCEL_PROJECT_PRODUCTION_URL", raising=False)
    monkeypatch.delenv("VERCEL_URL", raising=False)
    with pytest.raises(ValueError):
        sw_mod.resolve_webhook_url("evil.com/inject@victim")
    assert sw_mod.resolve_webhook_url("my-bot.vercel.app") == "https://my-bot.vercel.app/webhook"

    monkeypatch.setenv("PUBLIC_BASE_URL", "https://prod.example.com")
    assert sw_mod.resolve_webhook_url("spoofed.attacker.com") == "https://prod.example.com/webhook"


def test_supabase_migration_security_invoker_and_html_escape() -> None:
    sql = (ROOT / "supabase" / "migrations" / "001_init.sql").read_text(encoding="utf-8").lower()
    assert "with (security_invoker = on)" in sql
    assert "revoke all on public.v_bot_stats from public, anon, authenticated" in sql

    common_src = (ROOT / "handlers" / "common.py").read_text(encoding="utf-8")
    assert "html_lib.escape(" in common_src
    link_src = (ROOT / "handlers" / "link_flow.py").read_text(encoding="utf-8")
    assert "user_id=cb.from_user.id" in link_src


def test_async_supabase_fsm_storage_nonblocking_upsert() -> None:
    seen: list[tuple[str, str, bytes]] = []

    async def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, str(req.url), req.content))
        if req.method == "POST":
            return httpx.Response(201)
        return httpx.Response(200, json=[{"state_name": "LinkFSM:waiting_url", "data_json": {"qty": 250}}])

    store = SupabaseStorage("https://demo.supabase.co", "sr-key")
    # Тестируем внутренние async-методы напрямую (без необходимости установленного aiogram в песочнице)
    fsm = object.__new__(SupabaseFSMStorage)
    fsm._store = store
    fsm._async_transport = httpx.MockTransport(handler)

    asyncio.run(fsm._upsert_async("1:2:3:0:default", {"state_name": "LinkFSM:waiting_url"}))
    st, data = asyncio.run(fsm._load_async("1:2:3:0:default"))
    assert st == "LinkFSM:waiting_url"
    assert data == {"qty": 250}
    assert seen[0][0] == "POST" and b"waiting_url" in seen[0][2]
