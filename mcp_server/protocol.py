"""Протокольный диспетчер MCP (JSON-RPC 2.0, спецификация 2025-03-26 / 2024-11-05)."""
from __future__ import annotations

from typing import Any

from core.knowledge_base import KNOWLEDGE_DATE
from mcp_server import SERVER_NAME, SERVER_VERSION
from mcp_server.registry import (
    MCP_PROMPTS,
    MCP_RESOURCES,
    MCP_TOOLS,
    call_mcp_tool,
    get_mcp_prompt,
    read_mcp_resource,
)

SUPPORTED_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

SERVER_INSTRUCTIONS = (
    f"ВЭД MCP-сервер расчётов и комплаенса ООО РФ → Китай (актуальность: {KNOWLEDGE_DATE}). "
    "Все финансовые суммы считайте только через tools (calculate_import_quote, compare_payment_channels, "
    "calculate_usn_breakeven, calculate_foreign_agent_vat_risk, calculate_agent_margin). "
    "Схема принципиально исключает подсанкционный токен A7A5 / сеть A7 Network (OFAC TCO от 01.10.2026)."
)


def _rpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


async def handle_jsonrpc_message(msg: Any) -> dict[str, Any] | list[dict[str, Any]] | None:
    """Обрабатывает одиночный JSON-RPC запрос/уведомление или пакет (batch)."""
    if isinstance(msg, list):
        if not msg:
            return _rpc_error(None, -32600, "Invalid Request: empty batch")
        responses = []
        for item in msg:
            res = await _handle_single(item)
            if res is not None:
                responses.append(res)
        return responses if responses else None
    return await _handle_single(msg)


async def _handle_single(msg: Any) -> dict[str, Any] | None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _rpc_error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid JSON-RPC 2.0 Request")

    method: str = msg["method"]
    raw_params = msg.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    has_id = "id" in msg
    req_id = msg.get("id")

    # Notifications — no response expected
    if not has_id or method.startswith("notifications/"):
        return None

    if method == "initialize":
        client_ver = str(params.get("protocolVersion", DEFAULT_PROTOCOL_VERSION))
        negotiated = client_ver if client_ver in SUPPORTED_VERSIONS else DEFAULT_PROTOCOL_VERSION
        return _rpc_result(req_id, {
            "protocolVersion": negotiated,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": {
                "name": SERVER_NAME,
                "version": SERVER_VERSION,
                "title": "ВЭД РФ → Китай ИИ-агент (2026)",
            },
            "instructions": SERVER_INSTRUCTIONS,
        })

    if method == "ping":
        return _rpc_result(req_id, {})

    if method == "tools/list":
        return _rpc_result(req_id, {"tools": MCP_TOOLS})

    if method == "tools/call":
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or not tool_name:
            return _rpc_error(req_id, -32602, "Invalid params: 'name' string required")
        arguments = params.get("arguments")
        if arguments is not None and not isinstance(arguments, dict):
            return _rpc_error(req_id, -32602, "Invalid params: 'arguments' must be an object")
        try:
            result = await call_mcp_tool(tool_name, arguments or {})
            return _rpc_result(req_id, result)
        except KeyError as exc:
            return _rpc_error(req_id, -32602, str(exc))
        except Exception as exc:
            return _rpc_error(req_id, -32603, f"Internal tool error: {exc}")

    if method == "resources/list":
        return _rpc_result(req_id, {"resources": MCP_RESOURCES})

    if method == "resources/templates/list":
        return _rpc_result(req_id, {"resourceTemplates": []})

    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            return _rpc_error(req_id, -32602, "Invalid params: 'uri' string required")
        try:
            return _rpc_result(req_id, await read_mcp_resource(uri))
        except FileNotFoundError as exc:
            return _rpc_error(req_id, -32002, str(exc), {"uri": uri})

    if method == "prompts/list":
        return _rpc_result(req_id, {"prompts": MCP_PROMPTS})

    if method == "prompts/get":
        pname = params.get("name")
        if not isinstance(pname, str) or not pname:
            return _rpc_error(req_id, -32602, "Invalid params: 'name' string required")
        pargs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            return _rpc_result(req_id, get_mcp_prompt(pname, pargs))
        except KeyError as exc:
            return _rpc_error(req_id, -32602, str(exc))

    return _rpc_error(req_id, -32601, f"Method not found: {method}")
