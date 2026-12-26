"""Выдача ВЭД-договоров 2026 (.docx на docxtpl + Jinja2), оговорок и чеклиста."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from core.cbr_rates import fetch_cbr_rates
from core.contract_builder import CONTRACT_CATALOG, render_contract_docx
from core.documents import CLAUSES, COMPLIANCE_CHECKLIST_TEXT
from keyboards.menus import BTN_DOCS, docs_menu_kb

router = Router()
_CATALOG_BY_ID = {c["id"]: c for c in CONTRACT_CATALOG}


@router.message(F.text == BTN_DOCS)
async def show_docs_menu(message: Message) -> None:
    await message.answer(
        "📄 <b>Конструктор ВЭД-договоров 2026 (.docx) и оговорки</b>\n\n"
        "Скачайте готовый шаблон договора в 1 клик (сформирован через движок "
        "<code>docxtpl + Jinja2</code> по нормам 2026 г.: НДС 22%, ст. 40 ТК ЕАЭС, СПОТ, ФСА) "
        "или скопируйте нужную оговорку.\n\n"
        "💡 <i>Чтобы заполнить реквизиты, ИНН и настроить оговорки онлайн — откройте "
        "раздел «Договоры 2026» в Веб-калькуляторе (/app).</i>",
        parse_mode="HTML",
        reply_markup=docs_menu_kb(),
    )


@router.callback_query(F.data.startswith("ctr:"))
async def send_contract_docx(cb: CallbackQuery) -> None:
    contract_id = cb.data.split(":", 1)[1]
    meta = _CATALOG_BY_ID.get(contract_id)
    if not meta:
        await cb.answer("Неизвестный тип договора", show_alert=True)
        return

    await cb.answer("Генерирую .docx договор...")
    rates = await fetch_cbr_rates()
    filename, raw_bytes, applied_clauses = render_contract_docx(
        contract_id,
        {"currency": "CNY", "amount": 500_000, "tax_mode": "osno22"},
        fx_rate=rates.cny,
        rates_date=rates.date,
    )
    clauses_text = (
        "\n".join(f"• {c}" for c in applied_clauses)
        if applied_clauses
        else "• Закрепление ИНН 24 ч., RevShare 24 мес., Survival Clause"
    )
    caption = (
        f"📄 <b>{meta['title']}</b>\n"
        f"🏷 <i>{meta['badge']}</i>\n\n"
        f"<b>Включённые защитные оговорки 2026:</b>\n{clauses_text}\n\n"
        "✏️ Все поля <code>[...]</code> редактируются в Word. Для автозаполнения ИНН и реквизитов — откройте /app → «Договоры 2026»."
    )
    await cb.message.answer_document(
        BufferedInputFile(raw_bytes, filename=filename),
        caption=caption,
        parse_mode="HTML",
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
