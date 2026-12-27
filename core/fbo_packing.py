"""Расчёт FBO-поставки на склад WB / Ozon + генератор упаковочного листа (.xlsx) для склада в КНР.

Стыкуется с 5 экспорт-партнёрами КНР (WhiteRoute, Log-S, Ру-Поинт, Транссертико, Selby/IMPOS):
- считает мастер-короба, суммарный объём (м³), брутто-вес (кг), европаллеты 120×80×180 см;
- считает стоимость доставки до склада FBO (Коледино / Электросталь / Хоругвино / Казань / Краснодар) + паллетирование;
- считает коды маркировки «Честный ЗНАК» (0,61 ₽/код с НДС 22%) и формирует готовый Excel-файл
  с живыми формулами для пересылки на склад консолидации в Иу / Гуанчжоу / Шанхае.
"""
from __future__ import annotations

import io
import math
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from core.logistics import CZ_CODE_PRICE_GROSS_2026

# Актуальные склады FBO (ориентиры стоимости доставки из МСК-консолидации + паллетирование, 2026)
FBO_WAREHOUSES: dict[str, dict[str, Any]] = {
    "wb_koledino": {
        "id": "wb_koledino",
        "marketplace": "Wildberries",
        "name": "WB Коледино (Подольск, МСК)",
        "delivery_per_pallet_rub": 4_500.0,
        "delivery_per_box_rub": 320.0,
        "pallet_wrap_rub": 950.0,
        "acceptance_per_unit_rub": 1.5,
    },
    "wb_elektrostal": {
        "id": "wb_elektrostal",
        "marketplace": "Wildberries",
        "name": "WB Электросталь (МО)",
        "delivery_per_pallet_rub": 4_900.0,
        "delivery_per_box_rub": 350.0,
        "pallet_wrap_rub": 950.0,
        "acceptance_per_unit_rub": 1.5,
    },
    "wb_kazan": {
        "id": "wb_kazan",
        "marketplace": "Wildberries",
        "name": "WB Казань (региональный кластер)",
        "delivery_per_pallet_rub": 9_800.0,
        "delivery_per_box_rub": 620.0,
        "pallet_wrap_rub": 950.0,
        "acceptance_per_unit_rub": 1.0,
    },
    "ozon_khorugvino": {
        "id": "ozon_khorugvino",
        "marketplace": "Ozon",
        "name": "Ozon Хоругвино (МО)",
        "delivery_per_pallet_rub": 4_800.0,
        "delivery_per_box_rub": 340.0,
        "pallet_wrap_rub": 950.0,
        "acceptance_per_unit_rub": 1.2,
    },
    "ozon_pushkino": {
        "id": "ozon_pushkino",
        "marketplace": "Ozon",
        "name": "Ozon Пушкино (МО)",
        "delivery_per_pallet_rub": 4_600.0,
        "delivery_per_box_rub": 330.0,
        "pallet_wrap_rub": 950.0,
        "acceptance_per_unit_rub": 1.2,
    },
    "ozon_krasnodar": {
        "id": "ozon_krasnodar",
        "marketplace": "Ozon",
        "name": "Ozon Адыгейск / Краснодар (Юг)",
        "delivery_per_pallet_rub": 12_500.0,
        "delivery_per_box_rub": 790.0,
        "pallet_wrap_rub": 950.0,
        "acceptance_per_unit_rub": 1.0,
    },
}

EUROPALLET_MAX_CBM = 1.45     # 1.2 × 0.8 × 1.55 м полезной укладки (лимит WB/Ozon 180 см с поддоном)
EUROPALLET_MAX_KG = 500.0     # стандартный лимит WB/Ozon монопаллеты


