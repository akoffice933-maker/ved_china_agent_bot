"""True API «Честный ЗНАК» (ГИС МТ / ЦРПТ) — клиент без серверного КриптоПро.

Архитектура (Волна 3):
  - Авторизация строго через браузерный КриптоПро ЭЦП Browser plug-in (`src/lib/cryptopro.ts`):
      1. `get_auth_challenge()` -> `GET /api/v3/true-api/auth/key` возвращает `{"uuid", "data"}`.
      2. Браузер пользователя подписывает `data` своим USB-токеном УКЭП (attached CAdES-BES Base64).
      3. `exchange_signed_challenge(uuid, signed_data_b64)` -> `POST /auth/simpleSignIn` возвращает
         временный Bearer-токен True API (TTL ~10 часов).
  - Токен и подпись передаются только в памяти одного HTTP-запроса, НИКОГДА не сохраняются в БД/логах.
  - Проверка статусов кодов КИЗ / DataMatrix (`POST /cises/info`) перед отгрузкой со склада в КНР или приёмкой FBO.
  - Генерация спецификации заявки на эмиссию КМ для импорта (`releaseMethodType="IMPORT"`, тариф 0,61 ₽ с НДС 22%
    в 2026 г.) и черновика документа ввода в оборот по ДТ/ГТД ФТС (`LP_INTRODUCE_GOODS_CROSSBORDER_FTS`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import httpx

TRUE_API_PROD_BASE = "https://markirovka.crpt.ru/api/v3/true-api"
TRUE_API_SANDBOX_BASE = "https://markirovka.sandbox.crptech.ru/api/v3/true-api"

CZ_CODE_PRICE_RUB_2026 = 0.61  # 0,50 ₽ + НДС 22% (с 01.01.2026)

CZ_PRODUCT_GROUPS_2026: list[dict[str, Any]] = [
    {
        "code": "lp",
        "name": "Одежда и текстиль (Легпром — 1/2/3 волны)",
        "tnved_prefixes": ["61", "62", "6302", "4203"],
        "mandatory_2026": True,
        "fts_doc_type": "LP_INTRODUCE_GOODS_CROSSBORDER_FTS",
        "note": "Обязательная маркировка до выпуска ДТ ФТС; оклейка DataMatrix на складе партнёра в КНР или СВХ.",
    },
    {
        "code": "shoes",
        "name": "Обувные товары",
        "tnved_prefixes": ["6401", "6402", "6403", "6404", "6405"],
        "mandatory_2026": True,
        "fts_doc_type": "LP_INTRODUCE_GOODS_CROSSBORDER_FTS",
        "note": "Требуется GTIN в Национальном каталоге (GS1 РУС / ГИС МТ) + код ТН ВЭД в гр. 31 ДТ.",
    },
    {
        "code": "perfumery",
        "name": "Духи и туалетная вода",
        "tnved_prefixes": ["3303"],
        "mandatory_2026": True,
        "fts_doc_type": "LP_INTRODUCE_GOODS_CROSSBORDER_FTS",
        "note": "Обязателен ДС/СГР и код маркировки на каждую потребительскую упаковку.",
    },
    {
        "code": "cosmetics",
        "name": "Косметика и бытовая химия (2025–2026)",
        "tnved_prefixes": ["3304", "3305", "3306", "3307", "3401", "3402"],
        "mandatory_2026": True,
        "fts_doc_type": "LP_INTRODUCE_GOODS_CROSSBORDER_FTS",
        "note": "Поэтапный ввод в 2025–2026 гг. (мыло, шампуни, косметика, средства ухода).",
    },
    {
        "code": "toys",
        "name": "Детские игры и игрушки (2025–2026)",
        "tnved_prefixes": ["9503", "9504"],
        "mandatory_2026": True,
        "fts_doc_type": "LP_INTRODUCE_GOODS_CROSSBORDER_FTS",
        "note": "Сертификат соответствия ТР ТС 008/2011 + регистрация карточек в Нацкаталоге.",
    },
    {
        "code": "electronics",
        "name": "Радиоэлектроника / светотехника / фото",
        "tnved_prefixes": ["8517", "8539", "9006", "9405"],
        "mandatory_2026": True,
        "fts_doc_type": "LP_INTRODUCE_GOODS_CROSSBORDER_FTS",
        "note": "Фототехника обязательна; смартфоны/ноутбуки/светотехника — по постановлению 2025–2026 гг.",
    },
    {
        "code": "bio",
        "name": "БАДы и спортивное питание",
        "tnved_prefixes": ["2106"],
        "mandatory_2026": True,
        "fts_doc_type": "LP_INTRODUCE_GOODS_CROSSBORDER_FTS",
        "note": "Обязательно СГР ЕАЭС; сверка GTIN до отгрузки из КНР.",
    },
    {
        "code": "tires",
        "name": "Шины и покрышки",
        "tnved_prefixes": ["4011"],
        "mandatory_2026": True,
        "fts_doc_type": "LP_INTRODUCE_GOODS_CROSSBORDER_FTS",
        "note": "Обязательная маркировка с 2020 г., агрегация в паллеты SSCC.",
    },
    {
        "code": "bicycles",
        "name": "Велосипеды и велосипедные рамы",
        "tnved_prefixes": ["8712", "8714"],
        "mandatory_2026": True,
        "fts_doc_type": "LP_INTRODUCE_GOODS_CROSSBORDER_FTS",
        "note": "Обязательная маркировка при ввозе в РФ.",
    },
    {
        "code": "homeware",
        "name": "Товары для дома / хозтовары (проверка по ТН ВЭД)",
        "tnved_prefixes": ["3924", "7323", "8215"],
        "mandatory_2026": False,
        "fts_doc_type": "LP_INTRODUCE_GOODS_CROSSBORDER_FTS",
        "note": "Большинство пластиковых/кухонных хозтоваров в 2026 без ЧЗ, но проверяйте конкретный 10-значный ТН ВЭД.",
    },
]

CZ_GROUPS_BY_CODE = {g["code"]: g for g in CZ_PRODUCT_GROUPS_2026}


class ChestnyZnakError(RuntimeError):
    """Понятная ошибка True API «Честный ЗНАК»."""


def _base_url(sandbox: bool = False) -> str:
    return TRUE_API_SANDBOX_BASE if sandbox else TRUE_API_PROD_BASE


def get_auth_challenge(sandbox: bool = False, timeout: float = 12.0) -> dict[str, Any]:
    """Шаг 1 True API: получает `uuid` и строку `data` для подписи УКЭП в браузере."""
    url = f"{_base_url(sandbox)}/auth/key"
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(url, headers={"Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise ChestnyZnakError(f"Нет связи с True API «Честный ЗНАК»: {exc}") from exc

    if resp.status_code != 200:
        raise ChestnyZnakError(f"True API /auth/key вернул HTTP {resp.status_code}: {resp.text[:220]}")

    payload = resp.json()
    uuid_val = str(payload.get("uuid") or "").strip()
    data_val = str(payload.get("data") or "").strip()
    if not uuid_val or not data_val:
        raise ChestnyZnakError("True API /auth/key вернул неполный challenge (нет uuid/data).")

    return {
        "uuid": uuid_val,
        "data": data_val,
        "sandbox": sandbox,
        "sign_mode": "attached_cades_bes_base64",
    }


def exchange_signed_challenge(
    uuid: str,
    signed_data_b64: str,
    inn: str = "",
    sandbox: bool = False,
    timeout: float = 12.0,
) -> dict[str, Any]:
    """Шаг 2 True API: обменивает подписанный в браузере challenge на transient Bearer-токен."""
    uuid_clean = str(uuid or "").strip()
    sig_clean = re.sub(r"\s+", "", str(signed_data_b64 or ""))
    if not uuid_clean or not sig_clean:
        raise ChestnyZnakError("Передайте `uuid` и подписанную строку `signed_data_b64` (CAdES-BES Base64).")

    body: dict[str, Any] = {"uuid": uuid_clean, "data": sig_clean}
    inn_digits = re.sub(r"\D+", "", str(inn or ""))
    if inn_digits:
        body["inn"] = inn_digits

    url = f"{_base_url(sandbox)}/auth/simpleSignIn"
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(
                url,
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                json=body,
            )
    except httpx.HTTPError as exc:
        raise ChestnyZnakError(f"Ошибка обмена подписи в True API: {exc}") from exc

    if resp.status_code != 200:
        raise ChestnyZnakError(
            f"True API /auth/simpleSignIn отклонил подпись (HTTP {resp.status_code}): {resp.text[:260]}"
        )

    payload = resp.json()
    token = str(payload.get("token") or "").strip()
    if not token:
        raise ChestnyZnakError("True API не вернул поле `token` — проверьте регистрацию УКЭП в ГИС МТ.")

    return {
        "token": token,
        "ttl_hours": 10,
        "sandbox": sandbox,
        "persisted": False,
    }


def check_cises_status(
    token: str,
    cises: list[str],
    product_group: str = "",
    sandbox: bool = False,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    """Шаг 3 True API: проверяет статусы кодов КИЗ / DataMatrix (до 50 шт. за запрос, Read-Only)."""
    tok = str(token or "").strip()
    if not tok:
        raise ChestnyZnakError("Передайте временный Bearer-токен True API (получите его через подпись УКЭП).")

    clean_cises = [str(c).strip() for c in (cises or []) if str(c).strip()][:50]
    if not clean_cises:
        raise ChestnyZnakError("Укажите хотя бы один код КИЗ / DataMatrix (31+ символ) для проверки.")

    url = f"{_base_url(sandbox)}/cises/info"
    params = {"pg": product_group.strip()} if product_group.strip() else None
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(
                url,
                params=params,
                headers={
                    "Authorization": f"Bearer {tok}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                json=clean_cises,
            )
    except httpx.HTTPError as exc:
        raise ChestnyZnakError(f"Ошибка запроса /cises/info: {exc}") from exc

    if resp.status_code == 401:
        raise ChestnyZnakError("Токен True API истёк или недействителен (401). Повторите подпись УКЭП.")
    if resp.status_code != 200:
        raise ChestnyZnakError(f"True API /cises/info вернул HTTP {resp.status_code}: {resp.text[:260]}")

    raw_items = resp.json()
    if not isinstance(raw_items, list):
        raise ChestnyZnakError("Неожиданный формат ответа /cises/info.")

    out: list[dict[str, Any]] = []
    for item in raw_items:
        info = item.get("cisInfo") if isinstance(item, dict) and isinstance(item.get("cisInfo"), dict) else item
        if not isinstance(info, dict):
            continue
        out.append(
            {
                "cis": str(info.get("cis") or info.get("requestedCis") or ""),
                "gtin": str(info.get("gtin") or ""),
                "product_name": str(info.get("productName") or ""),
                "status": str(info.get("status") or info.get("errorCode") or "UNKNOWN"),
                "owner_inn": str(info.get("ownerInn") or ""),
                "product_group": str(info.get("productGroup") or product_group),
                "emission_type": str(info.get("emissionType") or ""),
            }
        )
    return out


@dataclass
class CzImportOrderInput:
    product_group: str = "lp"
    gtin: str = "04600000000017"
    quantity: int = 1000
    importer_inn: str = "7700000000"
    tnved_code: str = "6109100000"
    sku_title: str = "Товар из КНР (1688)"
    partner_warehouse: str = "WhiteRoute · Иу / Гуанчжоу (КНР)"
    declaration_number: str = "10013160/000000/0000000"


def build_import_km_order_spec(inp: CzImportOrderInput) -> dict[str, Any]:
    """Формирует спецификацию эмиссии КМ (СУЗ `IMPORT`) + заготовку ввода по ГТД ФТС."""
    group = CZ_GROUPS_BY_CODE.get(inp.product_group) or CZ_GROUPS_BY_CODE["lp"]
    qty = max(1, min(1_000_000, int(inp.quantity)))
    gtin_digits = re.sub(r"\D+", "", inp.gtin or "").zfill(14)[:14]
    tnved_digits = re.sub(r"\D+", "", inp.tnved_code or "").ljust(10, "0")[:10]
    inn_digits = re.sub(r"\D+", "", inp.importer_inn or "") or "7700000000"

    emission_cost_rub = round(qty * CZ_CODE_PRICE_RUB_2026, 2)

    suz_order_payload = {
        "productGroup": group["code"],
        "releaseMethodType": "IMPORT",
        "createMethodType": "SELF_MADE",
        "productionOrderId": f"VED-{group['code'].upper()}-{gtin_digits[-6:]}",
        "products": [
            {
                "gtin": gtin_digits,
                "quantity": qty,
                "serialNumberType": "OPERATOR",
                "cisType": "UNIT",
                "templateId": 10,
            }
        ],
    }

    fts_introduce_payload = {
        "document_format": "MANUAL",
        "type": group["fts_doc_type"],
        "product_group": group["code"],
        "declaration_number": inp.declaration_number,
        "participant_inn": inn_digits,
        "products": [
            {
                "gtin": gtin_digits,
                "tnved_code": tnved_digits,
                "quantity": qty,
                "country_of_origin": "CN",
                "certificate_type": "CONFORMITY_DECLARATION",
                "note": f"Оклейка DataMatrix на складе {inp.partner_warehouse} до таможенного выпуска",
            }
        ],
    }

    checklist = [
        f"1. Карточка GTIN {gtin_digits} (ТН ВЭД {tnved_digits}) описана и подписана УКЭП в Национальном каталоге ГИС МТ.",
        f"2. Пополнен лицевой счёт товарной группы «{group['code']}» в ЦРПТ на {emission_cost_rub:,.2f} ₽ ({qty:,} × 0,61 ₽ с НДС 22%).",
        f"3. Выгружены PDF/EPS-этикетки DataMatrix и переданы на склад партнёра ({inp.partner_warehouse}) вместе с FBO Packing List.",
        "4. В графе 31 ДТ ФТС указаны КИЗ/АИГ (коды агрегации SSCC на короба/паллеты) — после «Выпуск разрешён» статус переходит в INTRODUCED.",
    ]

    return {
        "product_group": group["code"],
        "product_group_name": group["name"],
        "mandatory_2026": group["mandatory_2026"],
        "gtin": gtin_digits,
        "tnved_code": tnved_digits,
        "quantity": qty,
        "code_price_rub": CZ_CODE_PRICE_RUB_2026,
        "emission_cost_rub": emission_cost_rub,
        "suz_order_payload": suz_order_payload,
        "fts_introduce_payload": fts_introduce_payload,
        "checklist": checklist,
        "dry_run": True,
    }
