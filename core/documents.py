"""Генерация клиентских КП (.docx), Отчёта агента по ст. 1008 ГК РФ (.docx), оговорок и чеклиста."""
from __future__ import annotations

import io
from datetime import datetime

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

from config import settings
from core.calculator import QuoteResult, fmt_pct, fmt_rub

NAVY = RGBColor(0x0F, 0x27, 0x44)
SLATE = RGBColor(0x47, 0x55, 0x69)
EMERALD = RGBColor(0x04, 0x78, 0x57)
CRIMSON = RGBColor(0xB9, 0x1C, 0x1C)

CLAUSES = {
    "third_party": (
        "1. Оговорка о платеже через 3-е лицо (в ВЭД-контракт с поставщиком КНР / допсоглашение)",
        "Стороны согласовали, что обязательства Покупателя по оплате Товара по настоящему Контракту "
        "(Инвойсу №___ от ___) могут быть исполнены третьим лицом (платёжным агентом / уполномоченным субагентом), "
        "действующим по поручению и за счёт Покупателя (ст. 313, гл. 52 ГК РФ), с перечислением денежных средств "
        "в валюте цены Контракта (CNY) на расчётный счёт Продавца либо иного получателя, прямо указанного "
        "в письменной платёжной инструкции Продавца. Обязательство Покупателя считается исполненным в полном объёме "
        "с момента зачисления средств на счёт Продавца и предоставления Продавцом письменного подтверждения "
        "получения платежа с указанием номера Контракта и Инвойса.",
    ),
    "agency_rf": (
        "2. Оговорка в агентский договор РФ (защита НДС 22% и ст. 40 ТК ЕАЭС)",
        "Агент действует исключительно по поручению и в интересах Принципала (Покупателя), оказывая самостоятельную "
        "финансово-расчётную услугу по организации исполнения платёжного обязательства Принципала перед иностранным "
        "поставщиком и не представляя интересы Продавца. В Отчёте Агента (ст. 1008 ГК РФ) раздельно отражаются: "
        "(а) транзитная сумма Продавцу; (б) фактическая курсовая разница (возмещаемый расход, не являющийся "
        "вознаграждением); (в) документально подтверждённые банковские комиссии; (г) сумма вознаграждения Агента "
        "с выделением НДС по ставке 22% (сверх / в том числе — указать явно) либо ссылкой на ст. 145 НК РФ "
        "(для агента на УСН). Агент гарантирует, что привлекаемые субагенты и счета не включены в санкционные "
        "перечни OFAC SDN / FinCEN (включая A7 Network / Old Vector).",
    ),
    "crypto_282": (
        "3. Оговорка для цифровых расчётов (Контур В, ФЗ № 282-ФЗ, через 3-ю страну)",
        "В соответствии с Федеральным законом РФ от 04.08.2026 № 282-ФЗ оплата в пользу Посредника в третьей "
        "юрисдикции осуществляется в цифровом инструменте [USDT / USDC] в сети [TRC-20 / ERC-20] с адреса-идентификатора "
        "Покупателя [адрес] на адрес Посредника [адрес]. Цена товара в Контракте и ДТ сохраняется в фиатной валюте "
        "(CNY). Курс пересчёта фиксируется по [источник котировки, дата/время UTC]. Момент исполнения — [N] подтверждений "
        "сети и передача TxID. Посредник обязуется в срок до [2] рабочих дней перевести эквивалент в фиатных юанях "
        "(CNY) на счёт Продавца в КНР и предоставить SWIFT-подтверждение, а при отказе банка-получателя — вернуть актив "
        "на исходный адрес Покупателя за вычетом согласованной комиссии сети.",
    ),
}