@dataclass
class FboPackingInput:
    sku_title: str = "Товар из КНР (1688)"
    vendor_code: str = "SKU-CN-001"
    barcode: str = "4600000000017"
    hs_code: str = "3924 90 000 9"
    partner_name: str = "WhiteRoute (ООО «ВАЙТРОАД»)"
    warehouse_id: str = "wb_koledino"
    total_units: int = 1000
    units_per_box: int = 50
    box_length_cm: float = 60.0
    box_width_cm: float = 40.0
    box_height_cm: float = 40.0
    box_gross_kg: float = 12.0
    requires_cz: bool = False
    cn_labeling_rub_per_unit: float = 6.0   # стикер баркода МП (+ ЧЗ) на складе партнёра в КНР


@dataclass
class FboPackingResult:
    warehouse_id: str
    warehouse_name: str
    marketplace: str
    partner_name: str
    sku_title: str
    vendor_code: str
    barcode: str
    hs_code: str
    total_units: int
    units_per_box: int
    total_boxes: int
    box_volume_m3: float
    total_volume_m3: float
    total_gross_kg: float
    pallets_required: int
    shipment_type: str                      # "Короба (до 1 м³)" | "Монопаллеты (120×80)"
    rf_fbo_delivery_rub: float
    palletizing_rub: float
    acceptance_rub: float
    cz_codes_rub: float
    cn_labeling_rub: float
    fbo_total_cost_rub: float
    fbo_cost_per_unit_rub: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def calculate_fbo_packing(inp: FboPackingInput) -> FboPackingResult:
    wh = FBO_WAREHOUSES.get(inp.warehouse_id, FBO_WAREHOUSES["wb_koledino"])
    units = max(1, int(inp.total_units))
    per_box = max(1, int(inp.units_per_box))
    boxes = math.ceil(units / per_box)

    l_cm = max(5.0, float(inp.box_length_cm))
    w_cm = max(5.0, float(inp.box_width_cm))
    h_cm = max(5.0, float(inp.box_height_cm))
    box_m3 = (l_cm * w_cm * h_cm) / 1_000_000.0
    total_m3 = boxes * box_m3
    total_kg = boxes * max(0.5, float(inp.box_gross_kg))

    pallets_by_vol = math.ceil(total_m3 / EUROPALLET_MAX_CBM)
    pallets_by_wt = math.ceil(total_kg / EUROPALLET_MAX_KG)
    pallets = max(1, pallets_by_vol, pallets_by_wt)

    if total_m3 < 1.0 and boxes <= 15:
        shipment_type = "Короба (до 1 м³)"
        rf_delivery = max(2_500.0, boxes * float(wh["delivery_per_box_rub"]))
        palletizing = 0.0
    else:
        shipment_type = f"Монопаллеты 120×80 ({pallets} пал.)"
        rf_delivery = pallets * float(wh["delivery_per_pallet_rub"])
        palletizing = pallets * float(wh["pallet_wrap_rub"])

    acceptance = units * float(wh["acceptance_per_unit_rub"])
    cz_codes = units * CZ_CODE_PRICE_GROSS_2026 if inp.requires_cz else 0.0
    cn_labeling = units * max(0.0, float(inp.cn_labeling_rub_per_unit))

    total_fbo = rf_delivery + palletizing + acceptance + cz_codes + cn_labeling

    return FboPackingResult(
        warehouse_id=wh["id"],
        warehouse_name=wh["name"],
        marketplace=wh["marketplace"],
        partner_name=inp.partner_name,
        sku_title=inp.sku_title,
        vendor_code=inp.vendor_code,
        barcode=inp.barcode,
        hs_code=inp.hs_code,
        total_units=units,
        units_per_box=per_box,
        total_boxes=boxes,
        box_volume_m3=round(box_m3, 4),
        total_volume_m3=round(total_m3, 3),
        total_gross_kg=round(total_kg, 2),
        pallets_required=pallets,
        shipment_type=shipment_type,
        rf_fbo_delivery_rub=round(rf_delivery, 2),
        palletizing_rub=round(palletizing, 2),
        acceptance_rub=round(acceptance, 2),
        cz_codes_rub=round(cz_codes, 2),
        cn_labeling_rub=round(cn_labeling, 2),
        fbo_total_cost_rub=round(total_fbo, 2),
        fbo_cost_per_unit_rub=round(total_fbo / units, 2),
    )


