"""Шорт-лист проверенных B2B-партнёров (экспортный агент в КНР + белая доставка в РФ, 2026).

Единый источник правды для Telegram-бота (@Vedboten_bot), REST API (/api/web),
веб-калькулятора и 3-стороннего подписания ЭЦП (Плательщик ↔ VedBoten ↔ Партнёр).
"""
from __future__ import annotations

import html
from typing import Any

from core.calculator import fmt_rub
from core.link_scheme import _estimate_freight_usd
from core.logistics import LandedCostInput, RouteCode, calculate_landed_cost

EXPORT_PARTNERS: list[dict[str, Any]] = [
    {
        "id": "whiteroute",
        "rank": 1,
        "name": "WhiteRoute (ООО «ВАЙТРОАД»)",
        "short": "WhiteRoute · Иу / 1688",
        "legal_name": "ООО «ВАЙТРОАД»",
        "inn": "9718294459",
        "fts_license": "Партнёрская сеть брокеров ФТС",
        "cn_hubs": "Иу, Гуанчжоу, Шэньчжэнь (своя компания-экспортёр КНР)",
        "contract_modes": "Под свой контракт (УПД с НДС 22% в РФ) или под контракт клиента",
        "contract_scheme": "Под свой контракт (УПД с НДС 22% в РФ) или под контракт клиента",
        "buyout_fee_pct": 4.0,
        "fx_spread_pct": 1.0,
        "broker_dt_rub": 20_000.0,
        "broker_fee_rub": 20_000.0,
        "cn_export_doc_usd": 180.0,
        "min_order_usd": 2_000.0,
        "revshare_pct": 0.5,
        "vedboten_revshare_pct": 0.5,
        "best_for": "Выкуп с 1688 (Иу / Гуанчжоу), селлеры WB/Ozon, маркировка ЧЗ в КНР",
        "website": "https://whiteroute.ru/uslugi/belaya-dostavka-iz-kitaya/",
        "url": "https://whiteroute.ru/uslugi/belaya-dostavka-iz-kitaya/",
        "contact": "@White_Route_logistic",
        "telegram": "@White_Route_logistic",
        "pros": [
            "Собственная компания-экспортёр и склады в Иу / Гуанчжоу / Шэньчжэне",
            "Быстрый выкуп 1688 + фотоотчёт + наклейка Честного ЗНАКа в КНР",
            "Подходит под УПД с НДС 22% или прямой контракт клиента",
        ],
        "tags": ["1688", "yiwu", "wb_ozon", "white_buyout"],
    },
    {
        "id": "logs",
        "rank": 2,
        "name": "Log-S (Логистика Сибири)",
        "short": "Log-S · Реестр ФТС №1168",
        "legal_name": "ООО «Логистика Сибири» (Log-S)",
        "inn": "",
        "fts_license": "Реестр таможенных представителей ФТС № 1168",
        "cn_hubs": "Собственный агент и склад консолидации в КНР (1688 / Taobao / Alibaba)",
        "contract_modes": "Прямой ВЭД-контракт на клиента (вычет НДС 22% по ДТ) или контракт агента",
        "contract_scheme": "Прямой ВЭД-контракт на клиента (вычет НДС 22% по ДТ) или контракт агента",
        "buyout_fee_pct": 3.0,
        "fx_spread_pct": 1.0,
        "broker_dt_rub": 22_000.0,
        "broker_fee_rub": 22_000.0,
        "cn_export_doc_usd": 200.0,
        "min_order_usd": 3_000.0,
        "revshare_pct": 0.4,
        "vedboten_revshare_pct": 0.4,
        "best_for": "Регулярный белый опт с 1688 на ООО (ОСНО 22%), прямой вычет НДС по ДТ",
        "website": "https://log-s.com/dostavka-s-1688",
        "url": "https://log-s.com/dostavka-s-1688",
        "contact": "log-s.com",
        "telegram": "",
        "pros": [
            "Лицензия таможенного представителя ФТС № 1168 (прямая подача ДТ)",
            "Свой экспортный агент и склад консолидации под 1688 / Taobao / Alibaba",
            "Чистый вычет ввозного НДС 22% напрямую на ООО РФ",
        ],
        "tags": ["1688", "fts_broker", "osno22"],
    },
    {
        "id": "rupoint",
        "rank": 3,
        "name": "Ру-Поинт (Шанхай экспорт)",
        "short": "Ру-Поинт · ФТС №1676",
        "legal_name": "ООО «Ру-Поинт»",
        "inn": "",
        "fts_license": "Реестр таможенных представителей ФТС № 1676",
        "cn_hubs": "Партнёрская трейдинговая компания в Шанхае с экспортной лицензией",
        "contract_modes": "Внешнеторговый контракт + экспортный инвойс КНР + сертификация ЕАЭС",
        "contract_scheme": "Внешнеторговый контракт + экспортный инвойс КНР + сертификация ЕАЭС",
        "buyout_fee_pct": 3.5,
        "fx_spread_pct": 0.9,
        "broker_dt_rub": 25_000.0,
        "broker_fee_rub": 25_000.0,
        "cn_export_doc_usd": 220.0,
        "min_order_usd": 5_000.0,
        "revshare_pct": 0.4,
        "vedboten_revshare_pct": 0.4,
        "best_for": "Строгий комплаенс без КТС (совпадение инвойса, пакинга, платежа и ДТ)",
        "website": "https://ru-point.ru/articles/dostavka-iz-kitaja/belyj-import-iz-kitaja-kak-dogovoritsja-s-fabrikoj-i-pravilno-oformit-dokumenty/",
        "url": "https://ru-point.ru/articles/dostavka-iz-kitaja/belyj-import-iz-kitaja-kak-dogovoritsja-s-fabrikoj-i-pravilno-oformit-dokumenty/",
        "contact": "ru-point.ru",
        "telegram": "",
        "pros": [
            "Лицензия таможенного представителя ФТС № 1676 от 27.09.2023",
            "Партнёрская трейдинговая компания в Шанхае с экспортной лицензией",
            "Минимальный риск КТС за счёт сверки инвойса, пакинга и платёжки",
        ],
        "tags": ["shanghai", "fts_broker", "compliance"],
    },
    {
        "id": "dtod",
        "rank": 4,
        "name": "Транссертико (dtod.ru)",
        "short": "Транссертико · Сертификация",
        "legal_name": "ООО «Транссертико»",
        "inn": "",
        "fts_license": "Аутсорсинг ВЭД + таможенное оформление и сертификация",
        "cn_hubs": "Оплата в юанях со своего китайского счёта на фабрику + сборные/FCL",
        "contract_modes": "Агентский договор РФ + прямой контракт/инвойс с заводом + ДС/СС ЕАЭС",
        "contract_scheme": "Агентский договор РФ + прямой контракт/инвойс с заводом + ДС/СС ЕАЭС",
        "buyout_fee_pct": 3.5,
        "fx_spread_pct": 1.0,
        "broker_dt_rub": 24_000.0,
        "broker_fee_rub": 24_000.0,
        "cn_export_doc_usd": 200.0,
        "min_order_usd": 3_000.0,
        "revshare_pct": 0.4,
        "vedboten_revshare_pct": 0.4,
        "best_for": "Товары со сложной сертификацией (ДС/СС ЕАЭС, протоколы, ЭП завода)",
        "website": "https://www.dtod.ru/service/belyj-vvoz-tovarov-iz-kitaya-v-rossiyu/",
        "url": "https://www.dtod.ru/service/belyj-vvoz-tovarov-iz-kitaya-v-rossiyu/",
        "contact": "dtod.ru",
        "telegram": "",
        "pros": [
            "Оплата CNY со своего китайского счёта напрямую фабрике без экспорт-права",
            "Сильная экспертиза по ДС/СС ТР ТС, СГР и проверке ТН ВЭД до отгрузки",
            "Аутсорсинг ВЭД под агентский договор РФ",
        ],
        "tags": ["certification", "equipment", "agency"],
    },
    {
        "id": "selby_impos",
        "rank": 5,
        "name": "Selby Agency / IMPOS TRADE",
        "short": "Selby / IMPOS · Торг. дом",
        "legal_name": "Selby Agency / IMPOS TRADE (Торговый дом ВЭД)",
        "inn": "",
        "fts_license": "Китайский торговый дом (эксп. лицензия) + платёжный агент",
        "cn_hubs": "Торговый дом в материковом КНР (внутренний CNAPS CNY) + неттинг / шлюзы ОАЭ и ЦА",
        "contract_modes": "Под контракт клиента или под контракт торгового дома РФ (УПД НДС 22%)",
        "contract_scheme": "Под контракт клиента или под контракт торгового дома РФ (УПД НДС 22%)",
        "buyout_fee_pct": 2.5,
        "fx_spread_pct": 0.9,
        "broker_dt_rub": 25_000.0,
        "broker_fee_rub": 25_000.0,
        "cn_export_doc_usd": 250.0,
        "min_order_usd": 10_000.0,
        "revshare_pct": 0.35,
        "vedboten_revshare_pct": 0.35,
        "best_for": "Крупные партии (контейнеры 20'/40'HQ, станки, оборудование, УНК ≥ 3 млн ₽)",
        "website": "https://impostrade.ru/services/belaja-dostavka-iz-kitaja/",
        "url": "https://impostrade.ru/services/belaja-dostavka-iz-kitaja/",
        "contact": "impostrade.ru / selbyagency.ru",
        "telegram": "",
        "pros": [
            "Самая низкая ставка выкупа/экспорта (2,5%) на крупные контейнерные партии",
            "B2B-экспертиза по станкам, линиям и промышленному оборудованию",
            "Официальная ДТ, инвойс, CMR и полный вычет НДС 22% на ОСНО",
        ],
        "tags": ["fcl", "equipment", "low_fee"],
    },
]