COMPLIANCE_CHECKLIST_TEXT = (
    "✅ <b>Предплатёжный комплаенс-чеклист (ООО РФ → КНР, 2026):</b>\n\n"
    "1. Скрининг агента, субагента, директора и бенефициаров по OFAC SDN / ЕС / FinCEN (≠ A7 Network, Old Vector).\n"
    "2. Проверка кода ТН ВЭД: группы 84, 85, 90 + проверка льготы ст. 150 НК РФ.\n"
    "3. Сверка режима НДС ООО и агента (вычет на ОСНО/22% vs себестоимость на УСН ≤20 млн, 5%/7%).\n"
    "4. Если агент — нерезидент: исключить из предмета «консалтинг / юруслуги / IT» (защита от 22/122 по ст. 148/161 НК).\n"
    "5. Инвойс под правила SAFE КНР: бланк фабрики, печать, CNAPS 12 знаков, SWIFT, совпадение суммы.\n"
    "6. Защита от BEC-подмены реквизитов: подтверждение счёта по независимому каналу (видеозвонок).\n"
    "7. Допсоглашение о платеже 3-му лицу + письмо-инструкция фабрики (ВС РФ № 303-ЭС26-8542).\n"
    "8. УНК (181-И) при контракте ≥ 3 млн ₽ + согласование закрывающих документов с банком РФ.\n"
    "9. KYT-скрининг кошельков (для Контура В — отсутствие связей с A7A5, Grinex, Garantex).\n"
    "10. Аванс на ЕЛС ФТС (НДС 22% + пошлина) + передача документов в банк в срок <b>15 раб. дней</b>."
)


def _shade_cell(cell, fill_hex: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tcPr.append(shd)


def _set_table_borders(table, color: str = "CBD5E1") -> None:
    tblPr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for name in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{name}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color)
        borders.append(el)
    tblPr.append(borders)


def _set_base_margins(doc: Document) -> None:
    for sec in doc.sections:
        sec.top_margin = Cm(1.6)
        sec.bottom_margin = Cm(1.5)
        sec.left_margin = Cm(1.8)
        sec.right_margin = Cm(1.6)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10)
    normal.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)


def _add_header_bar(doc: Document, title: str, subtitle: str) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    cell = tbl.cell(0, 0)
    cell.width = Cm(17.6)
    _shade_cell(cell, "0F2744")
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(2)
    r1 = p.add_run(title)
    r1.bold = True
    r1.font.size = Pt(14)
    r1.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    p2 = cell.add_paragraph()
    p2.paragraph_format.space_after = Pt(4)
    r2 = p2.add_run(subtitle)
    r2.font.size = Pt(9.5)
    r2.font.color.rgb = RGBColor(0xBF, 0xDB, 0xFE)


def _kv_table(doc: Document, rows: list[tuple[str, str, bool]]) -> None:
    tbl = doc.add_table(rows=len(rows), cols=2)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(tbl)
    for idx, (k, v, bold) in enumerate(rows):
        c0, c1 = tbl.cell(idx, 0), tbl.cell(idx, 1)
        c0.width, c1.width = Cm(11.4), Cm(6.2)
        if bold:
            _shade_cell(c0, "EFF6FF")
            _shade_cell(c1, "EFF6FF")
        elif idx % 2 == 1:
            _shade_cell(c0, "F8FAFC")
            _shade_cell(c1, "F8FAFC")
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_before = Pt(2)
        p0.paragraph_format.space_after = Pt(2)
        rk = p0.add_run(k)
        rk.font.size = Pt(9.5)
        rk.bold = bold
        p1 = c1.paragraphs[0]
        p1.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p1.paragraph_format.space_before = Pt(2)
        p1.paragraph_format.space_after = Pt(2)
        rv = p1.add_run(v)
        rv.font.size = Pt(9.5)
        rv.bold = bold
        if bold:
            rv.font.color.rgb = NAVY


