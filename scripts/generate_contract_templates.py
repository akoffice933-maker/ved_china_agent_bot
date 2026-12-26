"""Генератор 6 Jinja2-шаблонов договоров (.docx) для движка docxtpl (elapouya/python-docx-template).

Запуск: python3 scripts/generate_contract_templates.py
Создаёт готовые редактируемые в Microsoft Word шаблоны с переменными {{ ... }} и
условными защитными оговорками {% if ... %} в ved_china_agent_bot/templates/contracts/.
"""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
TPL_DIR = ROOT / "templates" / "contracts"
TPL_DIR.mkdir(parents=True, exist_ok=True)

C_DARK = RGBColor(0x0F, 0x17, 0x2A)
C_EMERALD = RGBColor(0x05, 0x96, 0x69)
C_TEXT = RGBColor(0x1E, 0x29, 0x3B)
C_MUTED = RGBColor(0x64, 0x74, 0x8B)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)

HEX_DARK = "0F172A"
HEX_EMERALD = "059669"
HEX_SLATE_SOFT = "F8FAFC"
HEX_BORDER = "CBD5E1"


def _cell_bg(cell, hex_color: str) -> None:
    cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>'))


def _cell_pad(cell, top=80, bottom=80, left=120, right=120) -> None:
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        n = OxmlElement(f"w:{side}")
        n.set(qn("w:w"), str(val))
        n.set(qn("w:type"), "dxa")
        tcMar.append(n)
    cell._tc.get_or_add_tcPr().append(tcMar)


def _table_borders(table, color: str = HEX_BORDER) -> None:
    table._tbl.tblPr.append(parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:left w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:right w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f"</w:tblBorders>"
    ))


def _new_doc(hdr: str) -> Document:
    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Cm(1.7)
        sec.bottom_margin = Cm(1.7)
        sec.left_margin = Cm(2.0)
        sec.right_margin = Cm(1.6)
        sec.different_first_page_header_footer = True
        hp = sec.header.paragraphs[0]
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r = hp.add_run(hdr)
        r.font.name = "DejaVu Sans"
        r.font.size = Pt(8)
        r.font.color.rgb = C_MUTED
        fp = sec.footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        fr = fp.add_run("Сформировано платформой VedBoten (docxtpl + Jinja2 · нормы 2026 г.)")
        fr.font.name = "DejaVu Sans"
        fr.font.size = Pt(8)
        fr.font.color.rgb = C_MUTED

    st = doc.styles["Normal"]
    st.font.name = "DejaVu Sans"
    st.font.size = Pt(9.2)
    st.font.color.rgb = C_TEXT
    st.paragraph_format.space_after = Pt(3.5)
    st.paragraph_format.line_spacing = 1.14
    return doc


