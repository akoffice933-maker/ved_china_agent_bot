"""Клавиатуры главного меню и inline-шагов Telegram-бота."""
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    WebAppInfo,
)

BTN_CALC = "🧮 Расчёт платежа (КП)"
BTN_LOGISTICS = "🚢 Доставка и таможня"
BTN_LINK = "🔗 Расчёт по ссылке"
BTN_COMPARE = "🔎 Цены РФ и 1688"
BTN_UNIT = "📊 Прибыль WB / Ozon"
BTN_CONTOUR = "🧭 Подобрать маршрут"
BTN_BREAKEVEN = "⚖️ 5% / 7% vs НДС 22%"
BTN_FOREIGN = "⚠️ Агент-нерезидент (148/161)"
BTN_DOCS = "📄 Оговорки и документы"
BTN_RATES = "💱 Курсы ЦБ РФ"
BTN_PARTNERS = "🤝 5 экспорт-партнёров КНР"
BTN_LEAD = "📞 Оставить заявку"
BTN_ADMIN = "💼 Маржа агента (админ)"

MAIN_MENU_BUTTONS: frozenset[str] = frozenset({
    BTN_CALC,
    BTN_LOGISTICS,
    BTN_LINK,
    BTN_COMPARE,
    BTN_UNIT,
    BTN_CONTOUR,
    BTN_BREAKEVEN,
    BTN_FOREIGN,
    BTN_DOCS,
    BTN_RATES,
    BTN_PARTNERS,
    BTN_LEAD,
    BTN_ADMIN,
})


def main_menu_kb(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text=BTN_LINK), KeyboardButton(text=BTN_LOGISTICS)],
        [KeyboardButton(text=BTN_COMPARE), KeyboardButton(text=BTN_UNIT)],
        [KeyboardButton(text=BTN_CALC), KeyboardButton(text=BTN_CONTOUR)],
        [KeyboardButton(text=BTN_BREAKEVEN), KeyboardButton(text=BTN_FOREIGN)],
        [KeyboardButton(text=BTN_DOCS), KeyboardButton(text=BTN_RATES)],
        [KeyboardButton(text=BTN_PARTNERS), KeyboardButton(text=BTN_LEAD)],
    ]
    if is_admin:
        rows.append([KeyboardButton(text=BTN_ADMIN)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def link_result_kb(tax_mode: str = "osno22") -> InlineKeyboardMarkup:
    toggle_label = "🔁 Пересчитать на УСН (б/в)" if tax_mode in ("osno22", "osno10", "art150") else "🔁 Пересчитать на ОСНО 22%"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🤝 Расчёт через 5 экспорт-партнёров КНР", callback_data="ptr:open")],
        [InlineKeyboardButton(text="📊 Прибыль на WB / Ozon (юнит-экономика)", callback_data="ue:open")],
        [InlineKeyboardButton(text="🔎 Найти лучшую цену (РФ WB/Ozon и 1688)", callback_data="cmp:open")],
        [InlineKeyboardButton(text=toggle_label, callback_data="lnk:toggle_tax")],
        [InlineKeyboardButton(text="✏️ Уточнить цену / кол-во / вес", callback_data="lnk:refine")],
        [InlineKeyboardButton(text="📄 Скачать КП + схему (.docx)", callback_data="lnk:docx")],
        [InlineKeyboardButton(text="📞 Оставить заявку на этот товар", callback_data="lnk:lead")],
    ])


def cancel_kb(label: str = "❌ Отмена") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data="fsm:cancel")],
    ])


def webapp_inline_kb(webapp_url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌐 Открыть Веб-калькулятор (Mini App)", web_app=WebAppInfo(url=webapp_url))],
    ])


def logistics_profiles_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Рассчитать свою партию", callback_data="logp:custom")],
        [InlineKeyboardButton(text="🤝 Расчёт через 5 экспорт-партнёров КНР", callback_data="ptr:open")],
        [InlineKeyboardButton(text="📦 Малый 500 кг (электроника, 200k CNY)", callback_data="logp:small_500kg")],
        [InlineKeyboardButton(text="📊 Эталон LCL 1,5 т (500k CNY)", callback_data="logp:lcl_500k")],
        [InlineKeyboardButton(text="🚢 FCL 40'HQ 18 т (2,0 млн CNY)", callback_data="logp:fcl_40hq")],
        [InlineKeyboardButton(text="📋 Сборы ПП № 1638 + ЧЗ + СПОТ", callback_data="logp:refs")],
    ])


