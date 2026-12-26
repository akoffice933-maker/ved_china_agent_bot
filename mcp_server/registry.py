"""Единый реестр MCP tools (11), resources (7) и prompts (3) поверх детерминированного ядра."""
from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from config import settings
from core.advisor import match_faq_offline, recommend_payment_contour
from core.calculator import (
    CHANNEL_META,
    TAX_META,
    QuoteInput,
    calculate_agent_margin,
    calculate_foreign_agent_vat_risk,
    calculate_import_quote,
    calculate_usn_breakeven,
    compare_channels_for_client,
    fmt_pct,
    fmt_rub,
)
from core.cbr_rates import fetch_cbr_rates
from core.documents import (
    CLAUSES,
    COMPLIANCE_CHECKLIST_TEXT,
    build_agent_report_docx,
    build_quote_docx,
)
from core.knowledge_base import FAQ_ITEMS, KNOWLEDGE_DATE, REGULATION_FACTS
from core.link_scheme import build_product_scheme
from core.logistics import (
    CARGO_PROFILES,
    CUSTOMS_FEE_TIERS_2026,
    CZ_CODE_PRICE_GROSS_2026,
    ROUTE_META,
    SPOT_KBK_2026,
    LandedCostInput,
    calculate_customs_fee_2026,
    calculate_landed_cost,
    compare_all_routes_for_profile,
)
from core.product_parser import fetch_and_parse_product
from core.storage import Storage, get_storage
from core.supabase_storage import SupabaseStorage
from core.vision_extractor import build_product_from_vision_data, extract_product_from_image, parse_llm_json_5layer

DOCS_OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "mcp_docs"


def _strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text)


def _safe_slug(raw: str, fallback: str = "doc") -> str:
    cleaned = re.sub(r"[^A-Za-zА-Яа-яЁё0-9_-]+", "_", (raw or "").strip()).strip("_")
    return cleaned[:48] or fallback


def _get_storage() -> Storage | SupabaseStorage:
    return get_storage(
        db_path=settings.db_path,
        supabase_url=settings.supabase_url,
        supabase_service_role_key=settings.supabase_service_role_key,
    )


def _require_positive(args: dict[str, Any], key: str) -> float:
    if key not in args or args[key] is None:
        raise ValueError(f"Отсутствует обязательный параметр: {key}")
    val = float(args[key])
    if val <= 0:
        raise ValueError(f"Параметр {key} должен быть > 0")
    return val


