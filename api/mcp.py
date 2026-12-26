"""Vercel Serverless MCP Streamable HTTP endpoint (/mcp -> /api/mcp).

Полный доступ ко всем 16 MCP-инструментам, 8 ресурсам и 3 промптам в облаке.
Защита (fail-closed):
- требует Bearer `MCP_AUTH_TOKEN` (если не задан — отвечает 503, пока явно не выставлен `MCP_ALLOW_UNAUTHENTICATED=true`),
- строгий Origin allowlist (`MCP_ALLOWED_ORIGINS`) без wildcard при заданном списке.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import sys
import uuid
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp_server.protocol import handle_jsonrpc_message  # noqa: E402

MAX_BODY_BYTES = 1 * 1024 * 1024


def _get_auth_token() -> str:
    return os.getenv("MCP_AUTH_TOKEN", "").strip()


def _allow_unauthenticated() -> bool:
    return os.getenv("MCP_ALLOW_UNAUTHENTICATED", "").strip().lower() in ("1", "true", "yes")


def _get_allowed_origins() -> set[str] | None:
    raw = os.getenv("MCP_ALLOWED_ORIGINS", "").strip()
    return {o.strip() for o in raw.split(",") if o.strip()} if raw else None


def _origin_ok(origin: str | None) -> bool:
    if not origin:
        return True
    allowed = _get_allowed_origins()
    if allowed is not None:
        return "*" in allowed or origin in allowed
    host = (urlparse(origin).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "[::1]"} or host.endswith(".vercel.app")


def _check_mcp_auth(auth_header: str) -> tuple[int, str] | None:
    """Возвращает (status_code, error) при отказе в доступе, либо None если доступ разрешён."""
    auth_token = _get_auth_token()
    if not auth_token:
        if _allow_unauthenticated():
            return None
        return 503, "MCP_AUTH_TOKEN is not configured on server (fail-closed)"
    tok = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
    if not hmac.compare_digest(tok, auth_token):
        return 401, "Unauthorized"
    return None


class handler(BaseHTTPRequestHandler):
    def _cors_origin(self) -> str | None:
        origin = self.headers.get("Origin")
        if origin and _origin_ok(origin):
            return origin
        return None

    def _send_json(
        self,
        code: int,
        payload: dict[str, Any] | list[Any],
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        cors_origin = self._cors_origin()
        if cors_origin:
            self.send_header("Access-Control-Allow-Origin", cors_origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Accept, Mcp-Session-Id")
        self.send_header("Access-Control-Allow-Methods", "POST, DELETE, OPTIONS")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:
        if not _origin_ok(self.headers.get("Origin")):
            self._send_json(403, {"error": "Origin not allowed"})
            return
        self.send_response(204)
        cors_origin = self._cors_origin()
        if cors_origin:
            self.send_header("Access-Control-Allow-Origin", cors_origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Accept, Mcp-Session-Id")
        self.send_header("Access-Control-Allow-Methods", "POST, DELETE, OPTIONS")
        self.end_headers()

    def do_DELETE(self) -> None:
        auth_err = _check_mcp_auth(self.headers.get("Authorization", ""))
        if auth_err:
            self._send_json(auth_err[0], {"error": auth_err[1]})
            return
        self._send_json(200, {"closed": True})

    def do_POST(self) -> None:
        if not _origin_ok(self.headers.get("Origin")):
            self._send_json(403, {"error": "Origin not allowed"})
            return

        auth_err = _check_mcp_auth(self.headers.get("Authorization", ""))
        if auth_err:
            self._send_json(auth_err[0], {"error": auth_err[1]})
            return

        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0 or length > MAX_BODY_BYTES:
            self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid length"}})
            return

        try:
            msg = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            return

        resp = asyncio.run(handle_jsonrpc_message(msg))
        extra: dict[str, str] = {}
        if isinstance(msg, dict) and msg.get("method") == "initialize":
            extra["Mcp-Session-Id"] = uuid.uuid4().hex
        if resp is None:
            self.send_response(202)
            self.end_headers()
            return
        accept = self.headers.get("Accept", "")
        if "text/event-stream" in accept:
            body = f"event: message\ndata: {json.dumps(resp, ensure_ascii=False)}\n\n".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            for k, v in extra.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)
            return
        self._send_json(200, resp, extra_headers=extra)
