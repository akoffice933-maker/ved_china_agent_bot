"""Свободный чат с ИИ-агентом (fallback router — подключается последним!)."""
from __future__ import annotations

from collections import defaultdict

from aiogram import F, Router
from aiogram.types import Message

from core.llm_agent import llm_agent

router = Router()

# Простая история последних сообщений в памяти (на один процесс)
_HISTORY: dict[int, list[dict[str, str]]] = defaultdict(list)


@router.message(F.text & ~F.text.startswith("/"))
async def free_chat(message: Message) -> None:
    uid = message.from_user.id
    user_text = (message.text or "").strip()
    if not user_text:
        return

    wait = await message.answer("⏳ Думаю / считаю…")
    reply = await llm_agent.answer(user_text, _HISTORY[uid])
    _HISTORY[uid].append({"role": "user", "content": user_text})
    _HISTORY[uid].append({"role": "assistant", "content": reply})
    _HISTORY[uid] = _HISTORY[uid][-8:]

    # Telegram ограничивает сообщение 4096 символами
    chunk = reply[:4000]
    try:
        await wait.edit_text(chunk, parse_mode="HTML")
    except Exception:
        # На случай произвольного Markdown/символов от внешней LLM
        await wait.edit_text(chunk)
