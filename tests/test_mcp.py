"""Сквозные тесты MCP-обвязки (stdio subprocess, Streamable HTTP, клиенты, безопасность)."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.mcp_client import HttpMCPClient, MCPClientError, StdioMCPClient
from mcp_server.http_server import create_server


def test_stdio_mcp_full_handshake_and_all_primitives(tmp_path: Path) -> None:
    db_file = tmp_path / "mcp_test.db"
    env = os.environ.copy()
    env["DB_PATH"] = str(db_file)

    # Запускаем реальный subprocess stdio-сервера через StdioMCPClient
    cmd = [sys.executable, "-m", "mcp_server.stdio_server"]
    old_db = os.environ.get("DB_PATH")
    os.environ["DB_PATH"] = str(db_file)
    try:
        with StdioMCPClient(cmd, cwd=str(ROOT)) as cli:
            assert cli.request("ping") == {}

            tools = cli.list_tools()
            names = {t["name"] for t in tools}
            assert len(tools) == 16
            assert {
                "get_cbr_rates",
                "calculate_import_quote",
                "compare_payment_channels",
                "calculate_usn_breakeven",
                "recommend_payment_contour",
                "calculate_foreign_agent_vat_risk",
                "calculate_agent_margin",
                "generate_quote_docx",
                "generate_agent_report_docx",
                "search_ved_faq",
                "save_client_lead",
                "calculate_customs_fee_2026",
                "calculate_landed_cost_route",
                "compare_delivery_routes",
                "analyze_product_url",
                "analyze_product_image",
            } == names

            # 1) Расчёт 500k CNY — сверка с памяткой 2026 рубль-в-рубль (fx_rate фиксируем)
            q_res = cli.call_tool("calculate_import_quote", {
                "amount": 500_000, "currency": "CNY", "fx_rate": 12.3063,
                "tax_mode": "osno22", "channel": "agent_osno",
                "freight_rub": 400_000, "duty_pct": 10.0, "customs_fee_rub": 21_000,
                "agent_fee_pct": 2.5, "fx_spread_pct": 1.0,
            })
            assert q_res["isError"] is False
            sc = q_res["structuredContent"]
            assert round(sc["cash_out_rub"]) == 9_066_407
            assert round(sc["net_cost_rub"]) == 7_446_364
            assert sc["need_unk"] is True

            # 2) Сравнение 4 каналов
            cmp_res = cli.call_tool("compare_payment_channels", {
                "amount": 500_000, "currency": "CNY", "fx_rate": 12.3063,
                "tax_mode": "osno22", "freight_rub": 400_000, "duty_pct": 10.0, "customs_fee_rub": 21_000,
            })
            ranked = cmp_res["structuredContent"]["ranked_channels"]
            assert len(ranked) == 4
            assert ranked[0]["channel"] == "bank_a"  # самый выгодный для ОСНО

            # 3) УСН 5%/7% vs 22%
            be_res = cli.call_tool("calculate_usn_breakeven", {
                "revenue_gross_rub": 50_000_000, "vatable_costs_gross_rub": 20_000_000,
                "sales_type": "b2c", "usn_tax_object": "dr15",
            })
            assert be_res["structuredContent"]["recommended_rate"] == "5%"

            # 4) Подбор контура (санкционный HOLD)
            cnt_res = cli.call_tool("recommend_payment_contour", {
                "tnved_group": "sanct", "china_bank": "big4",
            })
            assert cnt_res["structuredContent"]["contour_code"] == "manual"

            # 5) Риск агента-нерезидента 148/161
            risk_res = cli.call_tool("calculate_foreign_agent_vat_risk", {"fee_rub": 155_367})
            assert round(risk_res["structuredContent"]["vat_22_122_inside"]) == 28_017

            # 6) Маржа агента
            mg_res = cli.call_tool("calculate_agent_margin", {
                "amount": 500_000, "fx_rate": 12.3063, "agent_on_osno": True,
            })
            assert round(mg_res["structuredContent"]["client_agent_vat_rub"]) == 34_181

            # 7) Генерация КП и Отчёта агента (.docx) + защита имени файла от path traversal
            kp_res = cli.call_tool("generate_quote_docx", {
                "amount": 500_000, "currency": "CNY", "fx_rate": 12.3063,
                "tax_mode": "osno22", "freight_rub": 400_000, "customs_fee_rub": 21_000,
                "client_name": "ООО MCP Тест", "include_base64": False,
            })
            kp_path = Path(kp_res["structuredContent"]["file_path"])
            assert kp_path.exists() and kp_path.read_bytes()[:2] == b"PK"

            rep_res = cli.call_tool("generate_agent_report_docx", {
                "amount": 500_000, "currency": "CNY", "fx_rate": 12.3063,
                "invoice_no": "../../evil/INV-77",
            })
            rep_path = Path(rep_res["structuredContent"]["file_path"])
            assert rep_path.exists() and rep_path.parent.name == "mcp_docs"

            # 8) FAQ поиск
            faq_res = cli.call_tool("search_ved_faq", {"query": "A7A5"})
            assert faq_res["structuredContent"]["matched"] is True

            # 9) Лид в SQLite
            lead_res = cli.call_tool("save_client_lead", {
                "contact": "@mcp_tester", "company_name": "ООО МСП", "amount": 500_000,
            })
            assert lead_res["structuredContent"]["lead_id"] == 1
            assert db_file.exists()

            # 9b) Таможенные сборы ПП РФ № 1638 и сравнение 5 маршрутов 2026
            fee_res = cli.call_tool("calculate_customs_fee_2026", {"customs_value_rub": 2_500_000, "is_radioelectronics": True})
            assert fee_res["structuredContent"]["fee_rub"] == 73_860.0

            lc_res = cli.call_tool("calculate_landed_cost_route", {
                "amount_cny": 500_000, "route": "direct_rail", "tax_mode": "osno22",
                "cny_rate": 12.3063, "usd_rate": 82.7624,
            })
            assert lc_res["isError"] is False
            assert lc_res["structuredContent"]["customs_fee_rub"] == 49_240.0

            cmp_r = cli.call_tool("compare_delivery_routes", {
                "profile_code": "fcl_40hq", "tax_mode": "osno22",
                "cny_rate": 12.3063, "usd_rate": 82.7624,
            })
            assert len(cmp_r["structuredContent"]["routes"]) == 5

            # 9c) Анализ ссылки на товар (офлайн html_override -> без внешних сетевых зависимостей)
            url_res = cli.call_tool("analyze_product_url", {
                "url": "https://www.alibaba.com/product-detail/pump_99.html",
                "html_override": "<html><head><title>Industrial Water Pump CNC</title><meta property='product:price:amount' content='85'><meta property='product:price:currency' content='USD'><meta name='description' content='Weight 12 kg, MOQ 10 pcs'></head><body></body></html>",
                "cny_rate": 12.3063, "usd_rate": 82.7624,
            })
            assert url_res["isError"] is False
            sc_u = url_res["structuredContent"]
            assert sc_u["product"]["category_code"] == "machinery"
            assert len(sc_u["routes"]) == 5
            assert len(sc_u["action_steps"]) == 7

            # 9d) Анализ скриншота товара (офлайн vision_json)
            img_res = cli.call_tool("analyze_product_image", {
                "vision_json": '{"title_ru":"Беспроводные наушники TWS","marketplace":"1688","unit_price":38,"currency":"CNY","moq":500,"unit_weight_kg":0.22,"has_battery_or_liquid":true}',
                "tax_mode": "osno22",
                "cny_rate": 12.3063, "usd_rate": 82.7624,
            })
            assert img_res["isError"] is False
            sc_i = img_res["structuredContent"]
            assert sc_i["product"]["has_dg_risk"] is True
            assert sc_i["recommended_route"] != "air_svo"
            assert sc_i["routes"][0]["customs_fee_rub"] == 73_860.0

            # 10) Ресурсы
            resources = cli.list_resources()
            assert len(resources) == 8
            r_log = cli.read_resource("ved://logistics/customs_2026")
            assert json.loads(r_log["contents"][0]["text"])["cz_code_price_gross_rub"] == 0.61
            r_rules = cli.read_resource("ved://rules/2026")
            assert json.loads(r_rules["contents"][0]["text"])["regulations"]["vat_base_2026"] == 0.22
            r_clause = cli.read_resource("ved://clauses/agency_rf")
            assert "1008 ГК РФ" in r_clause["contents"][0]["text"]

            # 11) Промпты
            prompts = cli.list_prompts()
            assert len(prompts) == 3
            p_deal = cli.get_prompt("analyze_import_deal", {"amount": "500000", "currency": "CNY", "tax_mode": "osno22"})
            assert "compare_payment_channels" in p_deal["messages"][0]["content"]["text"]

            # 12) Ошибки протокола / валидации
            try:
                cli.call_tool("nonexistent_tool", {})
                raise AssertionError("Expected JSON-RPC error")
            except MCPClientError as exc:
                assert "-32602" in str(exc)

            bad = cli.call_tool("calculate_import_quote", {"amount": -10, "tax_mode": "osno22"})
            assert bad["isError"] is True
    finally:
        if old_db is None:
            os.environ.pop("DB_PATH", None)
        else:
            os.environ["DB_PATH"] = old_db
        # Уборка тестовых .docx
        for created in (locals().get("kp_path"), locals().get("rep_path")):
            if isinstance(created, Path) and created.exists():
                created.unlink()


def test_http_streamable_mcp_server_auth_and_session() -> None:
    token = "test-secret-token-2026"  # noqa: S105
    srv = create_server(host="127.0.0.1", port=0, auth_token=token)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # /health доступен без токена
        h = httpx.get(f"{base}/health", timeout=5.0)
        assert h.status_code == 200 and h.json()["status"] == "ok"

        # Без токена -> 401
        unauth = httpx.post(f"{base}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, timeout=5.0)
        assert unauth.status_code == 401

        # Чужой Origin -> 403
        bad_origin = httpx.post(
            f"{base}/mcp",
            headers={"Authorization": f"Bearer {token}", "Origin": "https://evil.example.com"},
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            timeout=5.0,
        )
        assert bad_origin.status_code == 403

        # Валидный HttpMCPClient flow
        async def _run() -> None:
            cli = HttpMCPClient(f"{base}/mcp", auth_token=token)
            init = await cli.initialize()
            assert init["protocolVersion"] == "2025-03-26"
            assert cli.session_id is not None
            tools = await cli.list_tools()
            assert len(tools) == 16
            r = await cli.call_tool("calculate_usn_breakeven", {
                "revenue_gross_rub": 50_000_000, "vatable_costs_gross_rub": 20_000_000,
            })
            assert r["structuredContent"]["recommended_rate"] == "5%"
            await cli.close()
            assert cli.session_id is None

        asyncio.run(_run())

        # SSE-ответ по Accept: text/event-stream
        sse = httpx.post(
            f"{base}/mcp",
            headers={"Authorization": f"Bearer {token}", "Accept": "text/event-stream"},
            json={"jsonrpc": "2.0", "id": 99, "method": "ping"},
            timeout=5.0,
        )
        assert sse.status_code == 200
        assert "text/event-stream" in sse.headers["content-type"]
        assert "event: message" in sse.text
    finally:
        srv.shutdown()
        srv.server_close()
