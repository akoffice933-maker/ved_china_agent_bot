"""Vercel Serverless Telegram Webhook (/webhook -> /api/webhook).

Заменяет бесконечный `dp.start_polling()` на stateless HTTP-обработчик с:
- проверкой `X-Telegram-Bot-Api-Secret-Token` (`TELEGRAM_WEBHOOK_SECRET`),
- персистентным FSM-состоянием в Supabase (`SupabaseFSMStorage`),
- гарантированным закрытием `bot.session` после каждого апдейта.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings
from core.storage import get_storage
from core.supabase_storage import SupabaseStorage

logger = logging.getLogger("ved_vercel_webhook")
MAX_BODY_BYTES = 2 * 1024 * 1024


async def _process_telegram_update(update_dict: dict) -> None:
    from aiogram import Bot, Dispatcher
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode
    from aiogram.fsm.storage.memory import MemoryStorage
    from aiogram.types import Update

    from core.supabase_fsm import SupabaseFSMStorage
    from handlers import agent_admin, breakeven_flow, calc_flow, chat_handler, common, docs_flow, link_flow, logistics_flow

    storage = get_storage(
        db_path=settings.db_path,
        supabase_url=settings.supabase_url,
        supabase_service_role_key=settings.supabase_service_role_key,
    )
    fsm_storage = SupabaseFSMStorage(storage) if isinstance(storage, SupabaseStorage) else MemoryStorage()

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=fsm_storage)
    dp["storage"] = storage

    # Порядок важен: link_flow до chat_handler, chat_handler — последним
    dp.include_router(common.router)
    dp.include_router(calc_flow.router)
    dp.include_router(logistics_flow.router)
    dp.include_router(link_flow.router)
    dp.include_router(breakeven_flow.router)
    dp.include_router(docs_flow.router)
    dp.include_router(agent_admin.router)
    dp.include_router(chat_handler.router)

    try:
        update = Update.model_validate(update_dict, context={"bot": bot})
        await dp.feed_update(bot, update)
    finally:
        await bot.session.close()


class handler(BaseHTTPRequestHandler):
    def _reply(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        self._reply(200, {"ok": True, "endpoint": "telegram-webhook"})

    def do_POST(self) -> None:
        if not settings.bot_token:
            self._reply(500, {"ok": False, "error": "BOT_TOKEN is not configured"})
            return

        if settings.telegram_webhook_secret:
            incoming = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
            if not hmac.compare_digest(incoming, settings.telegram_webhook_secret):
                self._reply(401, {"ok": False, "error": "Invalid webhook secret token"})
                return

        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0 or length > MAX_BODY_BYTES:
            self._reply(400, {"ok": False, "error": "Invalid body length"})
            return

        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self._reply(400, {"ok": False, "error": "Invalid JSON"})
            return

        try:
            asyncio.run(_process_telegram_update(body))
        except Exception as exc:
            logger.exception("Webhook update processing failed: %s", exc)
            # Возвращаем 200, чтобы Telegram не зацикливал повторную доставку проблемного апдейта
            self._reply(200, {"ok": False, "error": type(exc).__name__})
            return

        self._reply(200, {"ok": True})
