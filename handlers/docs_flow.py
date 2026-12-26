"""Выдача договорных оговорок (Контуры Б/В) и предплатёжного чеклиста."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from core.documents import CLAUSES, COMPLIANCE_CHECKLIST_TEXT
from keyboards.menus import BTN_DOCS, docs_menu_kb

router = Router()


@router.message(F.text == BTN_DOCS)
async def show_docs_menu(message: Message) -> None:
    await message.answer(
        "📄 <b>Шаблоны оговорок и комплаенс-чеклист (2026)</b>\n\n"
        "Выберите нужный блок (оговорки готовы к копированию в договор; Word-версия КП и Отчёта "
        "агента ст. 1008 ГК РФ доступна прямо под результатом расчёта):",
        parse_mode="HTML",
        reply_markup=docs_menu_kb(),
    )


@router.callback_query(F.data.startswith("cl:"))
async def send_clause(cb: CallbackQuery) -> None:
    key = cb.data.split(":", 1)[1]
    await cb.answer()
    if key == "checklist":
        await cb.message.answer(COMPLIANCE_CHECKLIST_TEXT, parse_mode="HTML")
        return
    if key in CLAUSES:
        title, body = CLAUSES[key]
        await cb.message.answer(
            f"<b>{title}</b>\n\n<code>{body}</code>\n\n"
            "<i>⚠️ Перед подписанием согласуйте формулировку с вашим юристом по ВЭД и валютным контролем банка.</i>",
            parse_mode="HTML",
        )