def build_fbo_packing_xlsx(inp: FboPackingInput, res: FboPackingResult) -> tuple[str, bytes]:
    """Генерирует готовый Excel (.xlsx) упаковочный лист + ТЗ складу в КНР с живыми формулами."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "FBO Packing List"

    navy = PatternFill("solid", fgColor="0F172A")
    emerald = PatternFill("solid", fgColor="DCFCE7")
    soft = PatternFill("solid", fgColor="F8FAFC")
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("A1:J1")
    ws["A1"] = f"VEDBOTEN · FBO PACKING LIST & CHINA WAREHOUSE SPEC ({res.marketplace.upper()})"
    ws["A1"].font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    ws["A1"].fill = navy
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 30

    meta_rows = [
        ("Дата спецификации", date.today().strftime("%d.%m.%Y"), "Экспорт-партнёр КНР", res.partner_name),
        ("Маркетплейс / Склад FBO", res.warehouse_name, "Тип отгрузки", res.shipment_type),
        (
            "Требование маркировки КНР",
            "Баркод МП (EAN-13) + DataMatrix Честный ЗНАК на каждую единицу + ШК короба"
            if inp.requires_cz
            else "Баркод МП (EAN-13) на каждую единицу + ШК короба на 2 стороны мастер-короба",
            "Код ТН ВЭД ЕАЭС",
            res.hs_code,
        ),
    ]
    for r_idx, (k1, v1, k2, v2) in enumerate(meta_rows, start=3):
        ws[f"A{r_idx}"] = k1
        ws[f"A{r_idx}"].font = Font(bold=True, size=10)
        ws.merge_cells(f"B{r_idx}:E{r_idx}")
        ws[f"B{r_idx}"] = v1
        ws[f"F{r_idx}"] = k2
        ws[f"F{r_idx}"].font = Font(bold=True, size=10)
        ws.merge_cells(f"G{r_idx}:J{r_idx}")
        ws[f"G{r_idx}"] = v2

    headers = [
        "Артикул (Vendor Code)",
        "Наименование товара",
        "Баркод МП (EAN-13)",
        "Кол-во, шт.",
        "Шт. в коробе",
        "Кол-во коробов",
        "Габариты короба (Д×Ш×В, см)",
        "Объём 1 кор., м³",
        "Итого объём, м³",
        "Итого брутто, кг",
    ]
    hdr_row = 7
    for col_i, h in enumerate(headers, start=1):
        cell = ws.cell(row=hdr_row, column=col_i, value=h)
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.fill = navy
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
    ws.row_dimensions[hdr_row].height = 28

    row = 8
    ws.cell(row=row, column=1, value=res.vendor_code)
    ws.cell(row=row, column=2, value=res.sku_title)
    ws.cell(row=row, column=3, value=res.barcode)
    ws.cell(row=row, column=4, value=res.total_units)
    ws.cell(row=row, column=5, value=res.units_per_box)
    ws.cell(row=row, column=6, value=f"=ROUNDUP(D{row}/E{row},0)")
    ws.cell(row=row, column=7, value=f"{inp.box_length_cm:g}×{inp.box_width_cm:g}×{inp.box_height_cm:g}")
    ws.cell(row=row, column=8, value=round(res.box_volume_m3, 4))
    ws.cell(row=row, column=9, value=f"=F{row}*H{row}")
    ws.cell(row=row, column=10, value=f"=F{row}*{float(inp.box_gross_kg):.2f}")
    for c_i in range(1, 11):
        c = ws.cell(row=row, column=c_i)
        c.border = border
        c.alignment = Alignment(horizontal="center" if c_i != 2 else "left", vertical="center")
    ws.cell(row=row, column=4).number_format = "#,##0"
    ws.cell(row=row, column=6).number_format = "#,##0"
    ws.cell(row=row, column=8).number_format = "0.0000"
    ws.cell(row=row, column=9).number_format = "0.000"
    ws.cell(row=row, column=10).number_format = "#,##0.00"

    # Блок расчёта стоимости FBO-доставки и маркировки
    cost_start = 11
    ws[f"A{cost_start}"] = "СМЕТА ПОДГОТОВКИ В КНР И ПОСТАВКИ FBO В РФ (2026)"
    ws[f"A{cost_start}"].font = Font(bold=True, size=11, color="0F172A")

    cost_rows = [
        ("Европаллеты 120×80×180 см (расчётно)", f"=MAX(1,ROUNDUP(I8/{EUROPALLET_MAX_CBM},0),ROUNDUP(J8/{EUROPALLET_MAX_KG},0))", "пал."),
        ("Стикеровка на складе партнёра в КНР (баркод МП / ЧЗ)", res.cn_labeling_rub, "₽"),
        ("Коды маркировки «Честный ЗНАК» (0,61 ₽/код с НДС 22%)", res.cz_codes_rub, "₽"),
        ("Доставка РФ (консолидация МСК → склад FBO)", res.rf_fbo_delivery_rub, "₽"),
        ("Паллетирование / стрейч / паллетные листы", res.palletizing_rub, "₽"),
        ("Приёмка на складе FBO (ориентир)", res.acceptance_rub, "₽"),
    ]
    for offset, (label, val, unit_lbl) in enumerate(cost_rows, start=1):
        rr = cost_start + offset
        ws.merge_cells(f"A{rr}:D{rr}")
        ws[f"A{rr}"] = label
        ws[f"A{rr}"].fill = soft
        ws[f"E{rr}"] = val
        ws[f"F{rr}"] = unit_lbl
        if unit_lbl == "₽":
            ws[f"E{rr}"].number_format = "#,##0.00"
        for col_let in ("A", "B", "C", "D", "E", "F"):
            ws[f"{col_let}{rr}"].border = border

    tot_r = cost_start + len(cost_rows) + 1
    ws.merge_cells(f"A{tot_r}:D{tot_r}")
    ws[f"A{tot_r}"] = "ИТОГО РАСХОДЫ НА ПОДГОТОВКУ КНР + ПОСТАВКУ FBO"
    ws[f"A{tot_r}"].font = Font(bold=True)
    ws[f"E{tot_r}"] = f"=SUM(E{cost_start + 2}:E{tot_r - 1})"
    ws[f"E{tot_r}"].font = Font(bold=True)
    ws[f"E{tot_r}"].number_format = "#,##0.00"
    ws[f"F{tot_r}"] = "₽"
    for col_let in ("A", "B", "C", "D", "E", "F"):
        ws[f"{col_let}{tot_r}"].fill = emerald
        ws[f"{col_let}{tot_r}"].border = border

    unit_r = tot_r + 1
    ws.merge_cells(f"A{unit_r}:D{unit_r}")
    ws[f"A{unit_r}"] = "На 1 единицу товара (FBO + стикеровка КНР)"
    ws[f"E{unit_r}"] = f"=E{tot_r}/D8"
    ws[f"E{unit_r}"].number_format = "#,##0.00"
    ws[f"F{unit_r}"] = "₽/шт."
    for col_let in ("A", "B", "C", "D", "E", "F"):
        ws[f"{col_let}{unit_r}"].border = border

    col_widths = [20, 32, 18, 12, 12, 14, 22, 14, 14, 15]
    for i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    safe_mp = "WB" if res.marketplace == "Wildberries" else "Ozon"
    fname = f"FBO_Packing_List_{safe_mp}_{res.total_units}pcs.xlsx"
    return fname, buf.getvalue()