def logistics_custom_result_kb(tax_mode: str = "osno22") -> InlineKeyboardMarkup:
    toggle_label = "🔁 Пересчитать на УСН (б/в)" if tax_mode in ("osno22", "osno10", "art150") else "🔁 Пересчитать на ОСНО 22%"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🤝 Сравнить 5 экспорт-партнёров КНР", callback_data="ptr:open")],
        [InlineKeyboardButton(text="📊 Прибыль на WB / Ozon (юнит-экономика)", callback_data="ue:open")],
        [InlineKeyboardButton(text=toggle_label, callback_data="logc:toggle_tax")],
        [InlineKeyboardButton(text="✏️ Изменить параметры партии", callback_data="logc:edit")],
        [InlineKeyboardButton(text="📞 Оставить заявку на расчёт", callback_data="logc:lead")],
    ])


def currency_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🇨🇳 CNY (юань)", callback_data="cur:CNY"),
            InlineKeyboardButton(text="🇺🇸 USD (доллар)", callback_data="cur:USD"),
            InlineKeyboardButton(text="🇪🇺 EUR (евро)", callback_data="cur:EUR"),
        ],
        [InlineKeyboardButton(text="🇷🇺 RUB (рубль)", callback_data="cur:RUB")],
    ])


def tax_mode_kb(prefix: str = "tax") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="ОСНО · НДС 22% (с вычетом)", callback_data=f"{prefix}:osno22")],
        [InlineKeyboardButton(text="ОСНО · НДС 10% (льготные товары)", callback_data=f"{prefix}:osno10")],
        [InlineKeyboardButton(text="УСН до 20 млн (освобожд. ст. 145)", callback_data=f"{prefix}:usn_exempt")],
        [
            InlineKeyboardButton(text="УСН 5% (без вычета)", callback_data=f"{prefix}:usn5"),
            InlineKeyboardButton(text="УСН 7% (без вычета)", callback_data=f"{prefix}:usn7"),
        ],
        [InlineKeyboardButton(text="ОСНО · ст. 150 НК (0% ввозн. НДС)", callback_data=f"{prefix}:art150")],
    ])


def freight_presets_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="0 ₽", callback_data="fr:0"),
            InlineKeyboardButton(text="200 000 ₽", callback_data="fr:200000"),
            InlineKeyboardButton(text="400 000 ₽", callback_data="fr:400000"),
        ],
        [
            InlineKeyboardButton(text="600 000 ₽", callback_data="fr:600000"),
            InlineKeyboardButton(text="1 000 000 ₽", callback_data="fr:1000000"),
        ],
    ])


def duty_presets_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="0%", callback_data="dt:0"),
            InlineKeyboardButton(text="5%", callback_data="dt:5"),
            InlineKeyboardButton(text="10%", callback_data="dt:10"),
            InlineKeyboardButton(text="15%", callback_data="dt:15"),
            InlineKeyboardButton(text="20%", callback_data="dt:20"),
        ]
    ])


def tnved_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🟢 Гражданский товар (не двойное)", callback_data="tn:clean")],
        [InlineKeyboardButton(text="🟡 Гр. 84/85/90, станки, электроника", callback_data="tn:dual")],
        [InlineKeyboardButton(text="🔴 Двойного назначения / санкции ЕС-США", callback_data="tn:sanct")],
    ])


def china_bank_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="ВТБ Шанхай / Куньлунь / спец. банк", callback_data="cb:vtb")],
        [InlineKeyboardButton(text="Региональный банк КНР (rural/city)", callback_data="cb:regional")],
        [InlineKeyboardButton(text="ICBC / CCB / BOC / ABC (Big 4)", callback_data="cb:big4")],
    ])


def quote_actions_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🤝 Расчёт через 5 экспорт-партнёров КНР", callback_data="ptr:open")],
        [
            InlineKeyboardButton(text="📄 Скачать КП (.docx)", callback_data="doc:kp"),
            InlineKeyboardButton(text="📋 Отчёт ст. 1008 (.docx)", callback_data="doc:report"),
        ],
        [InlineKeyboardButton(text="📞 Запросить точный курс / заявку", callback_data="lead:from_quote")],
    ])


