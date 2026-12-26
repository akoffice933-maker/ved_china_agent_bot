"""MCP Streamable HTTP-сервер (/mcp, /health, /info) — pure stdlib, без uvicorn/fastapi.

Запуск:
    python3 -m mcp_server.http_server --host 0.0.0.0 --port 8765
Опциональная авторизация: задайте переменную окружения MCP_AUTH_TOKEN.
"""
from __future__ import annotations

import argparse
import asyncio
import hmac
import json
import logging
import os
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp_server import SERVER_NAME, SERVER_VERSION
from mcp_server.protocol import DEFAULT_PROTOCOL_VERSION, handle_jsonrpc_message
from mcp_server.registry import MCP_PROMPTS, MCP_RESOURCES, MCP_TOOLS

logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | mcp.http | %(message)s",
)
logger = logging.getLogger("mcp.http")

MAX_BODY_BYTES = 1 * 1024 * 1024  # 1 МБ
DEFAULT_ALLOWED_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


class MCPHTTPState:
    def __init__(self, auth_token: str = "", allowed_origins: set[str] | None = None) -> None:
        self.auth_token = auth_token.strip()
        self.allowed_origins = allowed_origins  # None = allow localhost/same-origin only, {"*"} = all
        self.sessions: set[str] = set()
        self.lock = threading.Lock()

    def create_session(self) -> str:
        sid = uuid.uuid4().hex
        with self.lock:
            self.sessions.add(sid)
        return sid

    def has_session(self, sid: str) -> bool:
        with self.lock:
            return sid in self.sessions

    def drop_session(self, sid: str) -> bool:
        with self.lock:
            if sid in self.sessions:
                self.sessions.remove(sid)
                return True
            return False


def _origin_ok(origin: str | None, allowed: set[str] | None) -> bool:
    if not origin:
        return True  # Non-browser CLI / agent clients omit Origin
    if allowed is not None and "*" in allowed:
        return True
    if allowed is not None and origin in allowed:
        return True
    host = (urlparse(origin).hostname or "").lower()
    return host in DEFAULT_ALLOWED_HOSTS


def make_handler(state: MCPHTTPState) -> type[BaseHTTPRequestHandler]:
    class MCPHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            logger.info("%s - %s", self.client_address[0], fmt % args)

        def _send_json(self, code: int, payload: Any, extra_headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin") or "*")
            self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _send_empty(self, code: int, extra_headers: dict[str, str] | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin") or "*")
            self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()

        def _send_sse(self, payload: Any, extra_headers: dict[str, str] | None = None) -> None:
            body = f"event: message\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin") or "*")
            self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _check_security(self) -> bool:
            origin = self.headers.get("Origin")
            if not _origin_ok(origin, state.allowed_origins):
                self._send_json(403, {"error": f"Origin not allowed: {origin}"})
                return False
            if state.auth_token:
                auth = self.headers.get("Authorization", "")
                expected = f"Bearer {state.auth_token}"
                if not hmac.compare_digest(auth, expected):
                    self._send_json(401, {"error": "Unauthorized: invalid Bearer token"})
                    return False
            return True

        def do_OPTIONS(self) -> None:
            self._send_empty(204, {
                "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type, Authorization, Mcp-Session-Id, Accept",
            })

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/health":
                self._send_json(200, {"status": "ok", "server": SERVER_NAME, "version": SERVER_VERSION})
                return
            if path == "/info":
                if not self._check_security():
                    return
                self._send_json(200, {
                    "server": SERVER_NAME,
                    "version": SERVER_VERSION,
                    "protocolVersion": DEFAULT_PROTOCOL_VERSION,
                    "endpoint": "/mcp",
                    "tools_count": len(MCP_TOOLS),
                    "resources_count": len(MCP_RESOURCES),
                    "prompts_count": len(MCP_PROMPTS),
                })
                return
            if path == "/mcp":
                # Streamable HTTP allows optional GET for SSE; standalone server returns 405
                self._send_json(405, {"error": "Use POST /mcp for JSON-RPC requests"})
                return
            self._send_json(404, {"error": "Not found"})

        def do_DELETE(self) -> None:
            path = urlparse(self.path).path
            if path != "/mcp":
                self._send_json(404, {"error": "Not found"})
                return
            if not self._check_security():
                return
            sid = self.headers.get("Mcp-Session-Id", "")
            if sid and state.drop_session(sid):
                self._send_empty(204)
                return
            self._send_json(404, {"error": "Session not found"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if path != "/mcp":
                self._send_json(404, {"error": "Not found"})
                return
            if not self._check_security():
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"error": "Invalid Content-Length"})
                return
            if length <= 0 or length > MAX_BODY_BYTES:
                self._send_json(400, {"error": f"Body length must be between 1 and {MAX_BODY_BYTES} bytes"})
                return

            raw = self.rfile.read(length)
            try:
                msg = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}})
                return

            is_init = isinstance(msg, dict) and msg.get("method") == "initialize"
            req_sid = self.headers.get("Mcp-Session-Id", "")
            extra_headers: dict[str, str] = {}
            if is_init:
                extra_headers["Mcp-Session-Id"] = state.create_session()
            elif req_sid and not state.has_session(req_sid):
                self._send_json(404, {"error": "Unknown Mcp-Session-Id; call initialize first"})
                return

            response = asyncio.run(handle_jsonrpc_message(msg))
            if response is None:
                self._send_empty(202, extra_headers)
                return

            accept = self.headers.get("Accept", "")
            # Streamable HTTP: return SSE if client strictly requests event-stream without json
            if "text/event-stream" in accept and "application/json" not in accept:
                self._send_sse(response, extra_headers)
            else:
                self._send_json(200, response, extra_headers)

    return MCPHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    auth_token: str = "",
    allowed_origins: set[str] | None = None,
) -> ThreadingHTTPServer:
    state = MCPHTTPState(auth_token=auth_token, allowed_origins=allowed_origins)
    return ThreadingHTTPServer((host, port), make_handler(state))


def main() -> None:
    parser = argparse.ArgumentParser(description="MCP Streamable HTTP server for VED RF -> China agent")
    parser.add_argument("--host", default=os.getenv("MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MCP_PORT", "8765")))
    parser.add_argument("--auth-token", default=os.getenv("MCP_AUTH_TOKEN", ""))
    parser.add_argument(
        "--allowed-origins",
        default=os.getenv("MCP_ALLOWED_ORIGINS", ""),
        help="Comma-separated allowed origins (or '*' for any).",
    )
    args = parser.parse_args()
    origins = {o.strip() for o in args.allowed_origins.split(",") if o.strip()} or None

    srv = create_server(host=args.host, port=args.port, auth_token=args.auth_token, allowed_origins=origins)
    auth_status = "Bearer token ON" if args.auth_token else "OFF (set MCP_AUTH_TOKEN for production)"
    logger.info("MCP HTTP-сервер слушает http://%s:%d/mcp | Auth: %s", args.host, args.port, auth_status)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
