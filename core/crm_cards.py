"""Генератор Карточки фиксации лида (ИНН) для мгновенной пересылки ВЭД-партнёру (Приложение № 2 к договору)."""
from __future__ import annotations

import html as html_lib
from datetime import datetime, timedelta, timezone
from typing import Any

_MSK = timezone(timedelta(hours=3))


def format_partner_fixation_card_html(lead: dict[str, Any]) -> str:
    """Возвращает готовый текст Карточки фиксации ИНН (Приложение № 2) для пересылки партнёру в Telegram."""
    lid = lead.get("id", "—")
    now_msk = datetime.now(_MSK).strftime("%d.%m.%Y %H:%M МСК")
    created_raw = str(lead.get("created_at") or "")[:19].replace("T", " ")

    company = html_lib.escape(str(lead.get("company_name") or "Уточняется"))
    inn = html_lib.escape(str(lead.get("client_inn") or "Уточняется при контакте"))
    contact = html_lib.escape(str(lead.get("contact") or "—"))
    uname = html_lib.escape(str(lead.get("tg_username") or ""))
    contact_full = f"{contact} (@{uname})" if uname and f"@{uname}" not in contact else contact

    amount = lead.get("amount")
    cur = html_lib.escape(str(lead.get("currency") or "CNY"))
    deal_str = f"{float(amount):,.0f} {cur}".replace(",", " ") if amount else "Уточняется"
    tax_mode = html_lib.escape(str(lead.get("tax_mode") or "osno22"))
    comment = html_lib.escape(str(lead.get("comment") or "—"))
    utm = html_lib.escape(str(lead.get("utm_source") or "direct"))

    return (
        "📤 <b>КАРТОЧКА ФИКСАЦИИ ЛИДА (ИНН) · VedBoten</b>\n"
        "<i>(Приложение № 2 к Агентскому договору · RevShare 24 мес.)</i>\n\n"
        f"• <b>ID в CRM VedBoten:</b> <code>Lead #{lid}</code>\n"
        f"• <b>Дата/время фиксации:</b> <code>{now_msk}</code>"
        + (f" (заявка от {html_lib.escape(created_raw)})" if created_raw else "")
        + "\n"
        f"• <b>Клиент (ООО/ИП):</b> <b>{company}</b>\n"
        f"• <b>ИНН клиента:</b> <code>{inn}</code>\n"
        f"• <b>Налоговый режим:</b> {tax_mode}\n"
        f"• <b>Контактное лицо:</b> {contact_full}\n"
        f"• <b>Запрос / параметры:</b> <b>{deal_str}</b>\n"
        f"• <b>Комментарий / маршрут / банк КНР:</b> {comment}\n"
        f"• <b>Источник (внутр.):</b> <code>{utm}</code>\n\n"
        "⏱ <b>Срок проверки уникальности:</b> 24 рабочих часа с момента отправки "
        "(п. 3.2–3.3 Агентского договора). При отсутствии мотивированного отказа с подтверждением "
        "оплаченной сделки за последние 6 мес. ИНН считается закреплённым за VedBoten на 24 мес."
    )