def post_calc_cta_kb(include_custom_logistics: bool = False) -> InlineKeyboardMarkup:
    """Универсальный блок CTA после аналитических расчётов — исключает тупики в воронке."""
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="🤝 Сравнить 5 экспорт-партнёров КНР", callback_data="ptr:open")],
        [InlineKeyboardButton(text="📊 Прибыль на WB / Ozon (юнит-экономика)", callback_data="ue:open")],
    ]
    if include_custom_logistics:
        rows.append([InlineKeyboardButton(text="✏️ Рассчитать свою партию", callback_data="logp:custom")])
    rows.append([InlineKeyboardButton(text="📞 Оставить заявку на сделку", callback_data="lead:from_quote")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_lead_alert_kb(lead_id: int) -> InlineKeyboardMarkup:
    """Быстрые CRM-кнопки прямо под уведомлением админу о новой заявке."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"📋 Карточка заявки #{lead_id}", callback_data=f"adm:lead:{lead_id}"),
            InlineKeyboardButton(text="🤝 Фиксация ИНН партнёру", callback_data=f"adm:card:{lead_id}"),
        ]
    ])


def docs_menu_kb(webapp_url: str = "https://ved-china-agent-bot.vercel.app") -> InlineKeyboardMarkup:
    esign_url = webapp_url.rstrip("/") + "/?tab=esign"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✍️ Подписание ЭЦП (3 стороны + наш договор)", web_app=WebAppInfo(url=esign_url))],
        [InlineKeyboardButton(text="📄 01. Договор платёжного агента (.docx)", callback_data="ctr:payment_agent")],
        [InlineKeyboardButton(text="🚢 02. Договор белой логистики ДТЭ (.docx)", callback_data="ctr:logistics_dte")],
        [InlineKeyboardButton(text="🛃 03. Договор таможенного брокера (.docx)", callback_data="ctr:customs_broker")],
        [InlineKeyboardButton(text="📦 04. Белый выкуп 1688 (НДС 22%, .docx)", callback_data="ctr:white_buyout")],
        [InlineKeyboardButton(text="🛡 05. Договор сертификации ФСА (.docx)", callback_data="ctr:certification")],
        [InlineKeyboardButton(text="🤝 06. Партнёрский RevShare 24 мес. (.docx)", callback_data="ctr:partner_revshare")],
        [InlineKeyboardButton(text="1️⃣ Оговорка о 3-м лице (текст)", callback_data="cl:third_party")],
        [InlineKeyboardButton(text="2️⃣ Оговорка в агентский договор РФ", callback_data="cl:agency_rf")],
        [InlineKeyboardButton(text="3️⃣ Оговорка ФЗ № 282-ФЗ (крипто → КНР)", callback_data="cl:crypto_282")],
        [InlineKeyboardButton(text="✅ Предплатёжный чеклист (10 пунктов)", callback_data="cl:checklist")],
    ])


def sales_type_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="B2B (покупателям нужен входной НДС 22%)", callback_data="st:b2b")],
        [InlineKeyboardButton(text="B2C / маркетплейсы (цена P фиксирована)", callback_data="st:b2c")],
    ])


def usn_object_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="УСН «Доходы − Расходы» 15%", callback_data="uo:dr15")],
        [InlineKeyboardButton(text="УСН «Доходы» 6%", callback_data="uo:d6")],
    ])


LEAD_STATUS_LABELS: dict[str, str] = {
    "new": "🆕 Новая",
    "in_progress": "⏳ В работе",
    "won": "✅ Сделка",
    "paid": "💰 Комиссия оплачена",
    "lost": "❌ Отказ",
}


def admin_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 Последние заявки (CRM)", callback_data="adm:leads")],
        [InlineKeyboardButton(text="🤝 Партнёрская сводка (UTM / RevShare)", callback_data="adm:partners")],
        [InlineKeyboardButton(text="🧮 Калькулятор маржи агента", callback_data="adm:margin")],
        [InlineKeyboardButton(text="📊 Статистика заявок и расчётов", callback_data="adm:stats")],
        [InlineKeyboardButton(text="📥 Выгрузить заявки (CSV)", callback_data="adm:csv")],
    ])


def admin_leads_list_kb(leads: list[dict]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for lead in leads[:10]:
        lid = lead.get("id")
        st = str(lead.get("status") or "new")
        icon = {"new": "🆕", "in_progress": "⏳", "won": "✅", "paid": "💰", "lost": "❌"}.get(st, "•")
        label_name = str(lead.get("company_name") or lead.get("contact") or "Без имени")[:26]
        rows.append([
            InlineKeyboardButton(text=f"{icon} #{lid} · {label_name}", callback_data=f"adm:lead:{lid}")
        ])
    rows.append([InlineKeyboardButton(text="🔄 Обновить список", callback_data="adm:leads")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_lead_detail_kb(lead_id: int, current_status: str) -> InlineKeyboardMarkup:
    statuses = [
        ("new", "🆕 Новая"),
        ("in_progress", "⏳ В работе"),
        ("won", "✅ Сделка"),
        ("paid", "💰 Оплачено"),
        ("lost", "❌ Отказ"),
    ]
    btn_row1 = []
    btn_row2 = []
    btn_row3 = []
    for idx, (code, label) in enumerate(statuses):
        txt = f"[{label}]" if code == current_status else label
        btn = InlineKeyboardButton(text=txt, callback_data=f"adm:st:{lead_id}:{code}")
        if idx < 2:
            btn_row1.append(btn)
        elif idx < 4:
            btn_row2.append(btn)
        else:
            btn_row3.append(btn)
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📤 Карточка фиксации ИНН (партнёру)", callback_data=f"adm:card:{lead_id}")],
        btn_row1,
        btn_row2,
        btn_row3,
        [InlineKeyboardButton(text="⬅️ К списку заявок", callback_data="adm:leads")],
    ])
