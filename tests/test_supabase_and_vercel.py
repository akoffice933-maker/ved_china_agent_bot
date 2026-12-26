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
        if req.method == "PATCH" and path.endswith("/leads"):
            return httpx.Response(200, json=[{"id": 42, "status": "in_progress"}])
        if req.method == "POST" and path.endswith("/calc_logs"):
            return httpx.Response(201)
        if req.method == "GET" and path.endswith("/v_bot_stats"):
            return httpx.Response(200, json=[{"leads_count": 7, "calcs_count": 25, "unique_users": 5}])
        if req.method == "POST" and path.endswith("/bot_sessions"):
            return httpx.Response(201)
        if req.method == "GET" and path.endswith("/bot_sessions"):
            return httpx.Response(200, json=[{"state_name": "LinkFSM:waiting_refine", "data_json": {"qty": 500}}])
        if req.method == "POST" and path.endswith("/cbr_rates_cache"):
            return httpx.Response(201)
        if req.method == "GET" and path.endswith("/cbr_rates_cache"):
            return httpx.Response(200, json=[{
                "rate_date": "23.12.2026", "cny": 12.3063, "usd": 82.7624, "eur": 88.6137,
                "key_rate": 14.0, "updated_at": "2099-01-01T00:00:00+00:00",
            }])
        if req.method == "GET" and path.endswith("/tnved_codes"):
            return httpx.Response(200, json=[{
                "code": "8518309500", "title": "Наушники TWS Bluetooth",
                "duty_rate_raw": "0%", "duty_pct": 0.0, "source": "ЕТТ ЕАЭС 2026",
            }])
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
    assert store.get_lead(42)["id"] == 42
    assert store.update_lead_status(42, "in_progress") is True
    assert store.stats() == {"leads": 7, "calcs": 25, "unique_users": 5}
    csv_bytes = store.export_leads_csv()
    assert csv_bytes.startswith(b"\xef\xbb\xbf") and b"@ivan" in csv_bytes

    store.save_session("1:2:3:0:default", "LinkFSM:waiting_refine", {"qty": 500})
    st_name, st_data = store.load_session("1:2:3:0:default")
    assert st_name == "LinkFSM:waiting_refine" and st_data == {"qty": 500}

    store.save_cached_cbr_rates(rate_date="23.12.2026", cny=12.3063, usd=82.7624, eur=88.6137, key_rate=14.0)
    cached_cbr = store.get_cached_cbr_rates()
    assert cached_cbr is not None and float(cached_cbr["cny"]) == 12.3063

    tnved_hits = store.search_tnved("наушники TWS", limit=3)
    assert len(tnved_hits) == 1 and tnved_hits[0]["code"] == "8518309500"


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


def test_sqlite_lead_status_and_bot_commands(tmp_path: Path) -> None:
    store = Storage(str(tmp_path / "crm.db"))
    lid = store.add_lead(123, "boss", "+79990001122", "ООО Альфа", 300000, "CNY", "osno22", "calc", "test")
    assert store.get_lead(lid)["status"] == "new"
    assert store.update_lead_status(lid, "won") is True
    assert store.get_lead(lid)["status"] == "won"

    from api.set_webhook import BOT_COMMANDS

    cmds = {c["command"] for c in BOT_COMMANDS}
    assert {"start", "link", "calc", "logistics", "contour", "rates", "help", "cancel"}.issubset(cmds)


def test_custom_logistics_parser() -> None:
    import importlib.util

    if importlib.util.find_spec("aiogram") is None:
        return

    from handlers.logistics_flow import parse_custom_logistics_text

    p1 = parse_custom_logistics_text("300000 cny, 800 кг, 4 м3, 500 шт, пошлина 5%, электроника")
    assert p1 is not None
    assert p1["amount"] == 300000.0 and p1["currency"] == "CNY"
    assert p1["weight_kg"] == 800.0 and p1["volume_m3"] == 4.0 and p1["units"] == 500
    assert p1["duty_pct"] == 5.0 and p1["is_radioelectronics"] is True and p1["requires_cz"] is True
    assert p1["tax_mode"] == "osno22"

    p2 = parse_custom_logistics_text("50k usd, 2.5 т, усн")
    assert p2 is not None
    assert p2["amount"] == 50000.0 and p2["currency"] == "USD"
    assert p2["weight_kg"] == 2500.0 and p2["tax_mode"] == "usn_exempt"

    assert parse_custom_logistics_text("привет без цифр") is None