PARTNERS_BY_ID: dict[str, dict[str, Any]] = {p["id"]: p for p in EXPORT_PARTNERS}


def calculate_partner_quotes(
    *,
    amount_cny: float,
    cny_rate: float,
    usd_rate: float,
    weight_kg: float = 1500.0,
    volume_m3: float = 6.0,
    units: int = 1000,
    duty_pct: float = 10.0,
    tax_mode: str = "osno22",
    route: RouteCode = "direct_rail",
    is_radioelectronics: bool = False,
    requires_cz: bool = False,
    freight_total_usd: float | None = None,
) -> list[dict[str, Any]]:
    """Считает стоимость ввоза «под ключ» по каждому из 5 экспорт-партнёров КНР."""
    eff_freight_usd = (
        freight_total_usd
        if freight_total_usd is not None and freight_total_usd > 0
        else _estimate_freight_usd(route, weight_kg, volume_m3)
    )
    order_usd = (amount_cny * cny_rate) / max(0.01, usd_rate)
    results: list[dict[str, Any]] = []
    for p in EXPORT_PARTNERS:
        cn_export_doc_usd = float(p["cn_export_doc_usd"])
        cn_export_doc_rub = cn_export_doc_usd * usd_rate
        inp = LandedCostInput(
            amount_cny=amount_cny,
            cny_rate=cny_rate,
            usd_rate=usd_rate,
            route=route,
            tax_mode=tax_mode,  # type: ignore[arg-type]
            weight_kg=max(1.0, weight_kg),
            volume_m3=max(0.05, volume_m3),
            units=max(1, units),
            duty_pct=duty_pct,
            freight_total_usd=eff_freight_usd + cn_export_doc_usd,
            agent_fee_pct=float(p["buyout_fee_pct"]),
            fx_spread_pct=float(p["fx_spread_pct"]),
            broker_dt_rub=float(p["broker_dt_rub"]),
            is_radioelectronics=is_radioelectronics,
            requires_cz=requires_cz,
        )
        res = calculate_landed_cost(inp)
        revshare_rub = res.goods_rub * (float(p["revshare_pct"]) / 100.0)
        cz_total_rub = res.cz_codes_rub + res.cz_label_rub
        results.append({
            "partner_id": p["id"],
            "rank": int(p["rank"]),
            "name": p["name"],
            "short": p["short"],
            "legal_name": p["legal_name"],
            "inn": p["inn"],
            "fts_license": p["fts_license"],
            "cn_hubs": p["cn_hubs"],
            "contract_modes": p["contract_modes"],
            "contract_scheme": p["contract_scheme"],
            "best_for": p["best_for"],
            "website": p["website"],
            "url": p["url"],
            "contact": p["contact"],
            "telegram": p["telegram"],
            "pros": p["pros"],
            "buyout_fee_pct": float(p["buyout_fee_pct"]),
            "fx_spread_pct": float(p["fx_spread_pct"]),
            "broker_fee_rub": float(p["broker_fee_rub"]),
            "cn_export_doc_usd": cn_export_doc_usd,
            "cn_export_doc_rub": round(cn_export_doc_rub, 2),
            "min_order_usd": float(p["min_order_usd"]),
            "below_min_order": order_usd < float(p["min_order_usd"]),
            "revshare_pct": float(p["revshare_pct"]),
            "vedboten_revshare_pct": float(p["vedboten_revshare_pct"]),
            "revshare_rub": round(revshare_rub, 2),
            "vedboten_revshare_rub": round(revshare_rub, 2),
            "route": route,
            "days_range": res.days_range,
            "goods_rub": round(res.goods_rub, 2),
            "buyout_fee_rub": round(res.agent_fee_net_rub, 2),
            "fx_spread_rub": round(res.fx_spread_rub, 2),
            "freight_total_rub": round(res.freight_total_rub, 2),
            "duty_rub": round(res.duty_rub, 2),
            "customs_fee_rub": round(res.customs_fee_rub, 2),
            "import_vat_rub": round(res.import_vat_rub, 2),
            "cz_total_rub": round(cz_total_rub, 2),
            "cash_out_rub": round(res.cash_out_rub, 2),
            "net_landed_cost_rub": round(res.net_landed_cost_rub, 2),
            "cost_per_unit_rub": round(res.cost_per_unit_rub, 2),
            "cost_per_kg_rub": round(res.cost_per_kg_rub, 2),
            "cash_per_unit_rub": round(res.cash_out_rub / max(1, units), 2),
            "overhead_pct": round(res.overhead_pct_of_goods, 1),
        })

    # Сортируем по чистой себестоимости и помечаем лучшего по цене
    results.sort(key=lambda x: x["net_landed_cost_rub"])
    for idx, item in enumerate(results):
        item["is_cheapest"] = idx == 0
        item["is_best_net"] = idx == 0
    return results


