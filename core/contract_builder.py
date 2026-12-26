"""Декларативный конструктор ВЭД-договоров 2026 года на базе GitHub OSS:
- `elapouya/python-docx-template` (docxtpl)
- `pallets/jinja` (Jinja2 SandboxedEnvironment — защита от SSTI)
- `python-openxml/python-docx`
- Модель условных защитных оговорок в стиле `accordproject/cicero`

Генерирует готовые к подписанию .docx договоры с автоподстановкой реквизитов,
живого курса ЦБ РФ, расчёта НДС 22%/УСН и включаемых защитных оговорок 2026 г.
"""
from __future__ import annotations

import io
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from docxtpl import DocxTemplate
from jinja2.sandbox import SandboxedEnvironment

from core.calculator import TAX_META, fmt_rub

_MSK = timezone(timedelta(hours=3))
_TPL_DIR = Path(__file__).resolve().parent.parent / "templates" / "contracts"

CONTRACT_CATALOG: list[dict[str, Any]] = [
    {
        "id": "payment_agent",
        "template_file": "01_payment_agent.docx",
        "filename_prefix": "Dogovor_Platezhnogo_Agenta_CN_2026",
        "short": "Платёжный агент (РФ→КНР)",
        "title": "Агентский договор на международные расчёты (РФ → КНР)",
        "badge": "ст. 1005 ГК · НДС 22% · ст. 40 ТК ЕАЭС",
        "description": "С защитной оговоркой ст. 40 ТК ЕАЭС, разделением транзитной базы (без НДС), двуязычным RU/EN доп. о 3-м лице и Отчётом ст. 1008 ГК РФ.",
        "counterparty_label": "Платёжный агент (ООО РФ)",
        "default_fee_pct": 2.5,
        "clauses": [
            {"key": "include_st40", "label": "Защитная оговорка ст. 40 ТК ЕАЭС (ВС РФ № 303-ЭС26-8542)", "default": True},
            {"key": "include_third_party_ru_en", "label": "Двуязычное (RU/EN) доп. соглашение о 3-м лице (ст. 313 ГК)", "default": True},
        ],
    },
    {
        "id": "logistics_dte",
        "template_file": "02_logistics_dte.docx",
        "filename_prefix": "Dogovor_Transportnoy_Ekspedicii_CN_RF_2026",
        "short": "Белая логистика (ДТЭ)",
        "title": "Договор международной транспортной экспедиции (КНР → РФ)",
        "badge": "ФЗ № 87-ФЗ · НДС 0% · СПОТ ЕАЭС",
        "description": "Обязательная разбивка фрахта до/после границы ЕАЭС (экономия пошлины и НДС 22%), страхование по инвойсу и условия СПОТ ЕАЭС.",
        "counterparty_label": "Логистическая компания / Экспедитор",
        "default_fee_pct": 0.0,
        "clauses": [
            {"key": "include_spot", "label": "Раздел СПОТ ЕАЭС (ФЗ № 101-ФЗ, данные ТС за 5 дн., КБК ОП НДС)", "default": True},
        ],
    },
    {
        "id": "customs_broker",
        "template_file": "03_customs_broker.docx",
        "filename_prefix": "Dogovor_Tamozhennogo_Predstavitelya_2026",
        "short": "Таможенный брокер (ФТС)",
        "title": "Договор на услуги таможенного представителя (Реестр ФТС)",
        "badge": "ст. 401–405 ТК ЕАЭС · ПП № 1638 · ЕЛС",
        "description": "Подача ДТ за ЭЦП брокера с прямой уплатой пошлин, сбора 73 860 ₽ и ввозного НДС 22% с ЕЛС клиента для 100% вычета НДС.",
        "counterparty_label": "Таможенный представитель (Реестр ФТС)",
        "default_fee_pct": 0.0,
        "clauses": [
            {"key": "include_cz", "label": "Контроль маркировки «Честный ЗНАК» (0,61 ₽/код с НДС 22%)", "default": True},
        ],
    },
    {
        "id": "white_buyout",
        "template_file": "04_white_buyout_supply.docx",
        "filename_prefix": "Dogovor_Postavki_Belyy_Vykup_RF_NDS22_2026",
        "short": "Белый выкуп 1688 (НДС 22%)",
        "title": "Договор поставки «Белый выкуп под ключ» (1688 / Alipay → РФ)",
        "badge": "Гл. 30 ГК · УПД с НДС 22% · № ДТ · WB/Ozon",
        "description": "Для селлеров и ООО без ВЭД-отдела: оплата в рублях в РФ, УПД с НДС 22%, номер ДТ в графе 11 и передача кодов ЧЗ через ЭДО.",
        "counterparty_label": "Импортёр-Поставщик РФ (на ОСНО 22%)",
        "default_fee_pct": 5.0,
        "clauses": [
            {"key": "include_cz", "label": "Передача кодов «Честного ЗНАКа» в электронном УПД по ЭДО", "default": True},
        ],
    },
    {
        "id": "certification",
        "template_file": "05_certification_fsa.docx",
        "filename_prefix": "Dogovor_Sertifikacii_EAEU_FSA_2026",
        "short": "Сертификация (ФСА / ДС / СС)",
        "title": "Договор на оценку соответствия (ДС / СС ЕАЭС / СГР)",
        "badge": "Реестр ФСА · Реальные ПИ · ст. 14.44 КоАП",
        "description": "Гарантия реальных испытаний в аккредитованной лаборатории, ввоз образцов для ГТД и ответственность за отзыв сертификата.",
        "counterparty_label": "Орган / Центр сертификации",
        "default_fee_pct": 0.0,
        "clauses": [
            {"key": "include_fsa_guarantee", "label": "Гарантия анти-аннулирования ФСА (перевыпуск или возврат 100%)", "default": True},
        ],
    },
    {
        "id": "partner_revshare",
        "template_file": "06_partner_revshare.docx",
        "filename_prefix": "Agent_Dogovor_Partner_RevShare_24m_2026",
        "short": "Партнёрский RevShare 24 мес.",
        "title": "Партнёрский агентский договор VedBoten (ИНН + RevShare 24 мес.)",
        "badge": "Фиксация ИНН 24 ч. · Survival Clause · ЭДО",
        "description": "Договор между вами (платформа VedBoten) и ВЭД-оператором на привлечение клиентов с закреплением ИНН и RevShare на 24 мес.",
        "counterparty_label": "ВЭД-оператор / Партнёр (Принципал)",
        "default_fee_pct": 0.4,
        "clauses": [],
    },
]

