"""Свободный чат с ИИ-агентом (fallback router — подключается последним!).

История диалога хранится в FSMContext (`bot_sessions.data_json` в Supabase на Vercel),
поэтому контекст разговора не теряется при cold start / смене serverless-контейнера.
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from core.llm_agent import llm_agent

router = Router()

MAX_HISTORY_MESSAGES = 8


@router.message(F.text & ~F.text.startswith("/"))
async def free_chat(message: Message, state: FSMContext) -> None:
    user_text = (message.text or "").strip()
    if not user_text:
        return

    data = await state.get_data()
    history_raw = data.get("chat_history")
    history: list[dict[str, str]] = list(history_raw) if isinstance(history_raw, list) else []

    wait = await message.answer("⏳ Думаю / считаю…")
    reply = await llm_agent.answer(user_text, history)

    history.append({"role": "user", "content": user_text[:1000]})
    history.append({"role": "assistant", "content": reply[:1500]})
    await state.update_data(chat_history=history[-MAX_HISTORY_MESSAGES:])

    # Telegram ограничивает сообщение 4096 символами
    chunk = reply[:4000]
    try:
        await wait.edit_text(chunk, parse_mode="HTML")
    except Exception:
        # На случай произвольного Markdown/символов от внешней LLM
        await wait.edit_text(chunk)