def format_partners_comparison_html(
    quotes: list[dict[str, Any]],
    *,
    title: str,
    amount_cny: float,
    units: int,
    weight_kg: float,
    volume_m3: float,
    tax_mode: str,
    rates_date: str,
) -> str:
    """Форматирует сравнительную таблицу 5 экспорт-партнёров КНР для Telegram-бота."""
    tax_lbl = "ОСНО (НДС 22% к вычету)" if tax_mode in ("osno22", "osno10", "art150") else "УСН (без вычета НДС)"
    lines = [
        "🤝 <b>Расчёт через шорт-лист экспорт-партнёров КНР (официальный контракт + инвойс)</b>",
        f"📦 Партия: <b>{html.escape(title)}</b>",
        f"💰 Товар: <code>{amount_cny:,.0f} ¥</code> | {units:,} шт. | {weight_kg:,.0f} кг / {volume_m3:.2f} м³ | {tax_lbl} (ЦБ {rates_date})\n",
    ]
    for idx, q in enumerate(quotes, start=1):
        star = " 🏆 <i>мин. себест.</i>" if q["is_cheapest"] else ""
        min_warn = f" ⚠️ <i>мин. от ${q['min_order_usd']:,.0f}</i>" if q.get("below_min_order") else ""
        lines.append(
            f"<b>{idx}. {html.escape(q['name'])}</b>{star}{min_warn}\n"
            f"   • {html.escape(q['fts_license'])}\n"
            f"   • Выкуп/экспорт: <code>{q['buyout_fee_pct']:.1f}%</code> | Cash-out: <code>{fmt_rub(q['cash_out_rub'])}</code>\n"
            f"   • Чистая себест.: <b>{fmt_rub(q['net_landed_cost_rub'])}</b> "
            f"(<code>{q['cost_per_unit_rub']:,.2f} ₽/шт.</code>)"
        )
    lines.append(
        "\n👇 <i>Нажмите на партнёра ниже, чтобы посмотреть карточку (ИНН, склады КНР, схему контракта) "
        "и сразу перейти к 3-стороннему подписанию ЭЦП с нашим агентским договором!</i>"
    )
    return "\n".join(lines)


