"""Лёгкий MCP-клиент (stdio и Streamable HTTP) для вызова MCP-серверов из Python/бота."""
from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

import httpx


class MCPClientError(RuntimeError):
    pass


class StdioMCPClient:
    """Клиент для локального MCP-сервера через stdin/stdout JSON-RPC 2.0."""

    def __init__(self, command: list[str], cwd: str | None = None) -> None:
        self.command = command
        self.cwd = cwd
        self._proc: subprocess.Popen[str] | None = None
        self._next_id = 1

    def __enter__(self) -> "StdioMCPClient":
        self.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def start(self) -> dict[str, Any]:
        self._proc = subprocess.Popen(
            self.command,
            cwd=self.cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        init_res = self.request("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "ved-china-python-client", "version": "1.0.0"},
        })
        self.notify("notifications/initialized")
        return init_res

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        assert self._proc and self._proc.stdin
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        assert self._proc and self._proc.stdin and self._proc.stdout
        req_id = self._next_id
        self._next_id += 1
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()
        line = self._proc.stdout.readline()
        if not line:
            stderr_tail = self._proc.stderr.read() if self._proc.stderr else ""
            raise MCPClientError(f"MCP-сервер закрыл stdout. stderr={stderr_tail}")
        resp = json.loads(line)
        if "error" in resp:
            raise MCPClientError(f"JSON-RPC error {resp['error'].get('code')}: {resp['error'].get('message')}")
        return resp["result"]

    def list_tools(self) -> list[dict[str, Any]]:
        return self.request("tools/list")["tools"]

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.request("tools/call", {"name": name, "arguments": arguments or {}})

    def list_resources(self) -> list[dict[str, Any]]:
        return self.request("resources/list")["resources"]

    def read_resource(self, uri: str) -> dict[str, Any]:
        return self.request("resources/read", {"uri": uri})

    def list_prompts(self) -> list[dict[str, Any]]:
        return self.request("prompts/list")["prompts"]

    def get_prompt(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.request("prompts/get", {"name": name, "arguments": arguments or {}})

    def close(self) -> None:
        if self._proc:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
                self._proc.wait(timeout=3)
            except Exception:
                self._proc.kill()
            finally:
                self._proc = None


class HttpMCPClient:
    """Асинхронный клиент для удалённого MCP Streamable HTTP-сервера (/mcp)."""

    def __init__(self, endpoint_url: str, auth_token: str = "", timeout: float = 20.0) -> None:
        self.endpoint_url = endpoint_url.rstrip("/")
        self.auth_token = auth_token.strip()
        self.timeout = timeout
        self.session_id: str | None = None
        self._next_id = 1

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.auth_token:
            h["Authorization"] = f"Bearer {self.auth_token}"
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        return h

    async def initialize(self) -> dict[str, Any]:
        res = await self.request("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "ved-china-http-client", "version": "1.0.0"},
        })
        await self.notify("notifications/initialized")
        return res

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            await client.post(self.endpoint_url, headers=self._headers(), json=payload)

    async def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(self.endpoint_url, headers=self._headers(), json=payload)
            if "Mcp-Session-Id" in resp.headers:
                self.session_id = resp.headers["Mcp-Session-Id"]
            resp.raise_for_status()
            body = resp.json()
        if "error" in body:
            raise MCPClientError(f"JSON-RPC error {body['error'].get('code')}: {body['error'].get('message')}")
        return body["result"]

    async def list_tools(self) -> list[dict[str, Any]]:
        return (await self.request("tools/list"))["tools"]

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self.request("tools/call", {"name": name, "arguments": arguments or {}})

    async def close(self) -> None:
        if not self.session_id:
            return
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            await client.delete(self.endpoint_url, headers=self._headers())
        self.session_id = None


if __name__ == "__main__":
    # Быстрый smoke-тест из CLI: python3 -m core.mcp_client
    with StdioMCPClient([sys.executable, "-m", "mcp_server.stdio_server"]) as cli:
        print("Tools:", [t["name"] for t in cli.list_tools()])
        res = cli.call_tool("compare_payment_channels", {"amount": 500000, "currency": "CNY", "tax_mode": "osno22", "freight_rub": 400000, "customs_fee_rub": 21000})
        print(res["content"][0]["text"])
