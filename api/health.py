"""Vercel Serverless Health-check (/health -> /api/health)."""
from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings
from core.storage import get_storage
from core.supabase_storage import SupabaseStorage
from mcp_server import SERVER_NAME, SERVER_VERSION
from mcp_server.registry import MCP_PROMPTS, MCP_RESOURCES, MCP_TOOLS


class handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        store = get_storage(
            db_path=settings.db_path,
            supabase_url=settings.supabase_url,
            supabase_service_role_key=settings.supabase_service_role_key,
        )
        backend = "supabase" if isinstance(store, SupabaseStorage) else "sqlite"
        supabase_ok = store.ping() if isinstance(store, SupabaseStorage) else None
        payload = {
            "status": "ok",
            "runtime": "vercel-serverless",
            "service": SERVER_NAME,
            "version": SERVER_VERSION,
            "storage_backend": backend,
            "supabase_connected": supabase_ok,
            "mcp_tools": len(MCP_TOOLS),
            "mcp_resources": len(MCP_RESOURCES),
            "mcp_prompts": len(MCP_PROMPTS),
            "vision_configured": bool(settings.effective_vision_base_url and settings.effective_vision_model),
            "telegram_token_set": bool(settings.bot_token),
        }
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
