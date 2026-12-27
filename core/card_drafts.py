"""Dry-Run генератор черновиков карточек товаров для Ozon Seller v3 и Wildberries Content v2 + Excel (.xlsx).

Безопасность (Волна 3):
  - Работает строго в режиме `dry_run=True` (ничего не публикует без проверки селлера).
  - Автоматически выравнивает ставку НДС 2026 (`osno22` -> 22%, `usn5` -> 5%, `usn7` -> 7%, `usn_exempt` -> 0%),
    проверяет контрольную цифру EAN-13 (или генерирует валидный EAN-13), валидирует длину названия
    для WB (<= 60 символов) и Ozon (<= 200 символов) и сигнализирует об обязательности ЧЗ по ТН ВЭД.
  - Выдаёт:
      1) JSON-черновик `POST /v3/product/import` (Ozon Seller API),
      2) JSON-черновик `POST /content/v2/cards/upload` (Wildberries Content API),
      3) Excel-файл `Card_Drafts_WB_Ozon_<vendor>.xlsx` с 2 готовыми листами для менеджера/импорта.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Any

from core.chestny_znak import CZ_PRODUCT_GROUPS_2026

VAT_MAP_2026 = {
    "osno22": {"ozon": "0.22", "label": "НДС 22% (ОСНО 2026)"},
    "usn5": {"ozon": "0.05", "label": "НДС 5% (УСН 20–272,5 млн ₽)"},
    "usn7": {"ozon": "0.07", "label": "НДС 7% (УСН 272,5–490,5 млн ₽)"},
    "usn_exempt": {"ozon": "0", "label": "Без НДС (УСН ≤ 20 млн ₽)"},
}


def compute_ean13_check_digit(first12: str) -> str:
    digits = [int(ch) for ch in re.sub(r"\D+", "", first12).zfill(12)[:12]]
    total = sum(d * (3 if i % 2 else 1) for i, d in enumerate(digits))
    return str((10 - (total % 10)) % 10)


def normalize_ean13(raw_barcode: str) -> tuple[str, bool]:
    """Возвращает (валидный EAN-13, был_ли_исправлен)."""
    digits = re.sub(r"\D+", "", str(raw_barcode or ""))
    if len(digits) == 13 and digits[-1] == compute_ean13_check_digit(digits[:12]):
        return digits, False
    base12 = (digits[:12] if len(digits) >= 12 else ("460" + digits).ljust(12, "0"))[:12]
    return base12 + compute_ean13_check_digit(base12), True


def detect_cz_requirement_by_tnved(tnved_code: str) -> dict[str, Any] | None:
    digits = re.sub(r"\D+", "", str(tnved_code or ""))
    if not digits:
        return None
    for grp in CZ_PRODUCT_GROUPS_2026:
        if not grp["mandatory_2026"]:
            continue
        for pref in grp["tnved_prefixes"]:
            if digits.startswith(pref):
                return grp
    return None


@dataclass
class CardDraftInput:
    title: str = "Товар из КНР для WB и Ozon"
    brand: str = "Нет бренда"
    vendor_code: str = "SKU-CN-001"
    barcode: str = "4600000000017"
    category_name: str = "Дом, кухня и хранение"
    tnved_code: str = "3924900009"
    retail_price_rub: float = 1290.0
    old_price_rub: float = 0.0
    tax_mode: str = "osno22"
    length_cm: float = 30.0
    width_cm: float = 20.0
    height_cm: float = 10.0
    weight_gross_g: int = 450
    description: str = ""
    country_of_origin: str = "Китай"
    requires_cz: bool = False


def build_card_drafts(inp: CardDraftInput) -> dict[str, Any]:
    """Строит Dry-Run JSON-черновики для Ozon Seller v3 & Wildberries Content v2 + валидацию."""
    clean_title = " ".join(str(inp.title or "Товар из КНР").split())
    brand = " ".join(str(inp.brand or "Нет бренда").split())[:60]
    vendor = re.sub(r"[^A-Za-z0-9А-Яа-я._-]", "-", str(inp.vendor_code or "SKU-CN-001"))[:40] or "SKU-CN-001"
    ean13, barcode_fixed = normalize_ean13(inp.barcode)
    tnved = re.sub(r"\D+", "", str(inp.tnved_code or "3924900009")).ljust(10, "0")[:10]

    price = max(10.0, round(float(inp.retail_price_rub or 1000.0), 2))
    old_price = (
        round(float(inp.old_price_rub), 2)
        if float(inp.old_price_rub or 0.0) > price
        else round(price * 1.35, -1)
    )
    vat_meta = VAT_MAP_2026.get(inp.tax_mode, VAT_MAP_2026["osno22"])

    length_cm = max(1.0, round(float(inp.length_cm or 25.0), 1))
    width_cm = max(1.0, round(float(inp.width_cm or 18.0), 1))
    height_cm = max(1.0, round(float(inp.height_cm or 8.0), 1))
    weight_g = max(10, int(inp.weight_gross_g or 400))

    description = str(inp.description or "").strip() or (
        f"{clean_title}. Белая поставка из Китая с полным пакетом документов РФ "
        f"(ДТ ФТС, декларация/сертификат соответствия). Артикул: {vendor}. "
        f"Удобная упаковка для доставки FBO/FBS."
    )

    warnings: list[str] = []
    if len(clean_title) > 60:
        warnings.append(
            f"Название ({len(clean_title)} симв.) длиннее лимита Wildberries (60 симв.) — для WB сокращено автоматически."
        )
    if barcode_fixed:
        warnings.append(f"Контрольная цифра EAN-13 пересчитана автоматически → {ean13}.")
    cz_match = detect_cz_requirement_by_tnved(tnved)
    if cz_match and not inp.requires_cz:
        warnings.append(
            f"ТН ВЭД {tnved} попадает в обязательную группу ЧЗ «{cz_match['name']}» — включите маркировку DataMatrix!"
        )
    if inp.requires_cz or cz_match:
        warnings.append("Обязательно заполните поле «ТН ВЭД» в карточке WB/Ozon и зарегистрируйте GTIN в Нацкаталоге.")

    wb_title = clean_title[:60]
    ozon_title = clean_title[:200]

    # 1. Ozon Seller API: POST /v3/product/import (Dry-Run payload)
    ozon_payload = {
        "endpoint": "POST https://api-seller.ozon.ru/v3/product/import",
        "dry_run": True,
        "body": {
            "items": [
                {
                    "offer_id": vendor,
                    "name": ozon_title,
                    "barcode": ean13,
                    "price": f"{price:.2f}",
                    "old_price": f"{old_price:.2f}",
                    "currency_code": "RUB",
                    "vat": vat_meta["ozon"],
                    "depth": int(round(length_cm * 10)),
                    "width": int(round(width_cm * 10)),
                    "height": int(round(height_cm * 10)),
                    "dimension_unit": "mm",
                    "weight": weight_g,
                    "weight_unit": "g",
                    "attributes": [
                        {"id": 85, "values": [{"value": brand}]},
                        {"id": 4191, "values": [{"value": description}]},
                        {"id": 4389, "values": [{"value": inp.country_of_origin}]},
                        {"id": 22232, "values": [{"value": tnved}]},
                    ],
                }
            ]
        },
    }

    # 2. Wildberries Content API: POST /content/v2/cards/upload (Dry-Run payload)
    wb_payload = {
        "endpoint": "POST https://content-api.wildberries.ru/content/v2/cards/upload",
        "dry_run": True,
        "body": [
            {
                "subjectName": inp.category_name,
                "variants": [
                    {
                        "vendorCode": vendor,
                        "title": wb_title,
                        "description": description[:2000],
                        "brand": brand,
                        "dimensions": {
                            "length": int(round(length_cm)),
                            "width": int(round(width_cm)),
                            "height": int(round(height_cm)),
                            "weightBrutto": round(weight_g / 1000.0, 3),
                        },
                        "characteristics": [
                            {"name": "Страна производства", "value": [inp.country_of_origin]},
                            {"name": "ТНВЭД", "value": [tnved]},
                            {"name": "Ставка НДС", "value": [vat_meta["label"]]},
                        ],
                        "sizes": [
                            {
                                "techSize": "0",
                                "wbSize": "",
                                "price": int(round(price)),
                                "skus": [ean13],
                            }
                        ],
                    }
                ],
            }
        ],
    }

    return {
        "dry_run": True,
        "vendor_code": vendor,
        "ean13": ean13,
        "tnved_code": tnved,
        "vat_label": vat_meta["label"],
        "requires_cz_detected": bool(inp.requires_cz or cz_match),
        "warnings": warnings,
        "wb_title_len": len(wb_title),
        "ozon_title_len": len(ozon_title),
        "ozon_v3_draft": ozon_payload,
        "wb_v2_draft": wb_payload,
    }


def build_card_drafts_xlsx(draft: dict[str, Any]) -> tuple[str, bytes]:
    """Создаёт Excel-книгу (.xlsx) с готовыми шаблонами карточек WB и Ozon."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    header_fill = PatternFill("solid", fgColor="1E3A8A")
    wb_fill = PatternFill("solid", fgColor="6B21A8")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

    # Sheet 1: Wildberries Card Draft
    ws_wb = wb.active
    ws_wb.title = "WB Card Draft"
    wb_var = draft["wb_v2_draft"]["body"][0]["variants"][0]
    wb_rows = [
        ("Поле карточки Wildberries (Content API v2)", "Значение (Dry-Run)"),
        ("Артикул продавца (vendorCode)", wb_var["vendorCode"]),
        ("Наименование (до 60 симв.)", wb_var["title"]),
        ("Бренд", wb_var["brand"]),
        ("Категория", draft["wb_v2_draft"]["body"][0]["subjectName"]),
        ("Баркод EAN-13 (skus)", draft["ean13"]),
        ("Цена розничная (₽)", wb_var["sizes"][0]["price"]),
        ("Ставка НДС РФ 2026", draft["vat_label"]),
        ("Код ТН ВЭД ЕАЭС", draft["tnved_code"]),
        ("Обязательность «Честный ЗНАК»", "ДА (нужен GTIN + DataMatrix)" if draft["requires_cz_detected"] else "Нет (проверьте ТН ВЭД)"),
        ("Габариты упаковки Д×Ш×В (см)", f"{wb_var['dimensions']['length']} × {wb_var['dimensions']['width']} × {wb_var['dimensions']['height']}"),
        ("Вес брутто (кг)", wb_var["dimensions"]["weightBrutto"]),
        ("Страна производства", wb_var["characteristics"][0]["value"][0]),
        ("Описание SEO", wb_var["description"]),
    ]
    for r_idx, (k, v) in enumerate(wb_rows, start=1):
        ws_wb.cell(r_idx, 1, k)
        ws_wb.cell(r_idx, 2, v)
        if r_idx == 1:
            for c in (1, 2):
                ws_wb.cell(r_idx, c).fill = wb_fill
                ws_wb.cell(r_idx, c).font = header_font
        else:
            ws_wb.cell(r_idx, 1).font = Font(name="Calibri", size=10, bold=True)
            ws_wb.cell(r_idx, 2).alignment = Alignment(wrap_text=True)
    ws_wb.column_dimensions["A"].width = 38
    ws_wb.column_dimensions["B"].width = 68

    # Sheet 2: Ozon Card Draft
    ws_oz = wb.create_sheet("Ozon Card Draft")
    oz_item = draft["ozon_v3_draft"]["body"]["items"][0]
    oz_rows = [
        ("Поле карточки Ozon (Seller API v3)", "Значение (Dry-Run)"),
        ("Артикул (offer_id)", oz_item["offer_id"]),
        ("Название товара (до 200 симв.)", oz_item["name"]),
        ("Штрихкод EAN-13 (barcode)", oz_item["barcode"]),
        ("Цена (price, ₽)", float(oz_item["price"])),
        ("Цена до скидки (old_price, ₽)", float(oz_item["old_price"])),
        ("Ставка НДС Ozon (vat)", f"{oz_item['vat']} ({draft['vat_label']})"),
        ("Габариты Д×Ш×В (мм)", f"{oz_item['depth']} × {oz_item['width']} × {oz_item['height']}"),
        ("Вес с упаковкой (г)", oz_item["weight"]),
        ("Код ТН ВЭД ЕАЭС", draft["tnved_code"]),
        ("Страна производства", oz_item["attributes"][2]["values"][0]["value"]),
        ("Описание (attribute 4191)", oz_item["attributes"][1]["values"][0]["value"]),
    ]
    for r_idx, (k, v) in enumerate(oz_rows, start=1):
        ws_oz.cell(r_idx, 1, k)
        ws_oz.cell(r_idx, 2, v)
        if r_idx == 1:
            for c in (1, 2):
                ws_oz.cell(r_idx, c).fill = header_fill
                ws_oz.cell(r_idx, c).font = header_font
        else:
            ws_oz.cell(r_idx, 1).font = Font(name="Calibri", size=10, bold=True)
            ws_oz.cell(r_idx, 2).alignment = Alignment(wrap_text=True)
    ws_oz.column_dimensions["A"].width = 38
    ws_oz.column_dimensions["B"].width = 68

    buf = io.BytesIO()
    wb.save(buf)
    safe_vendor = re.sub(r"[^A-Za-z0-9_-]", "_", draft["vendor_code"])[:24] or "SKU"
    return f"Card_Drafts_WB_Ozon_{safe_vendor}.xlsx", buf.getvalue()