def test_web_api_handlers_and_telegram_init_data_hmac() -> None:
    import hashlib
    import hmac
    import time
    from urllib.parse import urlencode

    from api import web

    # 1. Verify official Telegram Mini App HMAC-SHA256 signature verification
    bot_token = "123456:TEST_TOKEN_SECRET"
    auth_date = str(int(time.time()))
    user_json = json.dumps({"id": 777, "username": "miniapp_user", "first_name": "Alex"})
    pairs = {"auth_date": auth_date, "query_id": "AAE123", "user": user_json}
    data_check_string = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    good_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()

    valid_init = urlencode({**pairs, "hash": good_hash})
    verified = web.verify_telegram_init_data(valid_init, bot_token)
    assert verified is not None and verified["user"]["id"] == 777

    tampered_init = urlencode({**pairs, "hash": "0" * 64})
    assert web.verify_telegram_init_data(tampered_init, bot_token) is None

    # 2. Verify web API calculators
    q = web._handle_quote({"amount": 500000, "currency": "CNY", "tax_mode": "osno22", "freight_rub": 400000, "duty_pct": 10})
    assert q["ok"] is True and len(q["comparison"]) >= 3 and q["result"]["need_unk"] is True

    lg = web._handle_logistics({"amount": 200000, "currency": "CNY", "weight_kg": 500, "is_radioelectronics": True})
    assert lg["ok"] is True and len(lg["routes"]) == 5
    assert all(r["customs_fee_rub"] == 73860.0 for r in lg["routes"])

    be = web._handle_breakeven({"revenue_gross_rub": 60000000, "vatable_costs_gross_rub": 38000000, "sales_type": "b2c"})
    assert be["ok"] is True and len(be["curve"]) > 10

    cnt = web._handle_contour({"tnved_group": "clean", "china_bank": "big4", "tax_mode": "osno22"})
    assert cnt["ok"] is True and cnt["recommendation"]["contour_code"] == "agent_osno"


def test_partner_crm_utm_inn_and_commissions(tmp_path) -> None:
    from core.storage import Storage

    st = Storage(str(tmp_path / "partner_test.db"))
    lid = st.add_lead(
        tg_user_id=1001,
        tg_username="importer",
        contact="+79990001122",
        company_name="ООО ТестИмпорт",
        amount=500000,
        currency="CNY",
        tax_mode="osno22",
        channel="web_site",
        utm_source="tg_sellers",
        utm_campaign="dec2026",
        client_inn="7701234567",
    )
    assert lid > 0
    assert st.update_lead_partner(lid, "PartnerPay1", 24600.0, 6150000.0, status="paid") is True
    lead = st.get_lead(lid)
    assert lead is not None
    assert lead["utm_source"] == "tg_sellers"
    assert lead["client_inn"] == "7701234567"
    assert lead["partner_name"] == "PartnerPay1"
    assert lead["commission_rub"] == 24600.0
    assert lead["status"] == "paid"

    summary = st.get_partner_summary()
    assert len(summary) == 1 and summary[0]["utm_source"] == "tg_sellers"
    assert summary[0]["closed_deals"] == 1 and summary[0]["total_commission_rub"] == 24600.0

    csv_text = st.export_leads_csv().decode("utf-8-sig")
    assert "UTM_Source" in csv_text and "7701234567" in csv_text and "PartnerPay1" in csv_text


def test_deeplink_utm_quote_bridge_and_fixation_card() -> None:
    from core.crm_cards import format_partner_fixation_card_html
    from core.deeplink import build_quote_deeplink_payload, parse_start_payload

    # 1. UTM deep links
    p_utm = parse_start_payload("utm_tg_sellers")
    assert p_utm.kind == "utm" and p_utm.utm_source == "tg_sellers"

    p_cmp = parse_start_payload("u_yandex__ved2026")
    assert p_cmp.kind == "utm" and p_cmp.utm_source == "yandex" and p_cmp.utm_campaign == "ved2026"

    # 2. Website-to-Bot Quote Bridge roundtrip
    payload = build_quote_deeplink_payload(
        currency="CNY", amount=500000, tax_mode="osno22", duty_pct=10, freight_rub=400000, utm_source="tg_sellers"
    )
    assert len(payload) <= 64 and payload.startswith("q_CNY_500000_o22_10_400")
    p_q = parse_start_payload(payload)
    assert p_q.kind == "quote"
    assert p_q.currency == "CNY" and p_q.amount == 500000.0 and p_q.tax_mode == "osno22"
    assert p_q.duty_pct == 10.0 and p_q.freight_rub == 400000.0 and p_q.utm_source == "tg_sellers"

    # 3. Partner INN Fixation Card (HTML-escaped)
    card = format_partner_fixation_card_html({
        "id": 42,
        "company_name": "ООО <Импорт>",
        "client_inn": "7701234567",
        "contact": "+79990001122",
        "tg_username": "client_boss",
        "amount": 500000,
        "currency": "CNY",
        "tax_mode": "osno22",
        "utm_source": "tg_sellers",
        "comment": "ICBC банк",
    })
    assert "Lead #42" in card and "7701234567" in card and "&lt;Импорт&gt;" in card and "24 рабочих часа" in card





