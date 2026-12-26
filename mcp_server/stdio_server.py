"""MCP stdio-сервер (line-delimited JSON-RPC 2.0) — работает без внешних SDK!

Запуск:
    python3 -m mcp_server.stdio_server
Логи строго пишутся в stderr, stdout содержит только валидный JSON-RPC 2.0.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp_server.protocol import handle_jsonrpc_message

logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | mcp.stdio | %(message)s",
)
logger = logging.getLogger("mcp.stdio")


def _write_json(payload: dict | list) -> None:
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


async def serve_stdio() -> None:
    logger.info("MCP stdio-сервер запущен (root=%s)", ROOT)
    loop = asyncio.get_running_loop()
    while True:
        raw_line = await loop.run_in_executor(None, sys.stdin.readline)
        if not raw_line:
            break
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            _write_json({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}})
            continue
        response = await handle_jsonrpc_message(msg)
        if response is not None:
            _write_json(response)
    logger.info("MCP stdio-сервер остановлен (EOF)")


def main() -> None:
    try:
        asyncio.run(serve_stdio())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
