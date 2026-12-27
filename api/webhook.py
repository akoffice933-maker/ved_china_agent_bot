"""Vercel Serverless Telegram Webhook (/webhook -> /api/webhook).

Заменяет бесконечный `dp.start_polling()` на stateless HTTP-обработчик с:
- проверкой `X-Telegram-Bot-Api-Secret-Token` (`TELEGRAM_WEBHOOK_SECRET`),
- персистентным FSM-состоянием в Supabase (`SupabaseFSMStorage`),
- потокобезопасным singleton `Dispatcher` (роутеры подключаются ровно 1 раз на тёплый контейнер,
  что исключает `RuntimeError: Router is already attached` на 2-м и последующих нажатиях кнопок),
- middleware авто-сброса FSM при нажатии любой кнопки главного меню,
- гарантированным закрытием `bot.session` после каждого апдейта.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import sys
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Awaitable, Callable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from core.storage import get_storage  # noqa: E402
from core.supabase_storage import SupabaseStorage  # noqa: E402

logger = logging.getLogger("ved_vercel_webhook")
MAX_BODY_BYTES = 2 * 1024 * 1024

_DP_LOCK = threading.Lock()
_CACHED_DP: Any | None = None


async def _menu_reset_middleware(
    handler: Callable[[Any, dict[str, Any]], Awaitable[Any]],
    event: Any,
    data: dict[str, Any],
) -> Any:
    """Сбрасывает активный шаг FSM-мастера при нажатии кнопки главного меню, сохраняя data_json."""
    from keyboards.menus import MAIN_MENU_BUTTONS

    text = getattr(event, "text", None)
    if text and (text in MAIN_MENU_BUTTONS or text.startswith("/")):
        state = data.get("state")
        if state is not None and await state.get_state() is not None:
            await state.set_state(None)
        # aiogram StateFilter проверяет именно data["raw_state"] в текущем апдейте!
        data["raw_state"] = None
    return await handler(event, data)


def _get_dispatcher() -> Any:
    """Возвращает единый Dispatcher на тёплый процесс Vercel Serverless.

    В aiogram 3.x модульные `Router` могут быть подключены к `Dispatcher` только один раз.
    Повторное создание `Dispatcher` + `include_router` в том же процессе приводит к
    `RuntimeError: Router is already attached`, из-за чего все кнопки после `/start` молчат.
    """
    global _CACHED_DP
    if _CACHED_DP is not None:
        return _CACHED_DP

    with _DP_LOCK:
        if _CACHED_DP is not None:
            return _CACHED_DP

        from aiogram import Dispatcher
        from aiogram.fsm.storage.memory import DisabledEventIsolation, MemoryStorage

        from core.supabase_fsm import SupabaseFSMStorage
        from handlers import (
            agent_admin,
            breakeven_flow,
            calc_flow,
            chat_handler,
            common,
            docs_flow,
            link_flow,
            logistics_flow,
            partners_flow,
            price_compare_flow,
            unit_econ_flow,
        )

        storage = get_storage(
            db_path=settings.db_path,
            supabase_url=settings.supabase_url,
            supabase_service_role_key=settings.supabase_service_role_key,
        )
        fsm_storage = SupabaseFSMStorage(storage) if isinstance(storage, SupabaseStorage) else MemoryStorage()

        # DisabledEventIsolation обязателен для stateless serverless с новым asyncio.run() на каждый запрос
        dp = Dispatcher(storage=fsm_storage, events_isolation=DisabledEventIsolation())
        dp["storage"] = storage
        dp.message.outer_middleware(_menu_reset_middleware)

        # Порядок важен: link_flow до chat_handler, chat_handler — последним
        dp.include_router(common.router)
        dp.include_router(calc_flow.router)
        dp.include_router(logistics_flow.router)
        dp.include_router(link_flow.router)
        dp.include_router(breakeven_flow.router)
        dp.include_router(docs_flow.router)
        dp.include_router(partners_flow.router)
        dp.include_router(unit_econ_flow.router)
        dp.include_router(price_compare_flow.router)
        dp.include_router(agent_admin.router)
        dp.include_router(chat_handler.router)

        _CACHED_DP = dp
        return _CACHED_DP


def reset_dispatcher_cache() -> None:
    """Сбрасывает кэш Dispatcher (используется только в тестах)."""
    global _CACHED_DP
    with _DP_LOCK:
        _CACHED_DP = None


async def _process_telegram_update(update_dict: dict) -> None:
    from aiogram import Bot
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode
    from aiogram.types import Update

    dp = _get_dispatcher()
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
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
