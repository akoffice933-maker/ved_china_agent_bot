"""Опциональная обёртка под официальный Python SDK `mcp` (FastMCP).

Использует тот же реестр `mcp_server/registry.py` — ноль дублирования логики.
Установка (опционально):
    pip install "mcp[cli]"
Запуск инспектора:
    mcp dev mcp_server/fastmcp_server.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from mcp.server.fastmcp import FastMCP  # type: ignore
except ImportError as exc:
    raise SystemExit(
        "Официальный пакет `mcp` не установлен. Установите `pip install \"mcp[cli]\"` "
        "либо используйте встроенный zero-dependency сервер:\n"
        "  python3 -m mcp_server.stdio_server\n"
        "  python3 -m mcp_server.http_server --port 8765"
    ) from exc

from mcp_server import SERVER_NAME
from mcp_server.registry import call_mcp_tool, get_mcp_prompt, read_mcp_resource

mcp = FastMCP(SERVER_NAME)


def _text(res: dict) -> str:
    return "\n".join(c.get("text", "") for c in res.get("content", []))


@mcp.tool()
async def get_cbr_rates(force_refresh: bool = False) -> str:
    """Актуальные официальные курсы ЦБ РФ (CNY, USD, EUR) и ключевая ставка."""
    return _text(await call_mcp_tool("get_cbr_rates", {"force_refresh": force_refresh}))


@mcp.tool()
async def calculate_import_quote(
    amount: float,
    tax_mode: str = "osno22",
    currency: str = "CNY",
    channel: str | None = None,
    freight_rub: float = 0.0,
    duty_pct: float = 10.0,
    customs_fee_rub: float = 0.0,
    agent_fee_pct: float = 2.5,
    fx_spread_pct: float = 1.0,
) -> str:
    """Расчёт партии импорта ООО РФ → Китай (НДС 22%/10%/УСН/ст. 150, ст. 40, УНК)."""
    args = {
        "amount": amount,
        "tax_mode": tax_mode,
        "currency": currency,
        "freight_rub": freight_rub,
        "duty_pct": duty_pct,
        "customs_fee_rub": customs_fee_rub,
        "agent_fee_pct": agent_fee_pct,
        "fx_spread_pct": fx_spread_pct,
    }
    if channel:
        args["channel"] = channel
    return _text(await call_mcp_tool("calculate_import_quote", args))


@mcp.tool()
async def compare_payment_channels(
    amount: float,
    currency: str = "CNY",
    tax_mode: str = "osno22",
    freight_rub: float = 0.0,
    duty_pct: float = 10.0,
    customs_fee_rub: float = 0.0,
) -> str:
    """Сравнить 4 официальных канала (А / Б-ОСНО / Б-УСН / В-ФЗ282) по чистой себестоимости."""
    return _text(await call_mcp_tool("compare_payment_channels", {
        "amount": amount, "currency": currency, "tax_mode": tax_mode,
        "freight_rub": freight_rub, "duty_pct": duty_pct, "customs_fee_rub": customs_fee_rub,
    }))


@mcp.tool()
async def calculate_usn_breakeven(
    revenue_gross_rub: float,
    vatable_costs_gross_rub: float,
    sales_type: str = "b2c",
    usn_tax_object: str = "dr15",
) -> str:
    """Сравнить УСН 5% / 7% (без вычета НДС) vs общая ставка 22% (с вычетом)."""
    return _text(await call_mcp_tool("calculate_usn_breakeven", {
        "revenue_gross_rub": revenue_gross_rub,
        "vatable_costs_gross_rub": vatable_costs_gross_rub,
        "sales_type": sales_type,
        "usn_tax_object": usn_tax_object,
    }))


@mcp.tool()
async def recommend_payment_contour(
    tnved_group: str = "clean",
    china_bank: str = "big4",
    tax_mode: str = "osno22",
    amount_rub: float = 5_000_000,
    need_speed: bool = False,
) -> str:
    """Подобрать оптимальный официальный маршрут (А / Б / В или санкционный HOLD)."""
    return _text(await call_mcp_tool("recommend_payment_contour", {
        "tnved_group": tnved_group, "china_bank": china_bank, "tax_mode": tax_mode,
        "amount_rub": amount_rub, "need_speed": need_speed,
    }))


@mcp.tool()
async def calculate_foreign_agent_vat_risk(fee_rub: float) -> str:
    """Риск доначисления НДС 22/122 (ст. 148/161 НК РФ) и ст. 309/310 НК для нерезидента."""
    return _text(await call_mcp_tool("calculate_foreign_agent_vat_risk", {"fee_rub": fee_rub}))


@mcp.tool()
async def calculate_agent_margin(
    amount: float,
    currency: str = "CNY",
    client_fee_pct: float = 2.5,
    client_spread_pct: float = 1.0,
    subagent_cost_pct: float = 1.4,
    subagent_spread_pct: float = 0.3,
    agent_on_osno: bool = True,
) -> str:
    """Внутренняя юнит-экономика (маржа) платёжного агента."""
    return _text(await call_mcp_tool("calculate_agent_margin", {
        "amount": amount, "currency": currency,
        "client_fee_pct": client_fee_pct, "client_spread_pct": client_spread_pct,
        "subagent_cost_pct": subagent_cost_pct, "subagent_spread_pct": subagent_spread_pct,
        "agent_on_osno": agent_on_osno,
    }))


@mcp.tool()
async def generate_quote_docx(
    amount: float,
    tax_mode: str = "osno22",
    currency: str = "CNY",
    freight_rub: float = 0.0,
    duty_pct: float = 10.0,
    customs_fee_rub: float = 0.0,
    client_name: str = "Уважаемый клиент",
) -> str:
    """Сгенерировать брендированное КП (.docx) в data/mcp_docs/."""
    return _text(await call_mcp_tool("generate_quote_docx", {
        "amount": amount, "tax_mode": tax_mode, "currency": currency,
        "freight_rub": freight_rub, "duty_pct": duty_pct,
        "customs_fee_rub": customs_fee_rub, "client_name": client_name,
    }))


@mcp.tool()
async def generate_agent_report_docx(
    amount: float,
    currency: str = "CNY",
    contract_no: str = "___/2026",
    invoice_no: str = "INV-___",
    principal_name: str = "ООО «Принципал»",
    supplier_name: str = "Китайский поставщик (KNR Co., Ltd.)",
) -> str:
    """Сгенерировать проект Отчёта агента по ст. 1008 ГК РФ (.docx)."""
    return _text(await call_mcp_tool("generate_agent_report_docx", {
        "amount": amount, "currency": currency, "contract_no": contract_no,
        "invoice_no": invoice_no, "principal_name": principal_name, "supplier_name": supplier_name,
    }))


@mcp.tool()
async def search_ved_faq(query: str) -> str:
    """Поиск по базе знаний ВЭД 2026 (A7A5, УСН, ФЗ-282, 7489-У, ЕАЭС, ст. 40)."""
    return _text(await call_mcp_tool("search_ved_faq", {"query": query}))


@mcp.tool()
async def save_client_lead(
    contact: str,
    company_name: str = "",
    amount: float | None = None,
    currency: str = "CNY",
    comment: str = "",
) -> str:
    """Сохранить заявку клиента (лид) в общую SQLite-базу сервиса."""
    args: dict[str, object] = {"contact": contact, "company_name": company_name, "currency": currency, "comment": comment}
    if amount is not None:
        args["amount"] = amount
    return _text(await call_mcp_tool("save_client_lead", args))


@mcp.tool()
async def calculate_customs_fee_2026(customs_value_rub: float, is_radioelectronics: bool = False) -> str:
    """Точный таможенный сбор за 1 ДТ по ПП РФ № 1638 (с 01.01.2026; 73 860 ₽ для РЭ)."""
    return _text(await call_mcp_tool("calculate_customs_fee_2026", {
        "customs_value_rub": customs_value_rub, "is_radioelectronics": is_radioelectronics,
    }))


@mcp.tool()
async def calculate_landed_cost_route(
    amount_cny: float,
    route: str = "direct_rail",
    tax_mode: str = "osno22",
    weight_kg: float = 1500.0,
    volume_m3: float = 6.5,
    units: int = 1500,
    duty_pct: float = 10.0,
    freight_total_usd: float = 2025.0,
    requires_cz: bool = False,
    is_radioelectronics: bool = False,
) -> str:
    """Полный расчёт Landed Cost партии РФ → Китай (ст. 40, ПП № 1638, ЧЗ 0,61 ₽, СПОТ)."""
    return _text(await call_mcp_tool("calculate_landed_cost_route", {
        "amount_cny": amount_cny, "route": route, "tax_mode": tax_mode,
        "weight_kg": weight_kg, "volume_m3": volume_m3, "units": units,
        "duty_pct": duty_pct, "freight_total_usd": freight_total_usd,
        "requires_cz": requires_cz, "is_radioelectronics": is_radioelectronics,
    }))


@mcp.tool()
async def compare_delivery_routes(profile_code: str = "lcl_500k", tax_mode: str = "osno22") -> str:
    """Сравнение 5 официальных маршрутов доставки 2026 для выбранного профиля."""
    return _text(await call_mcp_tool("compare_delivery_routes", {
        "profile_code": profile_code, "tax_mode": tax_mode,
    }))


@mcp.tool()
async def analyze_product_url(
    url: str,
    qty: int | None = None,
    unit_price: float | None = None,
    currency: str | None = None,
    unit_weight_kg: float | None = None,
    tax_mode: str = "osno22",
) -> str:
    """Анализ ссылки на товар (1688/Alibaba/Made-in-China) + полный Landed Cost + схема действий."""
    args: dict = {"url": url, "tax_mode": tax_mode}
    if qty:
        args["qty"] = qty
    if unit_price:
        args["unit_price"] = unit_price
    if currency:
        args["currency"] = currency
    if unit_weight_kg:
        args["unit_weight_kg"] = unit_weight_kg
    return _text(await call_mcp_tool("analyze_product_url", args))


@mcp.tool()
async def analyze_product_image(
    image_base64: str | None = None,
    vision_json: str | None = None,
    caption_hint: str = "",
    qty: int | None = None,
    tax_mode: str = "osno22",
) -> str:
    """Распознавание скриншота/фото карточки (1688/Taobao/Alibaba) + полный Landed Cost + схема."""
    args: dict = {"caption_hint": caption_hint, "tax_mode": tax_mode}
    if image_base64:
        args["image_base64"] = image_base64
    if vision_json:
        args["vision_json"] = vision_json
    if qty:
        args["qty"] = qty
    return _text(await call_mcp_tool("analyze_product_image", args))


@mcp.resource("ved://rules/2026")
async def res_rules() -> str:
    r = await read_mcp_resource("ved://rules/2026")
    return r["contents"][0]["text"]


@mcp.resource("ved://logistics/customs_2026")
async def res_logistics() -> str:
    r = await read_mcp_resource("ved://logistics/customs_2026")
    return r["contents"][0]["text"]


@mcp.resource("ved://compliance/checklist")
async def res_checklist() -> str:
    r = await read_mcp_resource("ved://compliance/checklist")
    return r["contents"][0]["text"]


@mcp.prompt()
def analyze_import_deal(amount: str, currency: str = "CNY", tax_mode: str = "osno22") -> str:
    p = get_mcp_prompt("analyze_import_deal", {"amount": amount, "currency": currency, "tax_mode": tax_mode})
    return p["messages"][0]["content"]["text"]


if __name__ == "__main__":
    mcp.run()
