"""Локальный preview-сервер: отдаёт собранный Vite SPA (dist/) + Python API (/api/web)."""

from __future__ import annotations

import os
import sys
from http.server import HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from api import web  # noqa: E402

DIST_DIR = ROOT / "dist"
MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".json": "application/json; charset=utf-8",
    ".ico": "image/x-icon",
}


class PreviewHandler(web.handler):
    def do_GET(self) -> None:
        if self.path.startswith("/api/web"):
            return super().do_GET()
        rel = self.path.split("?")[0].lstrip("/") or "index.html"
        target = (DIST_DIR / rel).resolve()
        if not str(target).startswith(str(DIST_DIR.resolve())) or not target.is_file():
            target = DIST_DIR / "index.html"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(target.suffix.lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    server = HTTPServer(("0.0.0.0", port), PreviewHandler)
    print(f"VedBoten preview listening on http://0.0.0.0:{port}", flush=True)
    server.serve_forever()
