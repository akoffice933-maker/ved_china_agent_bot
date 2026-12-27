"""Экспертный движок правил 2026: подбор контура и офлайн-ответы без LLM API."""
from __future__ import annotations

import re
from dataclasses import dataclass

from core.calculator import (
    ChannelCode,
    QuoteInput,
    TaxMode,
    calculate_import_quote,
    fmt_pct,
    fmt_rub,
)
from core.cbr_rates import RatesSnapshot
from core.knowledge_base import FAQ_ITEMS


@dataclass
class Recommendation:
    contour_code: str       # "bank_a" | "agent_osno" | "agent_usn" | "crypto_v" | "manual"
    title: str
    risk_level: str         # "low" | "medium" | "high"
    summary: str
    action_items: list[str]
    warnings: list[str]


def recommend_payment_contour(
    tnved_group: str = "clean",     # "clean" | "dual" | "sanct"
    china_bank: str = "big4",       # "vtb" | "regional" | "big4"
    tax_mode: TaxMode = "osno22",
    amount_rub: float = 5_000_000.0,
    need_speed: bool = False,
) -> Recommendation:
    """Подбирает оптимальный официальный контур (А / Б / В) с учётом всех рисков 2026 г."""
    warnings: list[str] = []
    actions: list[str] = []

    if amount_rub >= 3_000_000:
        actions.append("Поставить ВЭД-контракт на учёт (УНК) в уполномоченном банке РФ (Инструкция № 181-И).")

    if tax_mode in ("usn_exempt", "usn5", "usn7"):
        warnings.append(
            "На УСН «без НДС» и 5%/7% ввозной НДС 22% на ФТС всё равно платится и идёт в себестоимость (Дт 41)."
        )
    if tax_mode == "art150":
        actions.append("Подготовить документы для освобождения от ввозного НДС по ст. 150 НК РФ до подачи ДТ.")

    if tnved_group == "sanct":
        return Recommendation(
            contour_code="manual",
            title="Требуется индивидуальная юридическая проверка (санкционный риск)",
            risk_level="high",
            summary=(
                "Обычные банки КНР и «чистые» субагенты отклоняют подсанкционные коды ТН ВЭД. "
                "Использование A7A5 несёт критический риск OFAC TCO (01.10.2026), блокировки USDT и отказа банка."
            ),
            action_items=[
                "Провести профильный санкционный аудит кода ТН ВЭД и конечного получателя.",
                "Не смешивать такие платежи с основным «белым» контуром ООО РФ.",
            ],
            warnings=warnings + ["Высокий риск вторичных санкций и блокировки средств на транзите."],
        )

    if tnved_group == "clean" and china_bank == "vtb":
        actions.extend([
            "Отправить прямой платёж в CNY строго по коридору ВТБ РФ → ВТБ Шанхай (CNAPS 767290000018).",
            "Проверить, что счёт китайского поставщика открыт именно в ВТБ Шанхай (вывод в госбанки КНР ICBC/BoC/CCB/Ping An часто разворачивают через 30–40 дн.).",
            "Держать резервный договор с платёжным/экспортным агентом с расчётом внутри материкового КНР (Контур Б).",
        ])
        warnings.append(
            "ВТБ Шанхай в SDN OFAC с июня 2024 г.: связка «ВТБ — Гонконг» НЕ работает (только прямой материковый Китай в CNY)."
        )
        return Recommendation(
            contour_code="bank_a",
            title="Контур А · Прямой платёж в CNY (ВТБ → ВТБ Шанхай)",
            risk_level="low",
            summary=(
                "Самый экономичный маршрут, но только если у поставщика счёт в самом ВТБ Шанхай (без Гонконга и госбанков Big 4): "
                "комиссия от 200 тыс. CNY с 01.10.2026 ≈ 1%, нет агентского НДС (ст. 149 НК) и рисков 3-го лица на ФТС."
            ),
            action_items=actions,
            warnings=warnings,
        )

    if tnved_group == "clean" and china_bank == "regional" and not need_speed:
        actions.extend([
            "Согласовать конкретный банк-получатель КНР с региональным банком РФ (прямой корсчёт / CIPS).",
            "Убедиться, что код ТН ВЭД не входит в внутренние стоп-листы банка.",
        ])
        return Recommendation(
            contour_code="bank_a",
            title="Контур А · Региональный банк РФ / CIPS",
            risk_level="low",
            summary=(
                "Прямой CNY-платёж минуя долларовый клиринг и агентскую комиссию; "
                "безупречный Метод 1 на таможне."
            ),
            action_items=actions,
            warnings=warnings,
        )

    # Default workhorse: Contour B (choose OSNO vs USN agent based on client VAT regime!)
    if tax_mode in ("osno22", "osno10", "art150"):
        contour = "agent_osno"
        title = "Контур Б · ООО «Платёжный агент РФ» на ОСНО (+НДС 22% к вычету)"
        summary = (
            "Оптимальный маршрут для госбанков КНР (ICBC/BoC/CCB) и чувствительных ТН ВЭД 84/85/90: "
            "срок 1–3 раб. дня, входной НДС 22% с комиссии принимается к вычету по счёту-фактуре."
        )
    else:
        contour = "agent_usn"
        title = "Контур Б · ООО «Платёжный агент РФ» на УСН (0% НДС на комиссию)"
        summary = (
            "Для импортёра без вычета НДС агент на УСН экономит 22% с суммы вознаграждения "
            "(сравнивайте итоговую ставку All-in вместе со спредом к курсу ЦБ!)."
        )

    actions.extend([
        "Подписать допсоглашение к ВЭД-контракту о платеже третьему лицу (ВС РФ № 303-ЭС26-8542).",
        "Проверить субагента и плательщика по OFAC SDN / FinCEN Alert (строго вне A7 Network!).",
        "Выбирать агента с расчётом внутри материкового КНР (CNAPS CNY) или неттингом — избегать транзитного SWIFT из Гонконга (задержки 2–4 недели и возвраты).",
        "В отчёте агента (ст. 1008 ГК) разделить: транзит, курс. разницу, банковские комиссии и вознаграждение.",
        "Сверить инвойс под правила SAFE КНР (печать, CNAPS 12 знаков, совпадение суммы и товара).",
    ])
    warnings.append(
        "Осторожно с «гонконгскими прокладками»: прямые SWIFT-платежи Гонконг → материковый КНР с российским следом в 2026 г. часто висят 3–4 недели на проверке SAFE/KYC и возвращаются."
    )
    if amount_rub >= 20_000_000 and need_speed:
        warnings.append(
            "Как быстрый резерв на крупных суммах можно рассмотреть Контур В (ФЗ № 282-ФЗ, USDT/USDC → 3-я страна → фиат CNY, без A7A5)."
        )
    return Recommendation(
        contour_code=contour,
        title=title,
        risk_level="low",
        summary=summary,
        action_items=actions,
        warnings=warnings,
    )