def build_quote_docx(
    res: QuoteResult,
    comparison: list[tuple[str, QuoteResult]] | None = None,
    client_name: str = "Уважаемый клиент",
    recommendation_title: str = "",
) -> bytes:
    """Генерирует брендированное Коммерческое предложение (.docx) для отправки клиенту в Telegram."""
    doc = Document()
    _set_base_margins(doc)
    today = datetime.now().strftime("%d.%m.%Y")

    _add_header_bar(
        doc,
        f"КОММЕРЧЕСКОЕ ПРЕДЛОЖЕНИЕ · {settings.company_name}",
        f"Расчёт трансграничного платежа ООО РФ → Китай  |  Дата: {today}  |  ИНН {settings.company_inn}",
    )

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    r = p.add_run(f"Получатель: {client_name}")
    r.bold = True
    r.font.size = Pt(10.5)
    r.font.color.rgb = NAVY

    p_sum = doc.add_paragraph()
    p_sum.add_run(
        f"Сумма инвойса: {res.input.amount:,.2f} {res.input.currency}  |  "
        f"Курс ЦБ РФ: {res.input.fx_rate:.4f} ₽  |  "
        f"Пошлина: {res.input.duty_pct:.1f}%  |  "
        f"Режим НДС: {res.input.tax_mode}"
    ).font.size = Pt(9.5)

    if recommendation_title:
        pr = doc.add_paragraph()
        rr = pr.add_run(f"Рекомендуемый маршрут: {recommendation_title}")
        rr.bold = True
        rr.font.color.rgb = EMERALD

    h1 = doc.add_paragraph()
    h1.paragraph_format.space_before = Pt(6)
    h1.paragraph_format.space_after = Pt(4)
    hr = h1.add_run("1. Детализация расчёта партии и налоговой нагрузки (в рублях РФ)")
    hr.bold = True
    hr.font.size = Pt(11)
    hr.font.color.rgb = NAVY

    vat_status = "к вычету" if res.deductible else "в себестоимость (Дт 41)"
    rows = [
        (f"Стоимость товара по курсу ЦБ ({res.input.amount:,.0f} {res.input.currency})", fmt_rub(res.goods_rub), False),
        (f"Курсовой спред при конвертации ({fmt_pct(res.input.fx_spread_pct, 1)})", fmt_rub(res.spread_rub), False),
        (f"Вознаграждение платёжного канала (без НДС, {fmt_pct(res.input.agent_fee_pct, 1)})", fmt_rub(res.fee_net_rub), False),
        ("НДС 22% на вознаграждение агента РФ", fmt_rub(res.agent_vat_rub), False),
        ("Доставка до границы ЕАЭС и страховка", fmt_rub(res.freight_rub), False),
        ("Таможенная стоимость (Метод 1)", fmt_rub(res.customs_value_rub), True),
        (f"Ввозная таможенная пошлина ({fmt_pct(res.input.duty_pct, 1)})", fmt_rub(res.duty_rub), False),
        (f"Ввозной НДС на ФТС ({int(res.import_vat_rate_pct)}%, {vat_status})", fmt_rub(res.import_vat_rub), False),
        ("Таможенный сбор (справочно)", fmt_rub(res.customs_fee_rub), False),
        ("ИТОГО кассовый отток (Cash-out до вычета НДС)", fmt_rub(res.cash_out_rub), True),
        ("Возмещаемый НДС (к вычету в книге покупок)", fmt_rub(res.recoverable_vat_rub), False),
        ("ЧИСТАЯ СЕБЕСТОИМОСТЬ ПАРТИИ", fmt_rub(res.net_cost_rub), True),
        ("Невозвратные затраты на платёж (% от инвойса)", f"{fmt_rub(res.pay_infra_nonrecov_rub)} ({fmt_pct(res.pay_infra_pct)})", False),
    ]
    _kv_table(doc, rows)

    if comparison:
        h2 = doc.add_paragraph()
        h2.paragraph_format.space_before = Pt(10)
        h2.paragraph_format.space_after = Pt(4)
        hr2 = h2.add_run("2. Сравнение альтернативных официальных каналов (А / Б / В)")
        hr2.bold = True
        hr2.font.size = Pt(11)
        hr2.font.color.rgb = NAVY

        ctbl = doc.add_table(rows=len(comparison) + 1, cols=5)
        ctbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        _set_table_borders(ctbl)
        headers = ["Контур", "Комис. + FX", "НДС агента", "Cash-out", "Чистая себест."]
        for j, htxt in enumerate(headers):
            c = ctbl.cell(0, j)
            _shade_cell(c, "0F2744")
            ph = c.paragraphs[0]
            rh = ph.add_run(htxt)
            rh.bold = True
            rh.font.size = Pt(8.5)
            rh.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            if j > 0:
                ph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        for i, (lbl, r_item) in enumerate(comparison, start=1):
            vals = [
                lbl,
                fmt_rub(r_item.fee_net_rub + r_item.spread_rub),
                fmt_rub(r_item.agent_vat_rub),
                fmt_rub(r_item.cash_out_rub),
                fmt_rub(r_item.net_cost_rub),
            ]
            for j, txt in enumerate(vals):
                c = ctbl.cell(i, j)
                if i % 2 == 0:
                    _shade_cell(c, "F8FAFC")
                pc = c.paragraphs[0]
                rc = pc.add_run(txt)
                rc.font.size = Pt(8.5)
                if j > 0:
                    pc.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                if j == 4:
                    rc.bold = True

    h3 = doc.add_paragraph()
    h3.paragraph_format.space_before = Pt(10)
    h3.paragraph_format.space_after = Pt(3)
    hr3 = h3.add_run("3. Ключевые налоговые и комплаенс-замечания")
    hr3.bold = True
    hr3.font.size = Pt(11)
    hr3.font.color.rgb = NAVY

    notes = [
        f"УНК (Инструкция ЦБ РФ № 181-И / Указание № 7489-У): {'ОБЯЗАТЕЛЕН (контракт ≥ 3 млн ₽).' if res.need_unk else 'не требуется при сумме контракта < 3 млн ₽.'}",
        "Закрывающий пакет: агентский договор (гл. 52 ГК РФ), отчёт агента (ст. 1008 ГК РФ) с раздельным выделением транзита/спреда/комиссий/вознаграждения, SWIFT, письмо поставщика КНР (ВС РФ № 303-ЭС26-8542).",
        f"Риск ст. 40 ТК ЕАЭС (если комиссия попадёт в ТС): +{fmt_rub(res.st40_delta_duty_rub)} пошлины и +{fmt_rub(res.st40_delta_vat_rub)} ввозного НДС." if res.st40_delta_duty_rub > 0 else "При прямом банковском платеже риск ст. 40 ТК ЕАЭС отсутствует.",
        "Схема НЕ использует подсанкционный токен A7A5 / сеть A7 Network (OFAC TCO от 01.10.2026).",
    ]
    if res.vat_cash_gap_cost_rub > 0:
        notes.append(
            f"Ориентир стоимости «кассового разрыва» по ввозному НДС за {res.input.vat_hold_months:.0f} мес. "
            f"(при КС ЦБ {fmt_pct(res.input.key_rate_pct, 1)}): ≈ {fmt_rub(res.vat_cash_gap_cost_rub)}."
        )
    for n in notes:
        pn = doc.add_paragraph(style="List Bullet")
        pn.paragraph_format.space_after = Pt(2)
        pn.add_run(n).font.size = Pt(9)

    pf = doc.add_paragraph()
    pf.paragraph_format.space_before = Pt(12)
    rf = pf.add_run(
        f"Расчёт носит предварительный справочный характер и не является публичной офертой. "
        f"Фиксация курса и комиссии — на дату заявки. Контакт менеджера: {settings.company_contact}"
    )
    rf.font.size = Pt(8.5)
    rf.font.color.rgb = SLATE

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_agent_report_docx(
    res: QuoteResult,
    contract_no: str = "___/2026",
    invoice_no: str = "INV-___",
    principal_name: str = "ООО «Принципал»",
    supplier_name: str = "Китайский поставщик (KNR Co., Ltd.)",
) -> bytes:
    """Генерирует проект Отчёта агента по ст. 1008 ГК РФ (.docx) с правильной разбивкой НДС."""
    doc = Document()
    _set_base_margins(doc)
    today = datetime.now().strftime("%d.%m.%Y")

    _add_header_bar(
        doc,
        "ОТЧЁТ АГЕНТА № ___ (ПРОЕКТ · ст. 1008 ГК РФ)",
        f"К агентскому договору № {contract_no} от «__» ________ 2026 г.  |  Дата составления: {today}",
    )

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.add_run(
        f"Агент: {settings.company_name} (ИНН {settings.company_inn}), действующий исключительно "
        f"по поручению и в интересах Принципала ({principal_name}), оказал самостоятельную "
        f"финансово-расчётную услугу по организации оплаты в пользу иностранного поставщика {supplier_name} "
        f"по ВЭД-контракту № {contract_no}, инвойс № {invoice_no} (сумма: {res.input.amount:,.2f} {res.input.currency})."
    ).font.size = Pt(9.5)

    vat_label = "ДА (22%, сч.-ф. №___)" if res.agent_vat_rub > 0 else "НЕТ (ст. 145 НК РФ / УСН)"
    rows = [
        ("1. Транзитные денежные средства, перечисленные Продавцу (по курсу ЦБ)", fmt_rub(res.goods_rub), False),
        ("2. Фактическая курсовая разница (возмещаемый расход, БЕЗ НДС)", fmt_rub(res.spread_rub), False),
        ("3. Документально подтверждённые банковские комиссии (возмещаемые, БЕЗ НДС)", "0\u00a0₽ (по авизо банка)", False),
        ("4. Вознаграждение Агента (без НДС)", fmt_rub(res.fee_net_rub), False),
        (f"5. НДС с вознаграждения Агента — {vat_label}", fmt_rub(res.agent_vat_rub), False),
        ("ИТОГО ПО ОТЧЁТУ (подлежит зачёту из перечисленного аванса)", fmt_rub(res.goods_rub + res.spread_rub + res.fee_net_rub + res.agent_vat_rub), True),
    ]
    _kv_table(doc, rows)

    pa = doc.add_paragraph()
    pa.paragraph_format.space_before = Pt(8)
    ra = pa.add_run("Приложения к отчёту агента:")
    ra.bold = True
    ra.font.size = Pt(9.5)
    for item in [
        "Копия платёжного поручения / SWIFT-сообщения о зачислении средств Поставщику.",
        "Письменное подтверждение Поставщика КНР о получении оплаты и зачёте обязательств по инвойсу.",
        "Расчёт фактического курса конвертации и банковские авизо (при наличии удержанных комиссий).",
        "Акт оказанных услуг и счёт-фактура на сумму вознаграждения Агента (п. 4–5 таблицы).",
    ]:
        pi = doc.add_paragraph(style="List Bullet")
        pi.paragraph_format.space_after = Pt(2)
        pi.add_run(item).font.size = Pt(9)

    psig = doc.add_table(rows=1, cols=2)
    psig.alignment = WD_TABLE_ALIGNMENT.CENTER
    c0, c1 = psig.cell(0, 0), psig.cell(0, 1)
    c0.paragraphs[0].add_run(f"\nАГЕНТ: {settings.company_name}\n\n______________________ / ____________ /\nМ.П.").font.size = Pt(9)
    c1.paragraphs[0].add_run(f"\nПРИНЦИПАЛ: {principal_name}\n\n______________________ / ____________ /\nМ.П.").font.size = Pt(9)

    pn = doc.add_paragraph()
    pn.paragraph_format.space_before = Pt(8)
    rn = pn.add_run(
        "Примечание: шаблон подготовлен автоматически для предварительной проверки бухгалтерией и юристом по ВЭД. "
        "Разделение строк 1–4 обязательно для защиты от доначисления НДС 22% на транзитную сумму и споров по ст. 40 ТК ЕАЭС."
    )
    rn.font.size = Pt(8)
    rn.font.color.rgb = CRIMSON

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def generate_product_scheme_docx(scheme, *, client_name: str = "Уважаемый клиент") -> bytes:
    """Генерирует брендированное КП + схему доставки/таможни (.docx) по ссылке на товар."""
    import html
    import re as _re
    from core.logistics import ROUTE_META

    doc = Document()
    _set_base_margins(doc)
    by_code = {r.route: r for r in scheme.routes}
    best = by_code[scheme.recommended_route]
    p = scheme.product

    tbl_hdr = doc.add_table(rows=1, cols=2)
    tbl_hdr.alignment = WD_TABLE_ALIGNMENT.CENTER
    c0, c1 = tbl_hdr.cell(0, 0), tbl_hdr.cell(0, 1)
    _shade_cell(c0, "0F2744")
    _shade_cell(c1, "0F2744")
    r0 = c0.paragraphs[0].add_run(f"{settings.company_name}\nИНН {settings.company_inn} · {settings.company_contact}")
    r0.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    r0.font.size = Pt(9.5)
    r0.bold = True
    p1 = c1.paragraphs[0]
    p1.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r1 = p1.add_run(f"КП + СХЕМА ПОСТАВКИ 2026\n{datetime.now().strftime('%d.%m.%Y')}")
    r1.font.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)
    r1.font.size = Pt(8.5)

    h = doc.add_paragraph()
    h.paragraph_format.space_before = Pt(10)
    rh = h.add_run("Расчёт полной цены с доставкой и таможней (РФ → Китай, 2026)")
    rh.font.size = Pt(14)
    rh.font.color.rgb = NAVY
    rh.bold = True

    sub = doc.add_paragraph()
    sub.add_run(
        f"Подготовлено для: {client_name}\n"
        f"Товар: {p.title or 'Товар по ссылке'} ({p.marketplace_label})\n"
        f"Ссылка: {p.url}"
    ).font.size = Pt(9)

    doc.add_heading("1. Параметры партии и нормативы 2026", level=2)
    tax_txt = "ОСНО 22% (с вычетом ввозного и агентского НДС)" if best.deductible else "УСН (без вычета ввозного НДС 22%)"
    t_par = doc.add_table(rows=0, cols=2)
    t_par.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(t_par)
    for k, v in [
        ("Категория / ориентир ТН ВЭД", f"{p.category_label} ({p.hs_hint})"),
        ("Партия и стоимость товара (инвойс)", f"{scheme.qty:,} шт. × {scheme.unit_price:g} {scheme.currency} = {fmt_rub(scheme.goods_rub)} ({scheme.amount_cny:,.0f} CNY)".replace(",", " ")),
        ("Вес брутто / объём партии", f"{scheme.total_weight_kg:,.1f} кг ({scheme.unit_weight_kg:g} кг/шт.) / {scheme.total_volume_m3:.2f} м³".replace(",", " ")),
        ("Курсы ЦБ РФ / КС ЦБ", f"CNY {scheme.cny_rate:.4f} ₽ · USD {scheme.usd_rate:.4f} ₽ · КС {scheme.key_rate_pct:.2f}%"),
        ("Режим НДС / Пошлина", f"{tax_txt} / {scheme.duty_pct:g}%"),
        ("Сбор ПП РФ № 1638 / Радиоэлектроника", f"{fmt_rub(best.customs_fee_rub)} / {'ДА (фикс. 73 860 ₽)' if scheme.is_radioelectronics else 'Нет'}"),
        ("«Честный ЗНАК» / Сертификация", f"{'ДА (' + fmt_rub(best.cz_codes_rub + best.cz_label_rub) + ')' if scheme.requires_cz else 'Нет'} / {p.cert_label} ({fmt_rub(scheme.cert_rub)})"),
        ("Рекомендуемый базис Инкотермс / УНК", f"{scheme.incoterms_pick} / {'ОБЯЗАТЕЛЕН (≥ 3 млн ₽)' if scheme.need_unk else 'Не требуется (< 3 млн ₽)'}"),
    ]:
        row = t_par.add_row().cells
        row[0].paragraphs[0].add_run(k).font.size = Pt(8.8)
        vr = row[1].paragraphs[0].add_run(v)
        vr.font.size = Pt(8.8)
        vr.bold = True

    doc.add_heading("2. Сравнение 5 официальных маршрутов (Landed Cost)", level=2)
    t = doc.add_table(rows=1, cols=7)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(t)
    headers = ["Маршрут", "Срок", "Фрахт, ₽", "ТС (Мет.1), ₽", "Пошл.+Сбор+НДС", "Итого (Net), ₽", "За 1 шт. / +%"]
    for i, htxt in enumerate(headers):
        cell = t.rows[0].cells[i]
        _shade_cell(cell, "0F2744")
        rr = cell.paragraphs[0].add_run(htxt)
        rr.bold = True
        rr.font.size = Pt(8)
        rr.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    for r in scheme.routes:
        row = t.add_row().cells
        is_best = r.route == scheme.recommended_route
        if is_best:
            for c in row:
                _shade_cell(c, "ECFDF5")
        vals = [
            ("★ " if is_best else "") + ROUTE_META[r.route]["short"],
            r.days_range,
            fmt_rub(r.freight_total_rub),
            fmt_rub(r.customs_value_rub),
            fmt_rub(r.duty_rub + r.customs_fee_rub + r.import_vat_rub),
            fmt_rub(r.net_landed_cost_rub),
            f"{fmt_rub(r.cost_per_unit_rub)} (+{fmt_pct(r.overhead_pct_of_goods, 1)})",
        ]
        for i, val in enumerate(vals):
            rr = row[i].paragraphs[0].add_run(val)
            rr.font.size = Pt(8)
            if is_best or i == 5:
                rr.bold = True

    pr = doc.add_paragraph()
    pr.paragraph_format.space_before = Pt(5)
    rr_rec = pr.add_run(f"Оптимальный маршрут: {ROUTE_META[best.route]['name']}. {scheme.recommendation_reason}")
    rr_rec.font.size = Pt(9)
    rr_rec.bold = True
    rr_rec.font.color.rgb = EMERALD

    doc.add_heading("3. Пошаговая схема действий", level=2)
    for step in scheme.action_steps:
        clean = html.unescape(_re.sub(r"<[^>]+>", "", step))
        ps = doc.add_paragraph(style="List Number")
        ps.paragraph_format.space_after = Pt(3)
        ps.add_run(clean).font.size = Pt(8.8)

    if scheme.warnings:
        doc.add_heading("4. Особые риски и примечания", level=2)
        for w in scheme.warnings:
            clean = html.unescape(_re.sub(r"<[^>]+>", "", w))
            pw = doc.add_paragraph(style="List Bullet")
            pw.paragraph_format.space_after = Pt(2)
            rw = pw.add_run(clean)
            rw.font.size = Pt(8.5)
            rw.font.color.rgb = CRIMSON if "СТОП" in clean or "Опасный" in clean else SLATE

    pd = doc.add_paragraph()
    pd.paragraph_format.space_before = Pt(8)
    rd = pd.add_run(
        "Дисклеймер: расчёт и схема сформированы автоматически на базе нормативов 2026 г. (ПП РФ № 1638, "
        "ФЗ № 101-ФЗ СПОТ, «Честный ЗНАК» 0,61 ₽, НДС 22%) и ориентировочных рыночных ставок фрахта. "
        "Точный код ТН ВЭД, ставку пошлины и разрешительную документацию согласуйте с лицензированным таможенным представителем. "
        "Схема принципиально исключает серое «карго» и подсанкционные расчётные контуры (A7A5)."
    )
    rd.font.size = Pt(7.6)
    rd.font.color.rgb = SLATE

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
