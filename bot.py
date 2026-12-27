"""Точка входа Telegram-бота ВЭД ИИ-агента (ООО РФ → Китай, 2026)."""
from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from config import settings
from core.storage import get_storage
from core.supabase_storage import SupabaseStorage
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

logging.basicConfig(
    level=getattr(logging, settings.log_level, logging.INFO),
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("ved_china_bot")


async def on_startup(bot: Bot) -> None:
    await bot.set_my_commands([
        BotCommand(command="start", description="Главное меню и курсы ЦБ РФ"),
        BotCommand(command="link", description="Расчёт по ссылке на товар + схема"),
        BotCommand(command="calc", description="Пошаговый расчёт партии и КП (.docx)"),
        BotCommand(command="logistics", description="Доставка и таможня (5 маршрутов 2026)"),
        BotCommand(command="partners", description="Шорт-лист 5 экспорт-партнёров КНР"),
        BotCommand(command="unit", description="Юнит-экономика WB / Ozon 2026"),
        BotCommand(command="compare", description="Поиск лучшей цены (РФ WB/Ozon + 1688)"),
        BotCommand(command="contour", description="Подбор маршрута А / Б / В"),
        BotCommand(command="rates", description="Обновить курсы ЦБ РФ"),
        BotCommand(command="help", description="Справка и примеры запросов"),
        BotCommand(command="cancel", description="Сбросить текущий шаг"),
    ])
    mode = f"LLM={settings.llm_provider} ({settings.llm_model})" if settings.llm_enabled else "OFFLINE (deterministic 2026)"
    logger.info("Бот запущен: %s | Режим: %s | Админы: %s", settings.company_name, mode, settings.admin_user_ids)


async def main() -> None:
    if not settings.bot_token:
        logger.error("Не задан BOT_TOKEN в .env! Скопируйте .env.example → .env и укажите токен от @BotFather.")
        sys.exit(1)

    storage = get_storage(
        db_path=settings.db_path,
        supabase_url=settings.supabase_url,
        supabase_service_role_key=settings.supabase_service_role_key,
    )
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    if isinstance(storage, SupabaseStorage):
        from core.supabase_fsm import SupabaseFSMStorage
        fsm_storage = SupabaseFSMStorage(storage)
    else:
        fsm_storage = MemoryStorage()
    dp = Dispatcher(storage=fsm_storage)
    dp["storage"] = storage

    from api.webhook import _menu_reset_middleware
    dp.message.outer_middleware(_menu_reset_middleware)

    # Порядок важен: link_flow до chat_handler (чтобы вставленная ссылка сразу открывала расчёт!), chat_handler — последним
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

    dp.startup.register(on_startup)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