def match_faq_offline(text: str) -> str | None:
    """Находит релевантный ответ из базы знаний по ключевым словам (без LLM)."""
    q = text.lower()
    best_key = None
    best_score = 0
    for key, item in FAQ_ITEMS.items():
        kws = item["keywords"].split()
        score = sum(1 for kw in kws if kw in q)
        if score > best_score:
            best_score = score
            best_key = key
    if best_key and best_score >= 1:
        return FAQ_ITEMS[best_key]["answer"]
    return None


def try_quick_calc_offline(text: str, rates: RatesSnapshot) -> str | None:
    """Пытается распознать быстрый текстовый запрос вроде '500000 юаней без ндс' или '100k usd осно'."""
    low = text.lower().replace(",", ".")
    # Поиск суммы (поддерживает 500000, 500 000, 500к, 1.5 млн)
    m = re.search(r"(\d[\d\s]*(?:\.\d+)?)\s*(млн|м|к|k|тыс)?", low)
    if not m:
        return None
    val_str = m.group(1).replace(" ", "")
    try:
        amount = float(val_str)
    except ValueError:
        return None
    mult = (m.group(2) or "").strip()
    if mult in ("млн", "м"):
        amount *= 1_000_000
    elif mult in ("к", "k", "тыс"):
        amount *= 1_000
    if amount < 100:
        return None

    # Определение валюты
    currency = None
    if any(w in low for w in ("cny", "юан", "¥", "rmb")):
        currency = "CNY"
    elif any(w in low for w in ("usd", "доллар", "$", "бакс")):
        currency = "USD"
    elif any(w in low for w in ("eur", "евро", "€")):
        currency = "EUR"
    elif any(w in low for w in ("rub", "руб", "₽")):
        currency = "RUB"
    if currency is None:
        return None

    # Режим НДС
    if "150" in low:
        tax_mode: TaxMode = "art150"
        tax_lbl = "ОСНО + льгота ст. 150 НК (0% ввоз)"
    elif any(w in low for w in ("без ндс", "усн 5", "5%", "усн 7", "7%", "усн")):
        tax_mode = "usn_exempt"
        tax_lbl = "УСН «без НДС» / 5–7% (ввозной 22% без вычета)"
    elif "10%" in low:
        tax_mode = "osno10"
        tax_lbl = "ОСНО / льготный НДС 10%"
    else:
        tax_mode = "osno22"
        tax_lbl = "ОСНО (НДС 22% к вычету)"

    channel: ChannelCode = "agent_usn" if tax_mode == "usn_exempt" else "agent_osno"
    fx = rates.rate_for(currency)
    res = calculate_import_quote(
        QuoteInput(
            amount=amount,
            currency=currency,
            fx_rate=fx,
            channel=channel,
            tax_mode=tax_mode,
            freight_rub=0.0,
            duty_pct=10.0,
        )
    )
    amount_fmt = f"{amount:,.0f}".replace(",", "\u00a0")
    return (
        f"⚡ <b>Быстрый предварительный расчёт</b> ({tax_lbl})\n"
        f"Инвойс: <b>{amount_fmt} {currency}</b> × {fx:.4f} ₽ (ЦБ {rates.date}) = <b>{fmt_rub(res.goods_rub)}</b>\n"
        f"• Спред FX (1,0%): {fmt_rub(res.spread_rub)}\n"
        f"• Комиссия агента (2,5%): {fmt_rub(res.fee_net_rub)}\n"
        f"• НДС на комиссию: {fmt_rub(res.agent_vat_rub)}\n"
        f"• Пошлина (усл. 10%, без доставки): {fmt_rub(res.duty_rub)}\n"
        f"• Ввозной НДС ({int(res.import_vat_rate_pct)}%): {fmt_rub(res.import_vat_rub)}\n"
        f"• <b>Cash-out (всего):</b> <b>{fmt_rub(res.cash_out_rub)}</b>\n"
        f"• <b>Чистая себестоимость:</b> <b>{fmt_rub(res.net_cost_rub)}</b> (плат. нагрузка {fmt_pct(res.pay_infra_pct)})\n"
        f"• УНК (181-И): {'<b>ОБЯЗАТЕЛЕН</b> (≥ 3 млн ₽)' if res.need_unk else 'не требуется (&lt; 3 млн ₽)'}\n\n"
        "<i>Для точного расчёта с доставкой, кодом ТН ВЭД и скачивания КП (.docx) нажмите «🧮 Расчёт партии / КП».</i>"
    )