def _banner(doc: Document, badge: str, title: str, subtitle: str) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    c = tbl.cell(0, 0)
    c.width = Cm(17.4)
    _cell_bg(c, HEX_DARK)
    _cell_pad(c, top=150, bottom=150, left=190, right=190)

    p0 = c.paragraphs[0]
    p0.paragraph_format.space_after = Pt(3)
    r0 = p0.add_run(badge)
    r0.font.name = "DejaVu Sans"
    r0.font.size = Pt(8)
    r0.font.bold = True
    r0.font.color.rgb = RGBColor(0x34, 0xD3, 0x99)

    p1 = c.add_paragraph()
    p1.paragraph_format.space_after = Pt(3)
    r1 = p1.add_run(title)
    r1.font.name = "DejaVu Sans"
    r1.font.size = Pt(14)
    r1.font.bold = True
    r1.font.color.rgb = C_WHITE

    p2 = c.add_paragraph()
    p2.paragraph_format.space_after = Pt(0)
    r2 = p2.add_run(subtitle)
    r2.font.name = "DejaVu Sans"
    r2.font.size = Pt(8.8)
    r2.font.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def _city_date(doc: Document) -> None:
    t = doc.add_table(rows=1, cols=2)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.cell(0, 0).width, t.cell(0, 1).width = Cm(8.7), Cm(8.7)
    t.cell(0, 0).paragraphs[0].add_run("г. {{ city }}").bold = True
    pr = t.cell(0, 1).paragraphs[0]
    pr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    pr.add_run("{{ contract_date }}").bold = True
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def _h1(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(3.5)
    p.paragraph_format.keep_with_next = True
    p._p.get_or_add_pPr().append(
        parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="2" w:color="{HEX_EMERALD}"/></w:pBdr>')
    )
    r = p.add_run(text)
    r.font.name = "DejaVu Sans"
    r.font.size = Pt(10.5)
    r.font.bold = True
    r.font.color.rgb = C_DARK


def _p(doc: Document, text: str) -> None:
    p = doc.add_paragraph(text)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY


def _table(doc: Document, headers: list[str], rows: list[list[str]], widths_cm: list[float]) -> None:
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _table_borders(tbl)
    for j, h in enumerate(headers):
        cell = tbl.rows[0].cells[j]
        cell.width = Cm(widths_cm[j])
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _cell_bg(cell, HEX_DARK)
        _cell_pad(cell, top=75, bottom=75, left=90, right=90)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(h)
        r.font.name = "DejaVu Sans"
        r.font.size = Pt(8.3)
        r.font.bold = True
        r.font.color.rgb = C_WHITE
    for i, rdata in enumerate(rows):
        bg = HEX_SLATE_SOFT if i % 2 == 1 else "FFFFFF"
        for j, val in enumerate(rdata):
            cell = tbl.rows[i + 1].cells[j]
            cell.width = Cm(widths_cm[j])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            _cell_bg(cell, bg)
            _cell_pad(cell, top=65, bottom=65, left=90, right=90)
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(val)
            r.font.name = "DejaVu Sans"
            r.font.size = Pt(8.3)
            if j == 0:
                r.font.bold = True
            r.font.color.rgb = C_TEXT
    doc.add_paragraph().paragraph_format.space_after = Pt(3)


def _sig_block(doc: Document, left_role: str, right_role: str) -> None:
    _table(
        doc,
        [left_role, right_role],
        [[
            "Наименование: {{ client_name }}\n"
            "ИНН: {{ client_inn }}\n"
            "Руководитель: {{ client_director }}\n"
            "Налоговый режим: {{ tax_mode_label }}\n"
            "ЭДО: Диадок / СБИС\n\n"
            "________________ / {{ client_director }} /\nМ.П.",
            "Наименование: {{ counterparty_name }}\n"
            "ИНН: {{ counterparty_inn }}\n"
            "Руководитель: {{ counterparty_director }}\n"
            "ЭДО: Диадок / СБИС\n\n"
            "________________ / {{ counterparty_director }} /\nМ.П.",
        ]],
        [8.7, 8.7],
    )


def gen_01_payment_agent() -> Path:
    doc = _new_doc("Агентский договор на международные расчёты РФ → КНР № {{ contract_number }}")
    _banner(
        doc,
        "ГЛ. 52 ГК РФ (СТ. 1005–1011) · {{ vat_badge }} · 181-И / 7489-У · СГЕНЕРИРОВАНО VEDBOTEN",
        "АГЕНТСКИЙ ДОГОВОР № {{ contract_number }}",
        "на осуществление международных финансово-расчётных операций по оплате ВЭД-контрактов (РФ → КНР)",
    )
    _city_date(doc)
    _p(doc, "{{ client_name }}, ИНН {{ client_inn }}, в лице {{ client_director }}, именуемое в дальнейшем «Принципал», с одной стороны, и {{ counterparty_name }}, ИНН {{ counterparty_inn }}, в лице {{ counterparty_director }}, именуемое в дальнейшем «Агент», с другой стороны, заключили настоящий Договор о нижеследующем:")

    _h1(doc, "1. ПРЕДМЕТ ДОГОВОРА И ЗАЩИТНЫЕ ОГОВОРКИ 2026 ГОДА")
    _p(doc, "1.1. Принципал поручает, а Агент обязуется за вознаграждение совершать от своего имени (либо через иностранных субагентов), но за счёт Принципала действия по организации международных платежей ({{ amount_fmt }} {{ currency }}) в адрес иностранных поставщиков Принципала (Бенефициаров) в счёт оплаты ВЭД-контрактов и инвойсов.")
    _p(doc, "{% if include_st40 %}1.2. ЗАЩИТНАЯ ОГОВОРКА ПО СТ. 40 ТК ЕАЭС (ВС РФ № 303-ЭС26-8542): Агент действует исключительно в интересах Покупателя (Принципала) в качестве финансово-расчётного агента и НЕ оказывает услуг посредничества по поиску/продаже товара в интересах Продавца. Вознаграждение Агента не подлежит включению в таможенную стоимость товаров (п. 1 ст. 40 ТК ЕАЭС).{% else %}1.2. Агент исполняет Поручения в порядке, согласованном Сторонами в Заявках на платёж.{% endif %}")
    _p(doc, "1.3. Использование токсичных/нерегулируемых криптоактивов (вкл. A7A5/USDT) и переводы через карты физлиц КНР («дунка») ЗАПРЕЩЕНЫ. {{ unk_clause }}")

    _h1(doc, "2. ПОРЯДОК РАСЧЁТОВ, НДС И ВОЗВРАТ ПРИ ОТКАЗЕ БАНКА КНР")
    _p(doc, "2.1. Транзитная сумма для оплаты инвойса ({{ goods_rub_fmt }}) является средствами Принципала, не является выручкой Агента (пп. 9 п. 1 ст. 251 НК РФ) и НДС не облагается. Вознаграждение Агента составляет {{ agent_fee_pct }}% ({{ fee_net_fmt }}). {{ vat_clause }}")
    _p(doc, "2.2. Срок исполнения платежа после зачисления 100% средств на р/с Агента — от 1 до 5 рабочих дней. При комплаенс-отказе банка Бенефициара в КНР Агент возвращает поступившие возвратные средства Принципалу в рублях РФ в течение 5 рабочих дней за вычетом документально подтверждённых комиссий банков-корреспондентов.")

    _h1(doc, "3. ОТЧЁТ АГЕНТА (СТ. 1008 ГК РФ) И ПОРУЧЕНИЕ НА ПЛАТЁЖ")
    _p(doc, "3.1. В течение 3 рабочих дней после списания валюты Агент передаёт Принципалу по ЭДО: копию SWIFT/CIPS (MT103), Отчёт Агента по ст. 1008 ГК РФ, Акт и УПД на сумму вознаграждения.")
    _table(
        doc,
        ["Параметр сделки (Приложение № 1 — Поручение)", "Расчётное значение (ЦБ {{ rates_date }})"],
        [
            ["Сумма инвойса и валюта / Банк КНР", "{{ amount_fmt }} {{ currency }}  |  {{ china_bank }}"],
            ["Курс фиксации (ЦБ {{ fx_rate_fmt }} ₽ + спред {{ fx_spread_pct }}%)", "{{ effective_rate_fmt }} ₽"],
            ["Транзитная сумма (без НДС, пп. 9 п. 1 ст. 251 НК РФ)", "{{ transit_rub_fmt }}"],
            ["Вознаграждение Агента ({{ agent_fee_pct }}%) + НДС", "{{ fee_net_fmt }} + НДС {{ agent_vat_fmt }} = {{ fee_gross_fmt }}"],
            ["ИТОГО к перечислению Агенту", "{{ total_payable_fmt }}"],
        ],
        [7.4, 10.0],
    )
    _p(doc, "{% if include_third_party_ru_en %}ПРИЛОЖЕНИЕ № 2 (RU/EN ОГОВОРКА О 3-М ЛИЦЕ, СТ. 313 ГК РФ): Стороны ВЭД-контракта согласовали оплату Инвойса третьим лицом — уполномоченным Платёжным агентом. / The Parties hereby agree that payment under the Invoice may be executed on behalf of the Buyer by an authorized Payment Agent and shall constitute full discharge of Buyer's payment obligations.{% endif %}")
    _sig_block(doc, "ПРИНЦИПАЛ (Импортёр РФ)", "АГЕНТ (Платёжный агент)")
    out = TPL_DIR / "01_payment_agent.docx"
    doc.save(out)
    return out


def gen_02_logistics_dte() -> Path:
    doc = _new_doc("Договор международной транспортной экспедиции № {{ contract_number }}")
    _banner(
        doc,
        "ГЛ. 41 ГК РФ · ФЗ № 87-ФЗ · НДС 0% (СТ. 164 НК РФ) · РАЗБИВКА ФРАХТА ЕАЭС",
        "ДОГОВОР МЕЖДУНАРОДНОЙ ТРАНСПОРТНОЙ ЭКСПЕДИЦИИ № {{ contract_number }}",
        "организация белой доставки грузов из КНР в РФ (ЖД / Авто / Море / Авиа)",
    )
    _city_date(doc)
    _p(doc, "{{ client_name }}, ИНН {{ client_inn }}, в лице {{ client_director }} («Клиент»), и {{ counterparty_name }}, ИНН {{ counterparty_inn }}, в лице {{ counterparty_director }} («Экспедитор»), заключили настоящий Договор:")

    _h1(doc, "1. ПРЕДМЕТ И ОБЯЗАТЕЛЬНАЯ РАЗБИВКА ФРАХТА ПО ГРАНИЦЕ ЕАЭС")
    _p(doc, "1.1. Экспедитор организует международную перевозку груза Клиента ({{ goods_description }}, инвойсная стоимость {{ amount_fmt }} {{ currency }} / {{ goods_rub_fmt }}) из КНР в РФ согласно Поручению.")
    _p(doc, "1.2. ОБЯЗАТЕЛЬНАЯ РАЗБИВКА ФРАХТА: в счетах, справках и УПД Экспедитор выделяет отдельными строками доставку ДО границы ЕАЭС (включается в таможенную стоимость по Методу 1, НДС 0% по ст. 164 НК РФ) и доставку ПО территории РФ после границы ЕАЭС (НЕ включается в таможенную стоимость по пп. 2 п. 2 ст. 40 ТК ЕАЭС).")
    _p(doc, "{% if include_spot %}1.3. УСЛОВИЕ СПОТ ЕАЭС (ФЗ № 101-ФЗ): при автотранзите через Казахстан/Кыргызстан/Беларусь Экспедитор за 5 рабочих дней до границы РФ передаёт Клиенту данные ТС и водителя для перечисления ОП НДС 22% (КБК 182 1 04 03000 01 1000 110) за 2 рабочих дня до въезда. Простой ТС по вине Экспедитора Клиентом не оплачивается.{% else %}1.3. Перевозка осуществляется прямым маршрутом в порт/станцию/СВХ РФ без автотранзита через третьи страны ЕАЭС.{% endif %}")

    _h1(doc, "2. СТРАХОВАНИЕ, СОХРАННОСТЬ И ОТВЕТСТВЕННОСТЬ")
    _p(doc, "2.1. Экспедитор несёт ответственность за утрату, недостачу или повреждение груза в размере действительной документально подтверждённой инвойсной стоимости ({{ goods_rub_fmt }}) согласно ст. 7 ФЗ № 87-ФЗ. По запросу Клиента оформляется полис All Risks на 110% инвойса.")
    _p(doc, "2.2. По завершении перевозки Экспедитор передаёт по ЭДО международную накладную (СМГС / CMR / B/L / AWB), справку о разбивке фрахта, Акт и УПД.")
    _sig_block(doc, "КЛИЕНТ (Грузополучатель)", "ЭКСПЕДИТОР (Логист)")
    out = TPL_DIR / "02_logistics_dte.docx"
    doc.save(out)
    return out


def gen_03_customs_broker() -> Path:
    doc = _new_doc("Договор на услуги таможенного представителя № {{ contract_number }}")
    _banner(
        doc,
        "СТ. 401–405 ТК ЕАЭС · ПП РФ № 1638 (ДО 73 860 ₽) · ПРЯМОЙ ЕЛС КЛИЕНТА · НДС 22%",
        "ДОГОВОР НА УСЛУГИ ТАМОЖЕННОГО ПРЕДСТАВИТЕЛЯ № {{ contract_number }}",
        "таможенное декларирование грузов из КНР за ЭЦП брокера из Реестра ФТС РФ",
    )
    _city_date(doc)
    _p(doc, "{{ client_name }}, ИНН {{ client_inn }}, в лице {{ client_director }} («Клиент»), и {{ counterparty_name }}, ИНН {{ counterparty_inn }} (включено в Реестр таможенных представителей ФТС РФ), в лице {{ counterparty_director }} («Таможенный представитель»), заключили настоящий Договор:")

    _h1(doc, "1. ПРЕДМЕТ И ПРЯМАЯ УПЛАТА ПЛАТЕЖЕЙ С ЕЛС КЛИЕНТА")
    _p(doc, "1.1. Таможенный представитель совершает от имени Клиента операции по таможенному декларированию товаров ({{ goods_description }}, стоимость {{ amount_fmt }} {{ currency }} / {{ goods_rub_fmt }}) за своей ЭЦП, включая подбор кодов ТН ВЭД и контроль выпуска ДТ в ЦЭД ФТС.")
    _p(doc, "1.2. ПРЯМОЙ ЕЛС (ВЫЧЕТ НДС 22%): все таможенные пошлины, сборы (по ставкам ПП РФ № 1638, вкл. фикс. сбор 73 860 ₽ для радиоэлектроники и партий > 10 млн ₽) и ввозной НДС 22% уплачиваются напрямую с ЕЛС Клиента в ФТС для сохранения права на вычет НДС (ст. 171 НК РФ).")
    _p(doc, "{% if include_cz %}1.3. МАРКИРОВКА «ЧЕСТНЫЙ ЗНАК» (ПП РФ № 577): до подачи ДТ Таможенный представитель проверяет агрегацию и корректность кодов маркировки DataMatrix (0,61 ₽/код с НДС 22%) для выпуска в свободное обращение.{% else %}1.3. Таможенный представитель проверяет полноту разрешительных документов (ДС/СС ЕАЭС, нотификация ФСБ) до подачи ДТ.{% endif %}")
    _p(doc, "1.4. Срок подачи ДТ — не позднее 1 рабочего дня после прибытия груза на СВХ и получения полного комплекта документов. При запросе КТС Представитель готовит мотивированный ответ с учётом ст. 40 ТК ЕАЭС.")
    _sig_block(doc, "КЛИЕНТ (Декларант)", "ТАМОЖЕННЫЙ ПРЕДСТАВИТЕЛЬ (ФТС)")
    out = TPL_DIR / "03_customs_broker.docx"
    doc.save(out)
    return out


def gen_04_white_buyout_supply() -> Path:
    doc = _new_doc("Договор поставки «Белый выкуп КНР → РФ» № {{ contract_number }}")
    _banner(
        doc,
        "ГЛ. 30 ГК РФ · ДЛЯ СЕЛЛЕРОВ WB/OZON И 1688/ALIPAY · УПД С НДС 22% + № ДТ + ЧЕСТНЫЙ ЗНАК",
        "ДОГОВОР ПОСТАВКИ ИМПОРТНОГО ТОВАРА № {{ contract_number }}",
        "поставка в рублях на территории РФ «под ключ» (выкуп КНР, белое ТО, УПД с НДС 22% и номером ДТ)",
    )
    _city_date(doc)
    _p(doc, "{{ counterparty_name }}, ИНН {{ counterparty_inn }}, в лице {{ counterparty_director }} («Поставщик»), и {{ client_name }}, ИНН {{ client_inn }}, в лице {{ client_director }} («Покупатель»), заключили настоящий Договор поставки:")

    _h1(doc, "1. ПРЕДМЕТ («БЕЛЫЙ ВЫКУП ПОД КЛЮЧ»)")
    _p(doc, "1.1. Поставщик за свой счёт приобретает в КНР ({{ goods_description }}), доставляет в РФ, производит официальное таможенное оформление и передаёт Покупателю на территории РФ товар общей стоимостью {{ total_payable_fmt }} (включая НДС 22%), а Покупатель оплачивает товар в рублях РФ.")
    _p(doc, "1.2. Покупатель НЕ выступает участником ВЭД и не открывает УНК — все расчёты с фабрикой/продавцом в КНР и таможенную очистку выполняет Поставщик.")

    _h1(doc, "2. ГАРАНТИЯ НДС 22%, НОМЕР ДТ И «ЧЕСТНЫЙ ЗНАК»")
    _p(doc, "2.1. Поставщик передаёт Покупателю по ЭДО УПД со статусом «1» (НДС 22%) с обязательным заполнением графы 10 «Страна происхождения — Китай (156)» и графы 11 «Регистрационный номер ДТ».")
    _p(doc, "{% if include_cz %}2.2. МАРКИРОВКА «ЧЕСТНЫЙ ЗНАК»: Поставщик наносит коды DataMatrix до выпуска и передаёт их Покупателю через ЭДО в электронном УПД с переходом права собственности в ГИС МТ.{% else %}2.2. Одновременно с товаром Поставщик передаёт копии действующих ДС/СС ЕАЭС (из реестра ФСА) для размещения на маркетплейсах WB / Ozon.{% endif %}")
    _sig_block(doc, "ПОКУПАТЕЛЬ (Клиент РФ)", "ПОСТАВЩИК (Импортёр РФ с НДС 22%)")
    out = TPL_DIR / "04_white_buyout_supply.docx"
    doc.save(out)
    return out


def gen_05_certification_fsa() -> Path:
    doc = _new_doc("Договор сертификации (ДС / СС ЕАЭС · ФСА) № {{ contract_number }}")
    _banner(
        doc,
        "ГЛ. 39 ГК РФ · ТР ТС / ТР ЕАЭС · РЕЕСТР ФСА (РОСАККРЕДИТАЦИЯ) · ЗАЩИТА СТ. 14.44 КОАП",
        "ДОГОВОР НА УСЛУГИ ПО ОЦЕНКЕ СООТВЕТСТВИЯ № {{ contract_number }}",
        "оформление ДС / СС ЕАЭС / СГР на основании реальных протоколов испытаний аккредитованной лаборатории",
    )
    _city_date(doc)
    _p(doc, "{{ client_name }}, ИНН {{ client_inn }}, в лице {{ client_director }} («Заказчик»), и {{ counterparty_name }}, ИНН {{ counterparty_inn }}, в лице {{ counterparty_director }} («Исполнитель»), заключили настоящий Договор:")

    _h1(doc, "1. ПРЕДМЕТ И ГАРАНТИЯ РЕАЛЬНЫХ ПРОТОКОЛОВ ФСА")
    _p(doc, "1.1. Исполнитель организует подтверждение соответствия импортируемой продукции ({{ goods_description }}) требованиям ТР ТС / ТР ЕАЭС, проведение испытаний образцов и регистрацию разрешительных документов в реестре ФСА (pub.fsa.gov.ru). Ориентировочный бюджет: {{ total_payable_fmt }}.")
    _p(doc, "{% if include_fsa_guarantee %}1.2. АНТИ-АННУЛИРОВАНИЕ (ЗАЩИТА ПО СТ. 14.44 КОАП): Исполнитель гарантирует проведение испытаний в реально аккредитованной лаборатории. При аннулировании ДС/СС в реестре ФСА по вине Исполнителя или лаборатории Исполнитель в течение 15 рабочих дней перевыпускает легитимный документ за свой счёт либо возвращает 100% оплаты.{% else %}1.2. Исполнитель предоставляет письмо на ввоз образцов для оформления ГТД на образцы и оригиналы протоколов испытаний.{% endif %}")
    _sig_block(doc, "ЗАКАЗЧИК (Заявитель)", "ИСПОЛНИТЕЛЬ (Центр сертификации)")
    out = TPL_DIR / "05_certification_fsa.docx"
    doc.save(out)
    return out


def gen_06_partner_revshare() -> Path:
    doc = _new_doc("Партнёрский агентский договор (ИНН + RevShare 24 мес.) № {{ contract_number }}")
    _banner(
        doc,
        "ГЛ. 52 ГК РФ (СТ. 1005–1011) · ЗАКРЕПЛЕНИЕ ИНН 24 Ч. · REVSHARE 24 МЕС. · SURVIVAL CLAUSE",
        "ПАРТНЁРСКИЙ АГЕНТСКИЙ ДОГОВОР № {{ contract_number }}",
        "о привлечении корпоративных ВЭД-клиентов (VedBoten) с закреплением ИНН и выплатой RevShare 24 месяца",
    )
    _city_date(doc)
    _p(doc, "{{ counterparty_name }}, ИНН {{ counterparty_inn }}, в лице {{ counterparty_director }} («Принципал» — ВЭД-оператор), с одной стороны, и {{ client_name }}, ИНН {{ client_inn }}, в лице {{ client_director }} («Агент» — платформа VedBoten), с другой стороны, заключили настоящий Договор:")

    _h1(doc, "1. ПРЕДМЕТ И РАЗДЕЛЕНИЕ ОТВЕТСТВЕННОСТИ (115-ФЗ / 181-И)")
    _p(doc, "1.1. Агент осуществляет поиск, квалификацию и привлечение корпоративных ВЭД-клиентов к Принципалу, а Принципал выплачивает Агенту вознаграждение RevShare в размере {{ agent_fee_pct }}% от базы сделок закреплённых клиентов. Транзитные деньги за китайский товар через счёт Агента НЕ проходят.")

    _h1(doc, "2. ЗАКРЕПЛЕНИЕ ИНН ЗА 24 ЧАСА И REVSHARE НА 24 МЕСЯЦА")
    _p(doc, "2.1. Фиксация Клиента происходит отправкой Карточки фиксации ИНН из CRM VedBoten по e-mail или в Telegram-чат. При отсутствии мотивированного отказа Принципала с доказательством оплаченной сделки за последние 6 мес. в течение 24 рабочих часов ИНН безоговорочно закрепляется за Агентом (включая аффилированные компании группы).")
    _p(doc, "2.2. Вознаграждение начисляется по ВСЕМ первичным и повторным сделкам закреплённого ИНН в течение 24 календарных месяцев. Расторжение Договора НЕ прекращает обязанность Принципала выплачивать RevShare по уже закреплённым ИНН до истечения 24 мес. (Survival Clause).")
    _p(doc, "2.3. Реестр сделок направляется до 5-го рабочего дня следующего месяца; выплата по Отчёту Агента (ст. 1008 ГК РФ) через ЭДО — в течение 5 рабочих дней. За сокрытие сделки — штраф 100%, за просрочку — пеня 0,1%/день.")
    _sig_block(doc, "АГЕНТ (Платформа VedBoten)", "ПРИНЦИПАЛ (ВЭД-оператор / Партнёр)")
    out = TPL_DIR / "06_partner_revshare.docx"
    doc.save(out)
    return out


if __name__ == "__main__":
    built = [
        gen_01_payment_agent(),
        gen_02_logistics_dte(),
        gen_03_customs_broker(),
        gen_04_white_buyout_supply(),
        gen_05_certification_fsa(),
        gen_06_partner_revshare(),
    ]
    for p in built:
        print(f"TEMPLATE_OK: {p.relative_to(ROOT)} ({p.stat().st_size} bytes)")