_CATALOG_BY_ID: dict[str, dict[str, Any]] = {item["id"]: item for item in CONTRACT_CATALOG}


def _clean_text(val: Any, fallback: str, max_len: int = 180) -> str:
    s = str(val or "").strip()
    # Удаляем потенциальные Jinja-разделители из пользовательского ввода (дополнительный слой поверх SandboxedEnvironment)
    s = s.replace("{{", "").replace("}}", "").replace("{%", "").replace("%}", "")
    s = re.sub(r"[\r\n\t]+", " ", s).strip()
    return s[:max_len] if s else fallback


def render_contract_docx(
    contract_id: str,
    params: dict[str, Any],
    *,
    fx_rate: float = 12.2364,
    rates_date: str = "26.12.2026",
) -> tuple[str, bytes, list[str]]:
    """Рендерит выбранный .docx договор через docxtpl + Jinja2 SandboxedEnvironment.

    Возвращает `(filename, docx_bytes, applied_clauses)`.
    """
    meta = _CATALOG_BY_ID.get(contract_id)
    if not meta:
        raise ValueError(f"Неизвестный тип договора: {contract_id}")

    tpl_path = _TPL_DIR / meta["template_file"]
    if not tpl_path.is_file():
        raise FileNotFoundError(f"Шаблон договора не найден: {tpl_path}")

    currency = str(params.get("currency") or "CNY").upper()
    if currency not in {"CNY", "USD", "EUR", "RUB"}:
        currency = "CNY"
    try:
        amount = max(0.0, min(1_000_000_000.0, float(params.get("amount") or 500_000.0)))
    except (TypeError, ValueError):
        amount = 500_000.0

    tax_mode = str(params.get("tax_mode") or "osno22")
    if tax_mode not in TAX_META:
        tax_mode = "osno22"
    is_osno = tax_mode in ("osno22", "osno10", "art150")

    try:
        agent_fee_pct = max(0.0, min(50.0, float(params.get("agent_fee_pct", meta["default_fee_pct"]))))
    except (TypeError, ValueError):
        agent_fee_pct = float(meta["default_fee_pct"])

    try:
        fx_spread_pct = max(0.0, min(10.0, float(params.get("fx_spread_pct", 1.0))))
    except (TypeError, ValueError):
        fx_spread_pct = 1.0

    eff_rate = 1.0 if currency == "RUB" else fx_rate * (1.0 + fx_spread_pct / 100.0)
    goods_rub = amount * (1.0 if currency == "RUB" else fx_rate)
    transit_rub = amount * eff_rate
    fee_net = transit_rub * (agent_fee_pct / 100.0)
    agent_vat = fee_net * 0.22 if is_osno else 0.0
    fee_gross = fee_net + agent_vat
    total_payable = transit_rub + fee_gross

    need_unk = goods_rub >= 3_000_000.0
    unk_clause = (
        "Поскольку сумма контракта составляет ≥ 3 млн ₽, Принципал ставит ВЭД-контракт на учёт в банке (УНК, Инструкция ЦБ № 181-И)."
        if need_unk
        else "Постановка контракта на учёт (УНК) требуется при достижении общей суммы контракта 3 млн ₽ (Инструкция ЦБ № 181-И)."
    )
    vat_clause = (
        f"На агентское вознаграждение начисляется НДС 22% ({fmt_rub(agent_vat)}), выставляется УПД/счёт-фактура для вычета Принципала."
        if is_osno
        else "Вознаграждение Агента НДС не облагается (применение УСН по ст. 145 НК РФ)."
    )

    # Условные защитные оговорки (Accord-стиль)
    clauses_ctx: dict[str, bool] = {}
    applied_clauses: list[str] = []
    for cl in meta["clauses"]:
        key = cl["key"]
        val = bool(params.get(key, cl["default"]))
        clauses_ctx[key] = val
        if val:
            applied_clauses.append(cl["label"])

    now_msk = datetime.now(_MSK)
    contract_date = _clean_text(params.get("contract_date"), now_msk.strftime("«%d» %m.%Y г."), 40)
    contract_num = _clean_text(params.get("contract_number"), f"{now_msk.strftime('%d%m')}/2026-ВД", 40)

    context: dict[str, Any] = {
        "city": _clean_text(params.get("city"), "Москва", 60),
        "contract_date": contract_date,
        "contract_number": contract_num,
        "client_name": _clean_text(params.get("client_name"), "[ООО «Импорт-Трейд»]"),
        "client_inn": _clean_text(re.sub(r"\D+", "", str(params.get("client_inn") or "")), "[____________]", 12),
        "client_director": _clean_text(params.get("client_director"), "[Генеральный директор Ф.И.О.]"),
        "counterparty_name": _clean_text(params.get("counterparty_name"), f"[{meta['counterparty_label']}]"),
        "counterparty_inn": _clean_text(re.sub(r"\D+", "", str(params.get("counterparty_inn") or "")), "[____________]", 12),
        "counterparty_director": _clean_text(params.get("counterparty_director"), "[Генеральный директор Ф.И.О.]"),
        "china_bank": _clean_text(params.get("china_bank"), "ICBC / Bank of China (КНР)", 100),
        "goods_description": _clean_text(params.get("goods_description"), "товары гражданского назначения (согласно Спецификации/Инвойсу)", 160),
        "tax_mode_label": TAX_META[tax_mode]["label"],
        "vat_badge": "НДС 22% (ОСНО)" if is_osno else "УСН (без НДС)",
        "vat_clause": vat_clause,
        "unk_clause": unk_clause,
        "currency": currency,
        "amount_fmt": f"{amount:,.2f}".replace(",", " ").replace(".00", ""),
        "rates_date": rates_date,
        "fx_rate_fmt": f"{fx_rate:.4f}",
        "fx_spread_pct": f"{fx_spread_pct:.2f}".rstrip("0").rstrip("."),
        "effective_rate_fmt": f"{eff_rate:.4f}",
        "agent_fee_pct": f"{agent_fee_pct:.2f}".rstrip("0").rstrip("."),
        "goods_rub_fmt": fmt_rub(goods_rub),
        "transit_rub_fmt": fmt_rub(transit_rub),
        "fee_net_fmt": fmt_rub(fee_net),
        "agent_vat_fmt": fmt_rub(agent_vat),
        "fee_gross_fmt": fmt_rub(fee_gross),
        "total_payable_fmt": fmt_rub(total_payable),
        **clauses_ctx,
    }

    doc = DocxTemplate(str(tpl_path))
    jinja_env = SandboxedEnvironment(autoescape=True)
    doc.render(context, jinja_env=jinja_env)

    buf = io.BytesIO()
    doc.save(buf)
    filename = f"{meta['filename_prefix']}.docx"
    return filename, buf.getvalue(), applied_clauses