# ==============================================================================
# MCP TOOLS (11)
# ==============================================================================
MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_cbr_rates",
        "description": (
            "Получить актуальные официальные курсы ЦБ РФ (CNY, USD, EUR) и ключевую ставку "
            "(кэш 4 ч с резервной базой на 23.12.2026)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "force_refresh": {
                    "type": "boolean",
                    "description": "Принудительно обновить курсы с cbr.ru (по умолчанию false).",
                    "default": False,
                }
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Курсы ЦБ РФ",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "calculate_import_quote",
        "description": (
            "Точный расчёт партии импорта ООО РФ → Китай по правилам 2026 г.: курс ЦБ, спред FX, "
            "вознаграждение агента, НДС 22% на агента, пошлина, ввозной НДС (22%/10%/УСН без вычета/ст. 150), "
            "Cash-out, чистая себестоимость, риск ст. 40 ТК ЕАЭС, УНК (181-И / № 7489-У) и кэш-разрыв по НДС."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount": {"type": "number", "exclusiveMinimum": 0, "description": "Сумма инвойса в валюте."},
                "currency": {"type": "string", "enum": ["CNY", "USD", "EUR", "RUB"], "default": "CNY"},
                "tax_mode": {
                    "type": "string",
                    "enum": ["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"],
                    "description": "Налоговый режим ООО РФ.",
                },
                "channel": {
                    "type": "string",
                    "enum": ["bank_a", "agent_osno", "agent_usn", "crypto_v"],
                    "description": "Официальный платёжный канал (по умолчанию подбирается под tax_mode).",
                },
                "freight_rub": {"type": "number", "minimum": 0, "default": 0, "description": "Доставка + страховка до границы ЕАЭС, ₽."},
                "duty_pct": {"type": "number", "minimum": 0, "maximum": 100, "default": 10, "description": "Ставка ввозной пошлины, %."},
                "customs_fee_rub": {"type": "number", "minimum": 0, "default": 0, "description": "Таможенный сбор, ₽."},
                "agent_fee_pct": {"type": "number", "minimum": 0, "default": 2.5, "description": "Комиссия канала/агента, %."},
                "fx_spread_pct": {"type": "number", "minimum": 0, "default": 1.0, "description": "Спред к курсу ЦБ, %."},
                "fx_rate": {"type": "number", "exclusiveMinimum": 0, "description": "Опционально переопределить курс ЦБ."},
                "include_fee_in_tc": {"type": "boolean", "default": False, "description": "Консервативно включить комиссию агента в тамож. стоимость (ст. 40 ТК ЕАЭС)."},
                "vat_hold_months": {"type": "number", "minimum": 0, "default": 3.0, "description": "Срок заморозки ввозного НДС на ОСНО, мес."},
            },
            "required": ["amount", "tax_mode"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Расчёт импортной партии (РФ → КНР)",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "compare_payment_channels",
        "description": (
            "Сравнить все 4 официальных канала оплаты ООО РФ → Китай (Контур А: ВТБ/CIPS, "
            "Контур Б: Агент ОСНО, Контур Б: Агент УСН, Контур В: ФЗ № 282-ФЗ без A7A5) "
            "и отсортировать по чистой себестоимости партии."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount": {"type": "number", "exclusiveMinimum": 0},
                "currency": {"type": "string", "enum": ["CNY", "USD", "EUR", "RUB"], "default": "CNY"},
                "tax_mode": {"type": "string", "enum": ["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"], "default": "osno22"},
                "freight_rub": {"type": "number", "minimum": 0, "default": 0},
                "duty_pct": {"type": "number", "minimum": 0, "maximum": 100, "default": 10},
                "customs_fee_rub": {"type": "number", "minimum": 0, "default": 0},
                "agent_fee_pct": {"type": "number", "minimum": 0, "default": 2.5},
                "fx_spread_pct": {"type": "number", "minimum": 0, "default": 1.0},
                "fx_rate": {"type": "number", "exclusiveMinimum": 0},
            },
            "required": ["amount"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Сравнение 4 каналов оплаты",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "calculate_usn_breakeven",
        "description": (
            "Сравнить спецставки УСН 5% / 7% (без вычета ввозного НДС 22%) с общей ставкой 22% (с вычетом) "
            "с учётом «ловушки 12 кварталов» (ФЗ № 425-ФЗ). Возвращает точки безубыточности и прибыль."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "revenue_gross_rub": {"type": "number", "exclusiveMinimum": 0, "description": "Годовая выручка с НДС, ₽."},
                "vatable_costs_gross_rub": {"type": "number", "minimum": 0, "description": "Импорт + облагаемые закупки с НДС 22%, ₽."},
                "sales_type": {"type": "string", "enum": ["b2b", "b2c"], "default": "b2c"},
                "usn_tax_object": {"type": "string", "enum": ["dr15", "d6"], "default": "dr15"},
            },
            "required": ["revenue_gross_rub", "vatable_costs_gross_rub"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Анализ УСН 5%/7% vs НДС 22%",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "recommend_payment_contour",
        "description": (
            "Подобрать оптимальный официальный маршрут (А / Б-ОСНО / Б-УСН / В или ручная санкционная проверка) "
            "по категории ТН ВЭД, банку КНР, налоговому режиму и сумме сделки."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "tnved_group": {"type": "string", "enum": ["clean", "dual", "sanct"], "default": "clean"},
                "china_bank": {"type": "string", "enum": ["vtb", "regional", "big4"], "default": "big4"},
                "tax_mode": {"type": "string", "enum": ["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"], "default": "osno22"},
                "amount_rub": {"type": "number", "minimum": 0, "default": 5000000},
                "need_speed": {"type": "boolean", "default": False},
            },
            "required": ["tnved_group", "china_bank"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Подбор платёжного контура А/Б/В",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "calculate_foreign_agent_vat_risk",
        "description": (
            "Оценить риск доначисления агентского НДС 22/122 (ст. 148/161 НК РФ — даже на УСН!), "
            "штрафа 20% (ст. 123 НК) и худшего налога у источника 25% (ст. 309/310 НК) для иностранного агента."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "fee_rub": {"type": "number", "exclusiveMinimum": 0, "description": "Вознаграждение иностранного агента, ₽."},
            },
            "required": ["fee_rub"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Риск НДС иностранного агента (ст. 148/161)",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "calculate_agent_margin",
        "description": (
            "Рассчитать внутреннюю юнит-экономику сервиса платёжного агента: "
            "выручку от клиента, НДС 22% (ОСНО vs УСН), себестоимость субагента и валовую маржу."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount": {"type": "number", "exclusiveMinimum": 0, "description": "Сумма инвойса в валюте."},
                "currency": {"type": "string", "enum": ["CNY", "USD", "EUR", "RUB"], "default": "CNY"},
                "fx_rate": {"type": "number", "exclusiveMinimum": 0},
                "client_fee_pct": {"type": "number", "minimum": 0, "default": 2.5},
                "client_spread_pct": {"type": "number", "minimum": 0, "default": 1.0},
                "subagent_cost_pct": {"type": "number", "minimum": 0, "default": 1.4},
                "subagent_spread_pct": {"type": "number", "minimum": 0, "default": 0.3},
                "bank_cost_rub": {"type": "number", "minimum": 0, "default": 0},
                "agent_on_osno": {"type": "boolean", "default": True},
            },
            "required": ["amount"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Юнит-экономика (маржа) платёжного агента",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "generate_quote_docx",
        "description": (
            "Сгенерировать брендированное Коммерческое предложение (КП, .docx) с расчётом партии и "
            "сравнением 4 официальных каналов. Сохраняет файл в data/mcp_docs/ (опционально возвращает base64)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount": {"type": "number", "exclusiveMinimum": 0},
                "currency": {"type": "string", "enum": ["CNY", "USD", "EUR", "RUB"], "default": "CNY"},
                "tax_mode": {"type": "string", "enum": ["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"], "default": "osno22"},
                "channel": {"type": "string", "enum": ["bank_a", "agent_osno", "agent_usn", "crypto_v"]},
                "freight_rub": {"type": "number", "minimum": 0, "default": 0},
                "duty_pct": {"type": "number", "minimum": 0, "maximum": 100, "default": 10},
                "customs_fee_rub": {"type": "number", "minimum": 0, "default": 0},
                "agent_fee_pct": {"type": "number", "minimum": 0, "default": 2.5},
                "fx_spread_pct": {"type": "number", "minimum": 0, "default": 1.0},
                "fx_rate": {"type": "number", "exclusiveMinimum": 0},
                "client_name": {"type": "string", "default": "Уважаемый клиент"},
                "recommendation_title": {"type": "string", "default": ""},
                "include_comparison": {"type": "boolean", "default": True},
                "include_base64": {"type": "boolean", "default": False},
            },
            "required": ["amount", "tax_mode"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Генерация КП (.docx)",
            "readOnlyHint": False,
            "idempotentHint": False,
            "openWorldHint": True,
        },
    },
    {
        "name": "generate_agent_report_docx",
        "description": (
            "Сгенерировать проект Отчёта агента по ст. 1008 ГК РФ (.docx) с защитным разделением "
            "транзитной суммы, курсовой разницы, банковских комиссий и вознаграждения (НДС 22% / УСН)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount": {"type": "number", "exclusiveMinimum": 0},
                "currency": {"type": "string", "enum": ["CNY", "USD", "EUR", "RUB"], "default": "CNY"},
                "tax_mode": {"type": "string", "enum": ["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"], "default": "osno22"},
                "channel": {"type": "string", "enum": ["bank_a", "agent_osno", "agent_usn", "crypto_v"], "default": "agent_osno"},
                "agent_fee_pct": {"type": "number", "minimum": 0, "default": 2.5},
                "fx_spread_pct": {"type": "number", "minimum": 0, "default": 1.0},
                "fx_rate": {"type": "number", "exclusiveMinimum": 0},
                "contract_no": {"type": "string", "default": "___/2026"},
                "invoice_no": {"type": "string", "default": "INV-___"},
                "principal_name": {"type": "string", "default": "ООО «Принципал»"},
                "supplier_name": {"type": "string", "default": "Китайский поставщик (KNR Co., Ltd.)"},
                "include_base64": {"type": "boolean", "default": False},
            },
            "required": ["amount"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Генерация отчёта агента ст. 1008 ГК РФ (.docx)",
            "readOnlyHint": False,
            "idempotentHint": False,
            "openWorldHint": True,
        },
    },
    {
        "name": "search_ved_faq",
        "description": (
            "Поиск по встроенной базе знаний ВЭД 2026: A7A5, УСН без НДС / 20 млн / 5% / 7%, "
            "крипта/USDT и ФЗ № 282-ФЗ, НБК № 42, УНК 7489-У, агент-нерезидент (148/161), ЕАЭС, ст. 40 ТК ЕАЭС."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 2, "description": "Вопрос или ключевое слово."}
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Поиск по базе знаний ВЭД 2026",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "save_client_lead",
        "description": (
            "Сохранить заявку клиента (лид) в общую SQLite-базу сервиса (единую с Telegram-ботом)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "contact": {"type": "string", "minLength": 3, "description": "Телефон, @telegram или email."},
                "company_name": {"type": "string", "default": ""},
                "amount": {"type": "number", "minimum": 0},
                "currency": {"type": "string", "default": "CNY"},
                "tax_mode": {"type": "string", "default": ""},
                "channel": {"type": "string", "default": ""},
                "comment": {"type": "string", "default": ""},
                "tg_user_id": {"type": "integer", "default": 0},
                "tg_username": {"type": "string", "default": "mcp_client"},
            },
            "required": ["contact"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Сохранить заявку клиента (лид)",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
    {
        "name": "calculate_customs_fee_2026",
        "description": (
            "Точный расчёт таможенного сбора за 1 ДТ по ПП РФ от 23.10.2025 № 1638 (с 01.01.2026): "
            "шкала 1 231–73 860 ₽ и фикс. ставка 73 860 ₽ для радиоэлектроники."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "customs_value_rub": {"type": "number", "minimum": 0, "description": "Таможенная стоимость ДТ, ₽."},
                "is_radioelectronics": {"type": "boolean", "default": False, "description": "Товар из перечня радиоэлектроники."},
            },
            "required": ["customs_value_rub"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Таможенный сбор ПП РФ № 1638 (2026)",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "calculate_landed_cost_route",
        "description": (
            "Полный расчёт Landed Cost партии РФ → Китай по выбранному маршруту с разделением фрахта "
            "ДО/ПОСЛЕ границы ЕАЭС (ст. 40 ТК ЕАЭС), сборами ПП № 1638, «Честным ЗНАКом» 0,61 ₽, сертификацией и СПОТ."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount_cny": {"type": "number", "exclusiveMinimum": 0},
                "route": {"type": "string", "enum": ["sea_rail", "direct_rail", "auto_rf", "auto_eaeu", "air_svo"], "default": "direct_rail"},
                "tax_mode": {"type": "string", "enum": ["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"], "default": "osno22"},
                "weight_kg": {"type": "number", "exclusiveMinimum": 0, "default": 1500},
                "volume_m3": {"type": "number", "exclusiveMinimum": 0, "default": 6.5},
                "units": {"type": "integer", "minimum": 1, "default": 1500},
                "duty_pct": {"type": "number", "minimum": 0, "maximum": 100, "default": 10},
                "freight_total_usd": {"type": "number", "minimum": 0, "default": 2025},
                "broker_dt_rub": {"type": "number", "minimum": 0, "default": 17000},
                "svh_terminal_rub": {"type": "number", "minimum": 0, "default": 28000},
                "cert_rub": {"type": "number", "minimum": 0, "default": 21500},
                "requires_cz": {"type": "boolean", "default": False},
                "is_radioelectronics": {"type": "boolean", "default": False},
                "cny_rate": {"type": "number", "exclusiveMinimum": 0},
                "usd_rate": {"type": "number", "exclusiveMinimum": 0},
            },
            "required": ["amount_cny", "route"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Полный Landed Cost маршрута (2026)",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "compare_delivery_routes",
        "description": (
            "Сравнить все 5 официальных маршрутов доставки (Море+ЖД, Прямое ЖД, Авто РФ, Авто ЕАЭС+СПОТ, Авиа) "
            "для одного из 3 эталонных профилей (small_500kg / lcl_500k / fcl_40hq)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile_code": {"type": "string", "enum": ["small_500kg", "lcl_500k", "fcl_40hq"], "default": "lcl_500k"},
                "tax_mode": {"type": "string", "enum": ["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"], "default": "osno22"},
                "cny_rate": {"type": "number", "exclusiveMinimum": 0},
                "usd_rate": {"type": "number", "exclusiveMinimum": 0},
            },
            "required": ["profile_code"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Сравнение 5 маршрутов доставки (2026)",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "analyze_product_url",
        "description": (
            "Считать ссылку на товар (Alibaba, 1688, Made-in-China, Taobao и др. — с SSRF-защитой), "
            "рассчитать полную цену с доставкой и таможней по 5 официальным маршрутам 2026 и вернуть пошаговую схему действий."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "minLength": 8, "description": "HTTP/HTTPS ссылка на карточку товара."},
                "qty": {"type": "integer", "minimum": 1, "description": "Количество единиц в партии (необязательно)."},
                "unit_price": {"type": "number", "exclusiveMinimum": 0, "description": "Цена за 1 шт. (переопределяет считанную)."},
                "currency": {"type": "string", "enum": ["CNY", "USD", "EUR", "RUB"]},
                "unit_weight_kg": {"type": "number", "exclusiveMinimum": 0, "description": "Вес 1 шт., кг."},
                "tax_mode": {"type": "string", "enum": ["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"], "default": "osno22"},
                "html_override": {"type": "string", "description": "Опциональный HTML карточки (для офлайн-парсинга / обхода капчи)."},
                "cny_rate": {"type": "number", "exclusiveMinimum": 0},
                "usd_rate": {"type": "number", "exclusiveMinimum": 0},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Анализ ссылки на товар + Landed Cost + схема",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "analyze_product_image",
        "description": (
            "Распознать карточку товара со скриншота/фото (1688, Taobao, Alibaba, прайс-лист — base64 либо готовый vision_json) "
            "и рассчитать полную цену по 5 официальным маршрутам 2026 + схему действий."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_base64": {"type": "string", "description": "Base64 содержимого PNG/JPG скриншота карточки."},
                "mime_type": {"type": "string", "default": "image/jpeg"},
                "caption_hint": {"type": "string", "description": "Комментарий (напр. название, 500 шт, вес 0.4 кг)."},
                "vision_json": {"type": "string", "description": "Опционально: JSON уже распознанной карточки (обходит внешний Vision API)."},
                "qty": {"type": "integer", "minimum": 1},
                "tax_mode": {"type": "string", "enum": ["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"], "default": "osno22"},
                "cny_rate": {"type": "number", "exclusiveMinimum": 0},
                "usd_rate": {"type": "number", "exclusiveMinimum": 0},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Распознавание скриншота товара + Landed Cost + схема",
            "readOnlyHint": True,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
]


# ==============================================================================
# MCP RESOURCES (7)
# ==============================================================================
MCP_RESOURCES: list[dict[str, Any]] = [
    {
        "uri": "ved://rates/cbr",
        "name": "cbr-rates",
        "description": "Официальные курсы ЦБ РФ (CNY, USD, EUR) и ключевая ставка.",
        "mimeType": "application/json",
    },
    {
        "uri": "ved://rules/2026",
        "name": "regulation-facts-2026",
        "description": "Нормативные константы РФ/КНР на 23.12.2026 (НДС 22%, УСН 20 млн / 272.5 / 490.5, 7489-У, 282-ФЗ).",
        "mimeType": "application/json",
    },
    {
        "uri": "ved://clauses/third_party",
        "name": "clause-third-party",
        "description": "Оговорка о платеже через 3-е лицо (в ВЭД-контракт с поставщиком КНР).",
        "mimeType": "text/plain",
    },
    {
        "uri": "ved://clauses/agency_rf",
        "name": "clause-agency-rf",
        "description": "Оговорка в агентский договор РФ (защита НДС 22% и ст. 40 ТК ЕАЭС).",
        "mimeType": "text/plain",
    },
    {
        "uri": "ved://clauses/crypto_282",
        "name": "clause-crypto-282",
        "description": "Оговорка для цифровых расчётов (Контур В, ФЗ № 282-ФЗ, через 3-ю страну).",
        "mimeType": "text/plain",
    },
    {
        "uri": "ved://compliance/checklist",
        "name": "compliance-checklist-10",
        "description": "Предплатёжный комплаенс-чеклист из 10 пунктов (ООО РФ → Китай, 2026).",
        "mimeType": "text/plain",
    },
    {
        "uri": "ved://faq/all",
        "name": "faq-knowledge-base",
        "description": "Полная база FAQ по оплатам РФ → КНР 2026 (JSON).",
        "mimeType": "application/json",
    },
    {
        "uri": "ved://logistics/customs_2026",
        "name": "logistics-customs-2026",
        "description": "Шкала таможенных сборов ПП РФ № 1638, «Честный ЗНАК» 0,61 ₽, КБК СПОТ и 5 маршрутов (JSON).",
        "mimeType": "application/json",
    },
]


# ==============================================================================
# MCP PROMPTS (3)
# ==============================================================================
MCP_PROMPTS: list[dict[str, Any]] = [
    {
        "name": "analyze_import_deal",
        "description": "Комплексный расчёт сделки РФ → КНР: курсы ЦБ, сравнение 4 каналов, выбор контура и проверка УНК/ст. 40.",
        "arguments": [
            {"name": "amount", "description": "Сумма инвойса", "required": True},
            {"name": "currency", "description": "CNY / USD / EUR / RUB", "required": True},
            {"name": "tax_mode", "description": "osno22 / osno10 / usn_exempt / usn5 / usn7 / art150", "required": True},
            {"name": "china_bank", "description": "vtb / regional / big4", "required": False},
        ],
    },
    {
        "name": "usn_vs_osno_audit",
        "description": "Аудит налоговой ставки: УСН 5% / 7% (без вычета) vs общая ставка 22% (с вычетом и правилом 12 кварталов).",
        "arguments": [
            {"name": "revenue_gross_rub", "description": "Годовая выручка с НДС, ₽", "required": True},
            {"name": "vatable_costs_gross_rub", "description": "Импорт + закупки с НДС 22%, ₽", "required": True},
            {"name": "sales_type", "description": "b2b или b2c", "required": True},
        ],
    },
    {
        "name": "prepayment_compliance_check",
        "description": "Предплатёжная проверка договора и рисков (A7A5, НДС 22/122 для нерезидента, ст. 40 ТК ЕАЭС, 10-пунктный чеклист).",
        "arguments": [
            {"name": "supplier_country_bank", "description": "Страна/банк получателя", "required": True},
            {"name": "is_foreign_agent", "description": "true если договор с иностранным агентом", "required": False},
        ],
    },
]


# ==============================================================================
# TOOL EXECUTION
# ==============================================================================
def _ok_result(structured: dict[str, Any], text: str | None = None) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": text or json.dumps(structured, ensure_ascii=False, indent=2)}],
        "structuredContent": structured,
        "isError": False,
    }


def _err_result(message: str) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": f"Ошибка: {message}"}],
        "isError": True,
    }


async def _resolve_fx(args: dict[str, Any], currency: str) -> tuple[float, str, str]:
    rates = await fetch_cbr_rates()
    if args.get("fx_rate") is not None:
        return float(args["fx_rate"]), rates.date, "override"
    return rates.rate_for(currency), rates.date, rates.source


async def _build_quote_from_args(args: dict[str, Any]) -> tuple[QuoteInput, Any, str]:
    amount = _require_positive(args, "amount")
    currency = str(args.get("currency", "CNY")).upper()
    tax_mode = args.get("tax_mode", "osno22")
    default_ch = "agent_usn" if tax_mode in ("usn_exempt", "usn5", "usn7") else "agent_osno"
    channel = args.get("channel") or default_ch
    fx, fx_date, _ = await _resolve_fx(args, currency)
    rates = await fetch_cbr_rates()
    inp = QuoteInput(
        amount=amount,
        currency=currency,
        fx_rate=fx,
        channel=channel,
        tax_mode=tax_mode,
        freight_rub=float(args.get("freight_rub", 0.0)),
        duty_pct=float(args.get("duty_pct", settings.default_duty_pct)),
        customs_fee_rub=float(args.get("customs_fee_rub", 0.0)),
        agent_fee_pct=float(args.get("agent_fee_pct", settings.default_agent_fee_pct)),
        fx_spread_pct=float(args.get("fx_spread_pct", settings.default_fx_spread_pct)),
        include_fee_in_tc=bool(args.get("include_fee_in_tc", False)),
        key_rate_pct=rates.key_rate,
        vat_hold_months=float(args.get("vat_hold_months", 3.0)),
    )
    return inp, calculate_import_quote(inp), fx_date


def _save_docx(filename: str, data: bytes, include_base64: bool) -> dict[str, Any]:
    DOCS_OUT_DIR.mkdir(parents=True, exist_ok=True)
    target = (DOCS_OUT_DIR / filename).resolve()
    if DOCS_OUT_DIR.resolve() not in target.parents:
        raise ValueError("Недопустимый путь сохранения файла")
    target.write_bytes(data)
    out: dict[str, Any] = {
        "file_path": str(target),
        "filename": filename,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }
    if include_base64:
        out["content_base64"] = base64.b64encode(data).decode("ascii")
    return out


async def call_mcp_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Выполняет MCP tool по имени и возвращает стандартный CallToolResult."""
    args = arguments or {}
    try:
        if name == "get_cbr_rates":
            rates = await fetch_cbr_rates(force=bool(args.get("force_refresh", False)))
            data = {
                "date": rates.date,
                "source": rates.source,
                "CNY": rates.cny,
                "USD": rates.usd,
                "EUR": rates.eur,
                "KEY_RATE_PCT": rates.key_rate,
            }
            text = (
                f"Курсы ЦБ РФ на {rates.date} ({rates.source}): "
                f"CNY = {rates.cny:.4f} ₽, USD = {rates.usd:.4f} ₽, EUR = {rates.eur:.4f} ₽, "
                f"ключевая ставка = {rates.key_rate:.2f}%."
            )
            return _ok_result(data, text)

        if name == "calculate_import_quote":
            inp, res, fx_date = await _build_quote_from_args(args)
            data = {
                "fx_date": fx_date,
                "currency": inp.currency,
                "amount": inp.amount,
                "fx_rate": inp.fx_rate,
                "channel": inp.channel,
                "channel_label": CHANNEL_META[inp.channel]["short"],
                "tax_mode": inp.tax_mode,
                "tax_mode_label": TAX_META[inp.tax_mode]["label"],
                "goods_rub": round(res.goods_rub, 2),
                "spread_rub": round(res.spread_rub, 2),
                "fee_net_rub": round(res.fee_net_rub, 2),
                "agent_vat_rub": round(res.agent_vat_rub, 2),
                "freight_rub": round(res.freight_rub, 2),
                "customs_value_rub": round(res.customs_value_rub, 2),
                "duty_rub": round(res.duty_rub, 2),
                "import_vat_rate_pct": res.import_vat_rate_pct,
                "import_vat_rub": round(res.import_vat_rub, 2),
                "customs_fee_rub": round(res.customs_fee_rub, 2),
                "cash_out_rub": round(res.cash_out_rub, 2),
                "recoverable_vat_rub": round(res.recoverable_vat_rub, 2),
                "net_cost_rub": round(res.net_cost_rub, 2),
                "pay_infra_nonrecov_rub": round(res.pay_infra_nonrecov_rub, 2),
                "pay_infra_pct": round(res.pay_infra_pct, 2),
                "deductible": res.deductible,
                "need_unk": res.need_unk,
                "vat_cash_gap_cost_rub": round(res.vat_cash_gap_cost_rub, 2),
                "st40_delta_duty_rub": round(res.st40_delta_duty_rub, 2),
                "st40_delta_vat_rub": round(res.st40_delta_vat_rub, 2),
                "formatted": {
                    "goods": fmt_rub(res.goods_rub),
                    "cash_out": fmt_rub(res.cash_out_rub),
                    "net_cost": fmt_rub(res.net_cost_rub),
                    "pay_infra_pct": fmt_pct(res.pay_infra_pct),
                },
            }
            text = (
                f"Расчёт {inp.amount:,.2f} {inp.currency} ({TAX_META[inp.tax_mode]['label']} | {CHANNEL_META[inp.channel]['short']}):\n"
                f"• Товар по курсу {inp.fx_rate:.4f}: {fmt_rub(res.goods_rub)}\n"
                f"• Спред + комиссия (без НДС): {fmt_rub(res.spread_rub)} + {fmt_rub(res.fee_net_rub)} | НДС агента: {fmt_rub(res.agent_vat_rub)}\n"
                f"• Пошлина ({fmt_pct(inp.duty_pct, 1)}): {fmt_rub(res.duty_rub)} | Ввозной НДС ({int(res.import_vat_rate_pct)}%): {fmt_rub(res.import_vat_rub)}\n"
                f"• Cash-out: {fmt_rub(res.cash_out_rub)} | Чистая себестоимость: {fmt_rub(res.net_cost_rub)} ({fmt_pct(res.pay_infra_pct)})\n"
                f"• УНК (181-И): {'ОБЯЗАТЕЛЕН (≥ 3 млн ₽)' if res.need_unk else 'не требуется'}"
            )
            return _ok_result(data, text)

        if name == "compare_payment_channels":
            amount = _require_positive(args, "amount")
            currency = str(args.get("currency", "CNY")).upper()
            tax_mode = args.get("tax_mode", "osno22")
            fx, fx_date, _ = await _resolve_fx(args, currency)
            comp = compare_channels_for_client(
                amount=amount,
                currency=currency,
                fx_rate=fx,
                tax_mode=tax_mode,
                freight_rub=float(args.get("freight_rub", 0.0)),
                duty_pct=float(args.get("duty_pct", settings.default_duty_pct)),
                customs_fee_rub=float(args.get("customs_fee_rub", 0.0)),
                agent_fee_pct=float(args.get("agent_fee_pct", settings.default_agent_fee_pct)),
                fx_spread_pct=float(args.get("fx_spread_pct", settings.default_fx_spread_pct)),
            )
            rows = [
                {
                    "label": lbl,
                    "channel": r.input.channel,
                    "fee_and_spread_rub": round(r.fee_net_rub + r.spread_rub, 2),
                    "agent_vat_rub": round(r.agent_vat_rub, 2),
                    "cash_out_rub": round(r.cash_out_rub, 2),
                    "net_cost_rub": round(r.net_cost_rub, 2),
                    "pay_infra_pct": round(r.pay_infra_pct, 2),
                    "st40_delta_duty_rub": round(r.st40_delta_duty_rub, 2),
                }
                for lbl, r in sorted(comp, key=lambda pair: pair[1].net_cost_rub)
            ]
            lines = [f"Сравнение 4 каналов для {amount:,.2f} {currency} (курс {fx:.4f} на {fx_date}, {TAX_META[tax_mode]['label']}):"]
            for idx, row in enumerate(rows, 1):
                lines.append(
                    f"{idx}. {row['label']} → чистая себест. {fmt_rub(row['net_cost_rub'])}, "
                    f"cash-out {fmt_rub(row['cash_out_rub'])} ({fmt_pct(row['pay_infra_pct'])})"
                )
            return _ok_result({"fx_date": fx_date, "ranked_channels": rows}, "\n".join(lines))

        if name == "calculate_usn_breakeven":
            be = calculate_usn_breakeven(
                revenue_gross_rub=_require_positive(args, "revenue_gross_rub"),
                vatable_costs_gross_rub=float(args.get("vatable_costs_gross_rub", 0.0)),
                sales_type=args.get("sales_type", "b2c"),
                usn_tax_object=args.get("usn_tax_object", "dr15"),
            )
            data = {
                "sales_type": be.sales_type,
                "usn_tax_object": be.usn_tax_object,
                "revenue_gross_rub": round(be.revenue_gross_rub, 2),
                "vatable_costs_gross_rub": round(be.vatable_costs_gross_rub, 2),
                "cost_share_pct": round(be.cost_share_pct, 2),
                "be_5_vs_22_pct": round(be.be_5_vs_22_pct, 2),
                "be_7_vs_22_pct": round(be.be_7_vs_22_pct, 2),
                "profit_on_5_rub": round(be.profit_on_5_rub, 2),
                "profit_on_7_rub": round(be.profit_on_7_rub, 2),
                "profit_on_22_rub": round(be.profit_on_22_rub, 2),
                "recommended_rate": be.recommended_rate,
                "rationale": be.rationale,
            }
            text = (
                f"Рекомендация: {be.recommended_rate} (доля C/P = {fmt_pct(be.cost_share_pct, 1)}; "
                f"пороги 5% vs 22% = {fmt_pct(be.be_5_vs_22_pct, 1)}, 7% vs 22% = {fmt_pct(be.be_7_vs_22_pct, 1)}).\n"
                f"Прибыль: 5% = {fmt_rub(be.profit_on_5_rub)} | 7% = {fmt_rub(be.profit_on_7_rub)} | 22% = {fmt_rub(be.profit_on_22_rub)}.\n"
                f"{be.rationale}"
            )
            return _ok_result(data, text)

        if name == "recommend_payment_contour":
            rec = recommend_payment_contour(
                tnved_group=args.get("tnved_group", "clean"),
                china_bank=args.get("china_bank", "big4"),
                tax_mode=args.get("tax_mode", "osno22"),
                amount_rub=float(args.get("amount_rub", 5_000_000)),
                need_speed=bool(args.get("need_speed", False)),
            )
            data = {
                "contour_code": rec.contour_code,
                "title": rec.title,
                "risk_level": rec.risk_level,
                "summary": rec.summary,
                "action_items": rec.action_items,
                "warnings": rec.warnings,
            }
            text = f"{rec.title} [риск: {rec.risk_level}]\n{rec.summary}"
            return _ok_result(data, text)

        if name == "calculate_foreign_agent_vat_risk":
            fee = _require_positive(args, "fee_rub")
            r = calculate_foreign_agent_vat_risk(fee)
            data = {k: round(v, 2) for k, v in r.items()}
            text = (
                f"Риск по вознаграждению {fmt_rub(fee)} (иностранный агент):\n"
                f"• НДС 22/122 (ст. 148/161 НК РФ): {fmt_rub(r['vat_22_122_inside'])} (сверх: {fmt_rub(r['vat_22_on_top'])})\n"
                f"• Штраф 20% (ст. 123 НК): {fmt_rub(r['penalty_st123_20pct'])}\n"
                f"• Худший налог у источника 25% (ст. 309/310 НК): {fmt_rub(r['withholding_25_worst'])}"
            )
            return _ok_result(data, text)

        if name == "calculate_agent_margin":
            amount = _require_positive(args, "amount")
            currency = str(args.get("currency", "CNY")).upper()
            fx, fx_date, _ = await _resolve_fx(args, currency)
            m = calculate_agent_margin(
                amount=amount,
                fx_rate=fx,
                client_fee_pct=float(args.get("client_fee_pct", settings.default_agent_fee_pct)),
                client_spread_pct=float(args.get("client_spread_pct", settings.default_fx_spread_pct)),
                subagent_cost_pct=float(args.get("subagent_cost_pct", settings.default_subagent_cost_pct)),
                subagent_spread_pct=float(args.get("subagent_spread_pct", settings.default_subagent_spread_pct)),
                bank_cost_rub=float(args.get("bank_cost_rub", 0.0)),
                agent_on_osno=bool(args.get("agent_on_osno", True)),
            )
            data = {
                "fx_date": fx_date,
                "currency": currency,
                "fx_rate": fx,
                "goods_rub": round(m.goods_rub, 2),
                "client_total_rub": round(m.client_total_rub, 2),
                "client_fee_net_rub": round(m.client_fee_net_rub, 2),
                "client_agent_vat_rub": round(m.client_agent_vat_rub, 2),
                "client_fx_spread_rub": round(m.client_fx_spread_rub, 2),
                "subagent_cost_rub": round(m.subagent_cost_rub, 2),
                "subagent_spread_rub": round(m.subagent_spread_rub, 2),
                "bank_cost_rub": round(m.bank_cost_rub, 2),
                "gross_profit_rub": round(m.gross_profit_rub, 2),
                "gross_margin_pct": round(m.gross_margin_pct, 2),
            }
            text = (
                f"Маржа агента по сделке {amount:,.0f} {currency} ({fmt_rub(m.goods_rub)}): "
                f"валовая прибыль {fmt_rub(m.gross_profit_rub)} ({fmt_pct(m.gross_margin_pct)}), "
                f"НДС клиенту {fmt_rub(m.client_agent_vat_rub)}, счёт клиенту {fmt_rub(m.client_total_rub)}."
            )
            return _ok_result(data, text)

        if name == "generate_quote_docx":
            inp, res, fx_date = await _build_quote_from_args(args)
            comp = (
                compare_channels_for_client(
                    amount=inp.amount,
                    currency=inp.currency,
                    fx_rate=inp.fx_rate,
                    tax_mode=inp.tax_mode,
                    freight_rub=inp.freight_rub,
                    duty_pct=inp.duty_pct,
                    customs_fee_rub=inp.customs_fee_rub,
                    agent_fee_pct=inp.agent_fee_pct,
                    fx_spread_pct=inp.fx_spread_pct,
                )
                if args.get("include_comparison", True)
                else None
            )
            docx_bytes = build_quote_docx(
                res,
                comparison=comp,
                client_name=str(args.get("client_name", "Уважаемый клиент")),
                recommendation_title=str(args.get("recommendation_title", "")),
            )
            fname = f"KP_{int(inp.amount)}_{inp.currency}_{_safe_slug(inp.tax_mode)}.docx"
            meta = _save_docx(fname, docx_bytes, bool(args.get("include_base64", False)))
            meta["fx_date"] = fx_date
            meta["net_cost_rub"] = round(res.net_cost_rub, 2)
            meta["cash_out_rub"] = round(res.cash_out_rub, 2)
            text = (
                f"Сформировано КП: {meta['file_path']} ({meta['size_bytes']} байт). "
                f"Cash-out: {fmt_rub(res.cash_out_rub)}, чистая себестоимость: {fmt_rub(res.net_cost_rub)}."
            )
            return _ok_result(meta, text)

        if name == "generate_agent_report_docx":
            inp, res, fx_date = await _build_quote_from_args({**args, "tax_mode": args.get("tax_mode", "osno22")})
            contract_no = str(args.get("contract_no", "___/2026"))
            invoice_no = str(args.get("invoice_no", "INV-___"))
            docx_bytes = build_agent_report_docx(
                res,
                contract_no=contract_no,
                invoice_no=invoice_no,
                principal_name=str(args.get("principal_name", "ООО «Принципал»")),
                supplier_name=str(args.get("supplier_name", "Китайский поставщик (KNR Co., Ltd.)")),
            )
            fname = f"Otchet_1008GK_{int(inp.amount)}_{inp.currency}_{_safe_slug(invoice_no, 'inv')}.docx"
            meta = _save_docx(fname, docx_bytes, bool(args.get("include_base64", False)))
            meta["fx_date"] = fx_date
            text = f"Сформирован Отчёт агента по ст. 1008 ГК РФ: {meta['file_path']} ({meta['size_bytes']} байт)."
            return _ok_result(meta, text)

        if name == "search_ved_faq":
            query = str(args.get("query", "")).strip()
            if len(query) < 2:
                return _err_result("Запрос должен содержать минимум 2 символа.")
            matched = match_faq_offline(query)
            if matched:
                return _ok_result(
                    {"matched": True, "query": query, "answer": _strip_html(matched), "knowledge_date": KNOWLEDGE_DATE},
                    _strip_html(matched),
                )
            available = [{"key": k, "title": v["title"]} for k, v in FAQ_ITEMS.items()]
            return _ok_result(
                {"matched": False, "query": query, "available_topics": available},
                "Точного совпадения нет. Доступные темы:\n" + "\n".join(f"• {a['key']}: {a['title']}" for a in available),
            )

        if name == "save_client_lead":
            contact = str(args.get("contact", "")).strip()
            if len(contact) < 3:
                return _err_result("Поле contact обязательно (минимум 3 символа).")
            storage = _get_storage()
            lead_id = storage.add_lead(
                tg_user_id=int(args.get("tg_user_id", 0) or 0),
                tg_username=str(args.get("tg_username", "mcp_client")),
                contact=contact,
                company_name=str(args.get("company_name", "")),
                amount=float(args["amount"]) if args.get("amount") is not None else None,
                currency=str(args.get("currency", "CNY")),
                tax_mode=str(args.get("tax_mode", "")),
                channel=str(args.get("channel", "")),
                comment=str(args.get("comment", "")),
            )
            return _ok_result(
                {"lead_id": lead_id, "contact": contact, "db_path": str(storage.db_path)},
                f"Заявка #{lead_id} сохранена в {storage.db_path}.",
            )

        if name == "calculate_customs_fee_2026":
            tc = float(args.get("customs_value_rub", 0.0))
            is_re = bool(args.get("is_radioelectronics", False))
            fee = calculate_customs_fee_2026(tc, is_radioelectronics=is_re)
            return _ok_result(
                {"customs_value_rub": tc, "is_radioelectronics": is_re, "fee_rub": fee, "basis": "ПП РФ от 23.10.2025 № 1638"},
                f"Таможенный сбор за 1 ДТ (ТС {fmt_rub(tc)}, РЭ={'ДА' if is_re else 'НЕТ'}): {fmt_rub(fee)} (ПП РФ № 1638).",
            )

        if name == "calculate_landed_cost_route":
            rates = await fetch_cbr_rates()
            cny = float(args["cny_rate"]) if args.get("cny_rate") else rates.cny
            usd = float(args["usd_rate"]) if args.get("usd_rate") else rates.usd
            tax_mode = args.get("tax_mode", "osno22")
            res = calculate_landed_cost(LandedCostInput(
                amount_cny=_require_positive(args, "amount_cny"),
                cny_rate=cny,
                usd_rate=usd,
                route=args.get("route", "direct_rail"),
                tax_mode=tax_mode,
                weight_kg=float(args.get("weight_kg", 1500.0)),
                volume_m3=float(args.get("volume_m3", 6.5)),
                units=int(args.get("units", 1500)),
                duty_pct=float(args.get("duty_pct", 10.0)),
                freight_total_usd=float(args.get("freight_total_usd", 2025.0)),
                agent_on_osno=tax_mode in ("osno22", "osno10", "art150"),
                broker_dt_rub=float(args.get("broker_dt_rub", 17000.0)),
                svh_terminal_rub=float(args.get("svh_terminal_rub", 28000.0)),
                cert_rub=float(args.get("cert_rub", 21500.0)),
                requires_cz=bool(args.get("requires_cz", False)),
                is_radioelectronics=bool(args.get("is_radioelectronics", False)),
                key_rate_pct=rates.key_rate,
            ))
            d = res.to_dict()
            text = (
                f"{res.route_name} ({res.days_range}): TC={fmt_rub(res.customs_value_rub)}, "
                f"сбор={fmt_rub(res.customs_fee_rub)}, пошлина={fmt_rub(res.duty_rub)}, НДС={fmt_rub(res.import_vat_rub)}, "
                f"Cash-out={fmt_rub(res.cash_out_rub)}, Net Landed={fmt_rub(res.net_landed_cost_rub)} "
                f"(+{fmt_pct(res.overhead_pct_of_goods, 1)} · {fmt_rub(res.cost_per_kg_rub)}/кг)."
            )
            return _ok_result(d, text)

        if name == "compare_delivery_routes":
            prof_code = args.get("profile_code", "lcl_500k")
            if prof_code not in CARGO_PROFILES:
                return _err_result(f"Неизвестный профиль: {prof_code}")
            rates = await fetch_cbr_rates()
            cny = float(args["cny_rate"]) if args.get("cny_rate") else rates.cny
            usd = float(args["usd_rate"]) if args.get("usd_rate") else rates.usd
            tax_mode = args.get("tax_mode", "osno22")
            items = compare_all_routes_for_profile(prof_code, tax_mode=tax_mode, cny_rate=cny, usd_rate=usd, key_rate_pct=rates.key_rate)
            rows = [
                {
                    "route": r.route,
                    "route_short": ROUTE_META[r.route]["short"],
                    "days_range": r.days_range,
                    "freight_total_rub": round(r.freight_total_rub, 2),
                    "customs_value_rub": round(r.customs_value_rub, 2),
                    "customs_fee_rub": round(r.customs_fee_rub, 2),
                    "cash_out_rub": round(r.cash_out_rub, 2),
                    "net_landed_cost_rub": round(r.net_landed_cost_rub, 2),
                    "overhead_pct": round(r.overhead_pct_of_goods, 2),
                    "cost_per_kg_rub": round(r.cost_per_kg_rub, 2),
                    "spot_security_deposit_rub": round(r.spot_security_deposit_rub, 2),
                }
                for r in items
            ]
            txt = "\n".join(
                f"• {x['route_short']} ({x['days_range']}): Net={fmt_rub(x['net_landed_cost_rub'])} (+{fmt_pct(x['overhead_pct'], 1)}, {fmt_rub(x['cost_per_kg_rub'])}/кг)"
                for x in rows
            )
            return _ok_result({"profile_code": prof_code, "tax_mode": tax_mode, "routes": rows}, txt)

        if name == "analyze_product_url":
            url = str(args.get("url", "")).strip()
            if not url:
                return _err_result("Поле url обязательно.")
            product = await fetch_and_parse_product(
                url,
                timeout_sec=settings.link_fetch_timeout_sec,
                crawl4ai_url=settings.crawl4ai_url,
                crawl4ai_token=settings.crawl4ai_token,
                apify_token=settings.apify_token,
                apify_1688_actor=settings.apify_1688_actor,
                scraper_api_url=settings.scraper_api_url,
                scraper_api_key=settings.scraper_api_key,
                html_override=args.get("html_override"),
            )
            rates = await fetch_cbr_rates()
            cny = float(args["cny_rate"]) if args.get("cny_rate") else rates.cny
            usd = float(args["usd_rate"]) if args.get("usd_rate") else rates.usd
            scheme = build_product_scheme(
                product,
                cny_rate=cny,
                usd_rate=usd,
                eur_rate=rates.eur,
                key_rate_pct=rates.key_rate,
                tax_mode=args.get("tax_mode", "osno22"),
                qty=int(args["qty"]) if args.get("qty") else None,
                unit_price=float(args["unit_price"]) if args.get("unit_price") else None,
                currency=args.get("currency"),
                unit_weight_kg=float(args["unit_weight_kg"]) if args.get("unit_weight_kg") else None,
                agent_fee_pct=settings.default_agent_fee_pct,
                fx_spread_pct=settings.default_fx_spread_pct,
                tnved_db_path=settings.tnved_db_path,
            )
            best = {r.route: r for r in scheme.routes}[scheme.recommended_route]
            txt = (
                f"{product.marketplace_label}: {product.title or 'товар'} | {scheme.qty} шт. × {scheme.unit_price:g} {scheme.currency} "
                f"= {fmt_rub(scheme.goods_rub)}. Оптимум: {ROUTE_META[best.route]['short']} ({best.days_range}) — "
                f"{fmt_rub(best.net_landed_cost_rub)} ({fmt_rub(best.cost_per_unit_rub)}/шт., +{fmt_pct(best.overhead_pct_of_goods, 1)}). "
                f"УНК={'ДА' if scheme.need_unk else 'НЕТ'}."
            )
            return _ok_result(scheme.to_dict(), txt)

        if name == "analyze_product_image":
            import base64 as _b64
            caption = str(args.get("caption_hint", "")).strip()
            if args.get("vision_json"):
                parsed = parse_llm_json_5layer(str(args["vision_json"]))
                product = build_product_from_vision_data(parsed, engine="vision_json", caption_hint=caption, source_ref="mcp_image")
            elif args.get("image_base64"):
                try:
                    raw_img = _b64.b64decode(str(args["image_base64"]))
                except Exception:
                    return _err_result("Некорректный base64 в image_base64.")
                product = await extract_product_from_image(
                    raw_img,
                    mime_type=str(args.get("mime_type", "image/jpeg")),
                    caption_hint=caption,
                    base_url=settings.effective_vision_base_url,
                    api_key=settings.effective_vision_api_key,
                    model=settings.effective_vision_model,
                )
            else:
                return _err_result("Передайте image_base64 или vision_json.")
            rates = await fetch_cbr_rates()
            cny = float(args["cny_rate"]) if args.get("cny_rate") else rates.cny
            usd = float(args["usd_rate"]) if args.get("usd_rate") else rates.usd
            scheme = build_product_scheme(
                product,
                cny_rate=cny,
                usd_rate=usd,
                eur_rate=rates.eur,
                key_rate_pct=rates.key_rate,
                tax_mode=args.get("tax_mode", "osno22"),
                qty=int(args["qty"]) if args.get("qty") else None,
                agent_fee_pct=settings.default_agent_fee_pct,
                fx_spread_pct=settings.default_fx_spread_pct,
                tnved_db_path=settings.tnved_db_path,
            )
            best = {r.route: r for r in scheme.routes}[scheme.recommended_route]
            txt = (
                f"Изображение ({product.fetch_engine}): {product.title or 'товар'} | {scheme.qty} шт. × "
                f"{scheme.unit_price:g} {scheme.currency} = {fmt_rub(scheme.goods_rub)}. "
                f"Оптимум: {ROUTE_META[best.route]['short']} — {fmt_rub(best.net_landed_cost_rub)} "
                f"({fmt_rub(best.cost_per_unit_rub)}/шт., +{fmt_pct(best.overhead_pct_of_goods, 1)})."
            )
            return _ok_result(scheme.to_dict(), txt)

        raise KeyError(f"Неизвестный инструмент MCP: {name}")
    except KeyError:
        raise
    except Exception as exc:
        return _err_result(str(exc))


# ==============================================================================
# RESOURCES READ
# ==============================================================================
async def read_mcp_resource(uri: str) -> dict[str, Any]:
    if uri == "ved://rates/cbr":
        rates = await fetch_cbr_rates()
        payload = {
            "date": rates.date,
            "source": rates.source,
            "CNY": rates.cny,
            "USD": rates.usd,
            "EUR": rates.eur,
            "KEY_RATE_PCT": rates.key_rate,
        }
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(payload, ensure_ascii=False, indent=2)}]}

    if uri == "ved://rules/2026":
        payload = {"knowledge_date": KNOWLEDGE_DATE, "regulations": REGULATION_FACTS}
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(payload, ensure_ascii=False, indent=2)}]}

    if uri.startswith("ved://clauses/"):
        key = uri.split("ved://clauses/", 1)[1]
        if key in CLAUSES:
            title, body = CLAUSES[key]
            return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": f"{title}\n\n{body}"}]}

    if uri == "ved://compliance/checklist":
        return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": _strip_html(COMPLIANCE_CHECKLIST_TEXT)}]}

    if uri == "ved://faq/all":
        clean_faq = {k: {"title": v["title"], "answer": _strip_html(v["answer"])} for k, v in FAQ_ITEMS.items()}
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(clean_faq, ensure_ascii=False, indent=2)}]}

    if uri == "ved://logistics/customs_2026":
        payload = {
            "customs_fee_tiers_pp1638": [[("inf" if c == float("inf") else c), f] for c, f in CUSTOMS_FEE_TIERS_2026],
            "cz_code_price_gross_rub": CZ_CODE_PRICE_GROSS_2026,
            "spot_kbk_2026": SPOT_KBK_2026,
            "routes": ROUTE_META,
            "profiles": {k: {"label": v["label"], "amount_cny": v["amount_cny"], "weight_kg": v["weight_kg"], "duty_pct": v["duty_pct"]} for k, v in CARGO_PROFILES.items()},
        }
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(payload, ensure_ascii=False, indent=2)}]}

    raise FileNotFoundError(f"Ресурс не найден: {uri}")


# ==============================================================================
# PROMPTS GET
# ==============================================================================
def get_mcp_prompt(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    a = arguments or {}
    if name == "analyze_import_deal":
        amount = a.get("amount", "500000")
        currency = a.get("currency", "CNY")
        tax_mode = a.get("tax_mode", "osno22")
        china_bank = a.get("china_bank", "big4")
        return {
            "description": "Пошаговый расчёт и выбор маршрута оплаты РФ → КНР (2026).",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"Сделай полный расчёт импортной сделки ООО РФ → Китай: {amount} {currency}, "
                            f"налоговый режим {tax_mode}, банк поставщика КНР: {china_bank}.\n"
                            "1. Вызови get_cbr_rates.\n"
                            "2. Вызови compare_payment_channels.\n"
                            "3. Вызови recommend_payment_contour.\n"
                            "4. Отметь обязанность УНК (181-И / № 7489-У), риск ст. 40 ТК ЕАЭС и напомни о запрете A7A5."
                        ),
                    },
                }
            ],
        }

    if name == "usn_vs_osno_audit":
        return {
            "description": "Налоговый аудит УСН 5%/7% vs общая ставка 22%.",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"Проведи сравнение УСН 5% / 7% (без вычета ввозного НДС 22%) vs 22% (с вычетом): "
                            f"выручка = {a.get('revenue_gross_rub', '50000000')} ₽, "
                            f"импорт и облагаемые закупки = {a.get('vatable_costs_gross_rub', '20000000')} ₽, "
                            f"тип продаж = {a.get('sales_type', 'b2c')}.\n"
                            "Вызови calculate_usn_breakeven и поясни риск «ловушки 12 кварталов» (ФЗ № 425-ФЗ)."
                        ),
                    },
                }
            ],
        }

    if name == "prepayment_compliance_check":
        is_foreign = str(a.get("is_foreign_agent", "false")).lower() == "true"
        extra = (
            " Так как используется иностранный агент, отдельно проверь риск НДС 22/122 через "
            "calculate_foreign_agent_vat_risk и формулировку предмета по пп. 4 vs пп. 5 п. 1 ст. 148 НК РФ."
            if is_foreign
            else ""
        )
        return {
            "description": "Предплатёжный комплаенс-контроль по 10 пунктам.",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"Проведи предплатёжную проверку перевода в банк/страну: "
                            f"{a.get('supplier_country_bank', 'КНР, ICBC')}. "
                            "Прочитай ресурс ved://compliance/checklist и проверь каждый пункт.{extra}"
                        ).replace("{extra}", extra),
                    },
                }
            ],
        }

    raise KeyError(f"Промпт не найден: {name}")
