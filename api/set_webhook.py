"""Защищённый эндпоинт регистрации Telegram Webhook после деплоя на Vercel (/set-webhook).

Защита от Host Header Injection: приоритет у доверенных env-переменных
`PUBLIC_BASE_URL` / `VERCEL_PROJECT_PRODUCTION_URL` / `VERCEL_URL` + строгая валидация хоста.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402

_SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")

BOT_COMMANDS = [
    {"command": "start", "description": "Главное меню и курсы ЦБ РФ"},
    {"command": "app", "description": "Веб-калькулятор с графиками (Mini App)"},
    {"command": "compare", "description": "Поиск лучшей цены: РФ (WB/Ozon/ЯМ) и 1688"},
    {"command": "unit", "description": "Юнит-экономика и прибыль WB / Ozon"},
    {"command": "link", "description": "Расчёт по ссылке или скриншоту + схема"},
    {"command": "calc", "description": "Пошаговый расчёт партии и КП (.docx)"},
    {"command": "logistics", "description": "Доставка и таможня (5 маршрутов 2026)"},
    {"command": "contour", "description": "Подбор маршрута А / Б / В"},
    {"command": "rates", "description": "Обновить курсы ЦБ РФ"},
    {"command": "help", "description": "Справка и примеры запросов"},
    {"command": "cancel", "description": "Сбросить текущий шаг"},
]


def resolve_webhook_url(request_host: str = "") -> str:
    """Формирует безопасный HTTPS URL вебхука без слепого доверия HTTP-заголовку Host."""
    explicit = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if explicit:
        parsed = urlparse(explicit)
        if parsed.scheme != "https" or not parsed.hostname or not _SAFE_HOST_RE.fullmatch(parsed.hostname):
            raise ValueError("PUBLIC_BASE_URL должен быть валидным https:// доменом")
        return f"{explicit}/webhook"

    env_host = (
        os.getenv("VERCEL_PROJECT_PRODUCTION_URL", "").strip()
        or os.getenv("VERCEL_URL", "").strip()
    )
    if env_host:
        candidate = env_host.removeprefix("https://").removeprefix("http://").rstrip("/")
    else:
        raw_req = request_host.strip()
        if any(ch in raw_req for ch in ("/", "@", "?", "#", " ", "\\")):
            raise ValueError("Недопустимые символы в заголовке Host")
        candidate = raw_req.split(":", 1)[0]
    if not _SAFE_HOST_RE.fullmatch(candidate):
        raise ValueError("Недопустимый хост для Telegram Webhook (возможна инъекция Host)")
    return f"https://{candidate}/webhook"


class handler(BaseHTTPRequestHandler):
    def _reply(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:
        if not settings.admin_setup_token:
            self._reply(403, {"ok": False, "error": "Set ADMIN_SETUP_TOKEN in Vercel env vars"})
            return
        auth = self.headers.get("Authorization", "")
        tok = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not hmac.compare_digest(tok, settings.admin_setup_token):
            self._reply(401, {"ok": False, "error": "Unauthorized"})
            return
        if not settings.bot_token:
            self._reply(500, {"ok": False, "error": "BOT_TOKEN missing"})
            return

        try:
            webhook_url = resolve_webhook_url(self.headers.get("Host", ""))
        except ValueError as exc:
            self._reply(400, {"ok": False, "error": str(exc)})
            return

        payload = {"url": webhook_url, "drop_pending_updates": True}
        if settings.telegram_webhook_secret:
            payload["secret_token"] = settings.telegram_webhook_secret

        r = httpx.post(
            f"https://api.telegram.org/bot{settings.bot_token}/setWebhook",
            json=payload,
            timeout=15.0,
        )
        r_cmd = httpx.post(
            f"https://api.telegram.org/bot{settings.bot_token}/setMyCommands",
            json={"commands": BOT_COMMANDS},
            timeout=15.0,
        )
        self._reply(
            r.status_code,
            {
                "webhook_url": webhook_url,
                "telegram_response": r.json(),
                "commands_response": r_cmd.json(),
            },
        )