def format_partner_card_html(q: dict[str, Any], *, units: int | None = None, tax_mode: str = "osno22") -> str:
    inn_line = f"ИНН: <code>{html.escape(q['inn'])}</code>" if q["inn"] else "ИНН: <i>запрашивается при активации тендера</i>"
    min_note = (
        f"\n⚠️ <i>Ориентир мин. партии у оператора: от ${q['min_order_usd']:,.0f}.</i>"
        if q.get("below_min_order")
        else ""
    )
    return (
        f"🏢 <b>{html.escape(q['name'])}</b>\n"
        f"📜 {html.escape(q['fts_license'])} | {inn_line}\n\n"
        f"🇨🇳 <b>Контур в КНР:</b> {html.escape(q['cn_hubs'])}\n"
        f"📑 <b>Контракт / Инвойс:</b> {html.escape(q['contract_modes'])}\n"
        f"🎯 <b>Сильная сторона:</b> {html.escape(q['best_for'])}{min_note}\n\n"
        f"💰 <b>Расчёт вашей партии (2026):</b>\n"
        f"• Товар по ЦБ: <code>{fmt_rub(q['goods_rub'])}</code>\n"
        f"• Выкуп/экспорт в КНР: <code>{q['buyout_fee_pct']:.1f}%</code> ({fmt_rub(q['buyout_fee_rub'])}) + спред {q['fx_spread_pct']:.1f}%\n"
        f"• Фрахт + экспорт КНР ({q['days_range']}): <code>{fmt_rub(q['freight_total_rub'])}</code>\n"
        f"• Пошлина + сбор ПП № 1638: <code>{fmt_rub(q['duty_rub'] + q['customs_fee_rub'])}</code>\n"
        f"• Ввозной НДС 22%: <code>{fmt_rub(q['import_vat_rub'])}</code>\n"
        f"• <b>Итого Cash-Out:</b> <code>{fmt_rub(q['cash_out_rub'])}</code> ({q['cash_per_unit_rub']:,.2f} ₽/шт.)\n"
        f"• <b>Чистая себест. (после вычета):</b> <b>{fmt_rub(q['net_landed_cost_rub'])}</b> ({q['cost_per_unit_rub']:,.2f} ₽/шт.)\n"
        f"• Партнёрский RevShare VedBoten: <code>{q['vedboten_revshare_pct']:.2f}%</code> ({fmt_rub(q['vedboten_revshare_rub'])})\n\n"
        f"🌐 Контакт партнёра: {html.escape(q['contact'])}\n"
        f"👇 <i>Откройте 3-стороннее подписание ЭЦП — наш Партнёрский агентский договор уже будет вшит в пакет!</i>"
    )
