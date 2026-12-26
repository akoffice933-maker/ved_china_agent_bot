"""Универсальный LLM-адаптер (OpenAI-compatible / YandexGPT / GigaChat) с Tool Calling и офлайн-fallback."""
from __future__ import annotations

import json
import logging
import uuid
from typing import Any

import httpx

from config import settings
from core.advisor import (
    match_faq_offline,
    recommend_payment_contour,
    try_quick_calc_offline,
)
from core.calculator import (
    QuoteInput,
    calculate_import_quote,
    calculate_usn_breakeven,
    fmt_pct,
    fmt_rub,
)
from core.cbr_rates import RatesSnapshot, fetch_cbr_rates
from core.knowledge_base import SYSTEM_PROMPT

logger = logging.getLogger(__name__)

# Схема инструментов (OpenAI function calling)
OPENAI_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "calculate_import_quote",
            "description": "Точный расчёт партии импорта ООО РФ → Китай (с НДС 22%/10%, УСН без вычета, ст. 150 НК, пошлина, комиссия агента, УНК).",
            "parameters": {
                "type": "object",
                "properties": {
                    "amount": {"type": "number", "description": "Сумма инвойса"},
                    "currency": {"type": "string", "enum": ["CNY", "USD", "EUR", "RUB"]},
                    "tax_mode": {"type": "string", "enum": ["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"]},
                    "channel": {"type": "string", "enum": ["bank_a", "agent_osno", "agent_usn", "crypto_v"]},
                    "freight_rub": {"type": "number", "description": "Доставка до границы ЕАЭС в рублях (по умолчанию 0)"},
                    "duty_pct": {"type": "number", "description": "Ставка ввозной пошлины в % (по умолчанию 10)"},
                    "customs_fee_rub": {"type": "number", "description": "Таможенный сбор в рублях (по умолчанию 0)"},
                    "agent_fee_pct": {"type": "number", "description": "Комиссия канала/агента в %"},
                    "fx_spread_pct": {"type": "number", "description": "Спред к курсу ЦБ в %"},
                },
                "required": ["amount", "currency", "tax_mode"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_usn_breakeven",
            "description": "Сравнение УСН 5%/7% (без вычета ввозного НДС 22%) vs общая ставка 22% (с вычетом). Возвращает точку безубыточности и прибыль.",
            "parameters": {
                "type": "object",
                "properties": {
                    "revenue_gross_rub": {"type": "number", "description": "Выручка с НДС в рублях"},
                    "vatable_costs_gross_rub": {"type": "number", "description": "Сумма импорта и облагаемых закупок с НДС 22% в рублях"},
                    "sales_type": {"type": "string", "enum": ["b2b", "b2c"]},
                    "usn_tax_object": {"type": "string", "enum": ["dr15", "d6"]},
                },
                "required": ["revenue_gross_rub", "vatable_costs_gross_rub"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recommend_payment_contour",
            "description": "Подбор оптимального официального платёжного контура (А/Б/В) по коду ТН ВЭД, банку КНР и налоговому режиму.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tnved_group": {"type": "string", "enum": ["clean", "dual", "sanct"]},
                    "china_bank": {"type": "string", "enum": ["vtb", "regional", "big4"]},
                    "tax_mode": {"type": "string", "enum": ["osno22", "osno10", "usn_exempt", "usn5", "usn7", "art150"]},
                    "amount_rub": {"type": "number"},
                    "need_speed": {"type": "boolean"},
                },
                "required": ["tnved_group", "china_bank"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_cbr_rates",
            "description": "Получить актуальные официальные курсы ЦБ РФ (CNY, USD, EUR) и ключевую ставку.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


async def execute_tool(name: str, args: dict[str, Any], rates: RatesSnapshot) -> str:
    """Выполняет детерминированный инструмент агента и возвращает JSON-строку."""
    if name == "get_cbr_rates":
        return json.dumps({
            "date": rates.date, "source": rates.source,
            "CNY": rates.cny, "USD": rates.usd, "EUR": rates.eur,
            "KEY_RATE_PCT": rates.key_rate,
        }, ensure_ascii=False)

    if name == "calculate_import_quote":
        cur = str(args.get("currency", "CNY")).upper()
        fx = rates.rate_for(cur)
        tax_mode = args.get("tax_mode", "osno22")
        default_ch = "agent_usn" if tax_mode in ("usn_exempt", "usn5", "usn7") else "agent_osno"
        res = calculate_import_quote(
            QuoteInput(
                amount=float(args["amount"]),
                currency=cur,
                fx_rate=fx,
                channel=args.get("channel", default_ch),
                tax_mode=tax_mode,
                freight_rub=float(args.get("freight_rub", 0.0)),
                duty_pct=float(args.get("duty_pct", settings.default_duty_pct)),
                customs_fee_rub=float(args.get("customs_fee_rub", 0.0)),
                agent_fee_pct=float(args.get("agent_fee_pct", settings.default_agent_fee_pct)),
                fx_spread_pct=float(args.get("fx_spread_pct", settings.default_fx_spread_pct)),
                key_rate_pct=rates.key_rate,
            )
        )
        return json.dumps({
            "goods_rub": fmt_rub(res.goods_rub),
            "spread_rub": fmt_rub(res.spread_rub),
            "fee_net_rub": fmt_rub(res.fee_net_rub),
            "agent_vat_rub": fmt_rub(res.agent_vat_rub),
            "customs_value_rub": fmt_rub(res.customs_value_rub),
            "duty_rub": fmt_rub(res.duty_rub),
            "import_vat_rub": fmt_rub(res.import_vat_rub),
            "cash_out_rub": fmt_rub(res.cash_out_rub),
            "net_cost_rub": fmt_rub(res.net_cost_rub),
            "pay_infra_pct": fmt_pct(res.pay_infra_pct),
            "deductible": res.deductible,
            "need_unk": res.need_unk,
            "st40_delta_duty": fmt_rub(res.st40_delta_duty_rub),
            "st40_delta_vat": fmt_rub(res.st40_delta_vat_rub),
        }, ensure_ascii=False)

    if name == "calculate_usn_breakeven":
        be = calculate_usn_breakeven(
            revenue_gross_rub=float(args["revenue_gross_rub"]),
            vatable_costs_gross_rub=float(args["vatable_costs_gross_rub"]),
            sales_type=args.get("sales_type", "b2c"),
            usn_tax_object=args.get("usn_tax_object", "dr15"),
        )
        return json.dumps({
            "cost_share_pct": fmt_pct(be.cost_share_pct, 1),
            "be_5_vs_22_pct": fmt_pct(be.be_5_vs_22_pct, 1),
            "be_7_vs_22_pct": fmt_pct(be.be_7_vs_22_pct, 1),
            "profit_on_5_rub": fmt_rub(be.profit_on_5_rub),
            "profit_on_7_rub": fmt_rub(be.profit_on_7_rub),
            "profit_on_22_rub": fmt_rub(be.profit_on_22_rub),
            "recommended_rate": be.recommended_rate,
            "rationale": be.rationale,
        }, ensure_ascii=False)

    if name == "recommend_payment_contour":
        rec = recommend_payment_contour(
            tnved_group=args.get("tnved_group", "clean"),
            china_bank=args.get("china_bank", "big4"),
            tax_mode=args.get("tax_mode", "osno22"),
            amount_rub=float(args.get("amount_rub", 5_000_000)),
            need_speed=bool(args.get("need_speed", False)),
        )
        return json.dumps({
            "contour": rec.contour_code,
            "title": rec.title,
            "risk_level": rec.risk_level,
            "summary": rec.summary,
            "action_items": rec.action_items,
            "warnings": rec.warnings,
        }, ensure_ascii=False)

    return json.dumps({"error": f"Unknown tool: {name}"}, ensure_ascii=False)


class UniversalLLMAgent:
    """Поддерживает: openai_compat (OpenAI/DeepSeek/OpenRouter/Ollama), yandexgpt, gigachat и offline fallback."""

    def __init__(self) -> None:
        self._gigachat_token: str | None = None

    async def answer(self, user_text: str, history: list[dict[str, str]] | None = None) -> str:
        rates = await fetch_cbr_rates()
        if settings.llm_enabled:
            try:
                if settings.llm_provider == "openai_compat":
                    return await self._ask_openai_compat(user_text, history or [], rates)
                if settings.llm_provider == "yandexgpt":
                    return await self._ask_yandexgpt(user_text, history or [], rates)
                if settings.llm_provider == "gigachat":
                    return await self._ask_gigachat(user_text, history or [], rates)
            except Exception as exc:
                logger.exception("Ошибка LLM-провайдера (%s), переключаемся на офлайн-движок: %s", settings.llm_provider, exc)

        # Надёжный офлайн-движок (0 внешних зависимостей)
        return self._answer_offline(user_text, rates)

    def _answer_offline(self, user_text: str, rates: RatesSnapshot) -> str:
        calc_reply = try_quick_calc_offline(user_text, rates)
        if calc_reply:
            return calc_reply
        faq_reply = match_faq_offline(user_text)
        if faq_reply:
            return faq_reply
        return (
            "🤖 Работаю в <b>офлайн-режиме (точные алгоритмы 2026)</b>. Я не нашёл точного совпадения в FAQ — "
            "попробуйте один из вариантов:\n\n"
            "• Напишите сумму и режим, например: <code>500000 юаней осн</code> или <code>100k usd без ндс</code>\n"
            "• Спросите про: <i>A7A5</i>, <i>USDT в Китай</i>, <i>оплата физлицу / Alipay в КНР</i>, <i>УСН без НДС</i>, "
            "<i>УНК 7489-У</i>, <i>иностранный агент 148/161</i>, <i>ЕАЭС / Кыргызстан</i>, <i>ст. 40 ТК ЕАЭС</i>\n"
            "• Или воспользуйтесь кнопками меню ниже — для пошагового КП (.docx), сравнения 5%/7% vs 22% "
            "и генерации отчёта агента по ст. 1008 ГК РФ."
        )

    async def _ask_openai_compat(self, user_text: str, history: list[dict[str, str]], rates: RatesSnapshot) -> str:
        headers = {"Content-Type": "application/json"}
        if settings.llm_api_key:
            headers["Authorization"] = f"Bearer {settings.llm_api_key}"

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *history[-6:],
            {"role": "user", "content": user_text},
        ]
        url = f"{settings.llm_base_url}/chat/completions"

        async with httpx.AsyncClient(timeout=45.0) as client:
            for _ in range(3):  # макс. 3 шага tool-calling
                payload = {
                    "model": settings.llm_model,
                    "messages": messages,
                    "tools": OPENAI_TOOLS,
                    "tool_choice": "auto",
                    "temperature": 0.2,
                }
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
                msg = data["choices"][0]["message"]
                tool_calls = msg.get("tool_calls") or []
                if not tool_calls:
                    return (msg.get("content") or "").strip() or self._answer_offline(user_text, rates)

                messages.append(msg)
                for tc in tool_calls:
                    fn_name = tc["function"]["name"]
                    fn_args = json.loads(tc["function"].get("arguments") or "{}")
                    result_str = await execute_tool(fn_name, fn_args, rates)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": result_str,
                    })

        return self._answer_offline(user_text, rates)

    async def _ask_yandexgpt(self, user_text: str, history: list[dict[str, str]], rates: RatesSnapshot) -> str:
        """Базовый адаптер YandexGPT (в контекст автоматически подмешиваются живые курсы и быстрый расчёт)."""
        hint = try_quick_calc_offline(user_text, rates) or ""
        sys_txt = f"{SYSTEM_PROMPT}\nАктуальные курсы ЦБ ({rates.date}): CNY={rates.cny}, USD={rates.usd}, EUR={rates.eur}, КС={rates.key_rate}%."
        if hint:
            sys_txt += f"\nПредрасчёт (используй эти точные цифры):\n{hint}"

        msgs = [{"role": "system", "text": sys_txt}]
        for h in history[-6:]:
            msgs.append({"role": h["role"], "text": h["content"]})
        msgs.append({"role": "user", "text": user_text})

        model_uri = settings.yandex_model_uri or f"gpt://{settings.yandex_folder_id}/yandexgpt-lite/latest"
        payload = {
            "modelUri": model_uri,
            "completionOptions": {"stream": False, "temperature": 0.2, "maxTokens": 1200},
            "messages": msgs,
        }
        headers = {
            "Authorization": f"Api-Key {settings.yandex_api_key}",
            "x-folder-id": settings.yandex_folder_id,
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=35.0) as client:
            resp = await client.post(
                "https://llm.api.cloud.yandex.net/foundationModels/v1/completion",
                headers=headers, json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
            return data["result"]["alternatives"][0]["message"]["text"].strip()

    async def _get_gigachat_token(self, client: httpx.AsyncClient) -> str:
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "RqUID": str(uuid.uuid4()),
            "Authorization": f"Basic {settings.gigachat_auth_key}",
        }
        resp = await client.post(
            "https://ngw.devices.sberbank.ru:9443/api/v2/oauth",
            headers=headers, data={"scope": settings.gigachat_scope},
        )
        resp.raise_for_status()
        self._gigachat_token = resp.json()["access_token"]
        return self._gigachat_token

    async def _ask_gigachat(self, user_text: str, history: list[dict[str, str]], rates: RatesSnapshot) -> str:
        """Адаптер GigaChat (TLS-сертификат Минцифры нужно добавить в контейнер, см. README)."""
        hint = try_quick_calc_offline(user_text, rates) or ""
        sys_txt = f"{SYSTEM_PROMPT}\nКурсы ЦБ ({rates.date}): CNY={rates.cny}, USD={rates.usd}, EUR={rates.eur}, КС={rates.key_rate}%."
        if hint:
            sys_txt += f"\nПредрасчёт (используй эти цифры):\n{hint}"

        async with httpx.AsyncClient(timeout=35.0) as client:
            token = self._gigachat_token or await self._get_gigachat_token(client)
            payload = {
                "model": settings.gigachat_model,
                "temperature": 0.2,
                "messages": [
                    {"role": "system", "content": sys_txt},
                    *history[-6:],
                    {"role": "user", "content": user_text},
                ],
            }
            resp = await client.post(
                "https://gigachat.devices.sberbank.ru/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json=payload,
            )
            if resp.status_code == 401:
                token = await self._get_gigachat_token(client)
                resp = await client.post(
                    "https://gigachat.devices.sberbank.ru/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json=payload,
                )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()


llm_agent = UniversalLLMAgent()
