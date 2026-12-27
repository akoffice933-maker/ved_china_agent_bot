"""Поиск лучшей закупочной цены и фабрики на 1688 (Китай).

Архитектура вдохновлена:
  1. `shiyalun1126/1688-Price-comparison` (MIT):
     - Разделение кандидатов по визуальной/смысловой сверке: `exact` (полный аналог -> жёсткий рейтинг),
       `equivalent` (альтернатива -> для справки), `excluded` (не тот товар).
     - Нормализация ступенчатых цен и MOQ на единый базовый объём (`base_qty`, напр. 100 / 1000 шт.).
     - Приоритет верифицированного КП фабрики (`verified_quote_cny`) над витринной ценой (`标价`),
       с явным предупреждением, если минимум взят только с витрины.
     - Детерминированный SHA-256 fingerprint-кэш отчёта + готовый скрипт торга на китайском (`议价话术`).
  2. `data-x-api/ecommerce-data-api` (pay-per-call fallback без своего кластера прокси):
     - `POST /v1/alibaba_1688/products/image/search` ($0.015/вызов) — поиск аналогов на 1688 по URL картинки.
     - `GET  /v1/alibaba_1688/products/search` ($0.002/вызов) — поиск фабрик на 1688 по ключевым словам.
     - `GET  /v1/alibaba_1688/products/get` ($0.005/вызов) — карточка 1688 по offerId/URL.
     Ключ передаётся временно в памяти или через `DATAXAPI_API_KEY`, НИКОГДА не сохраняется в БД.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

DATAXAPI_BASE = "https://api.dataxapi.com/v1/alibaba_1688"
_FINGERPRINT_CACHE: dict[str, dict[str, Any]] = {}


@dataclass
class Supplier1688Candidate:
    offer_id: str
    title: str
    supplier_name: str = "Фабрика 1688"
    url: str = ""
    image_url: str = ""
    list_price_cny: float = 0.0
    verified_quote_cny: float | None = None
    moq: int = 10
    tier_prices: list[dict[str, Any]] = field(default_factory=list)  # [{"min_qty": 100, "price_cny": 12.5}]
    location: str = "КНР"
    repurchase_rate_pct: float | None = None
    has_fapiao_invoice: bool | None = None
    match_tier: str = "exact"  # "exact" | "equivalent" | "excluded" | "unverified"
    match_reason: str = ""
    source: str = "1688"
    is_reference_offer: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_1688_offer_id(url_or_id: str) -> str:
    s = str(url_or_id or "").strip()
    if s.isdigit() and len(s) >= 8:
        return s
    for pat in (r"/offer/(\d+)\.html", r"(?:offerId|item_id|object_id)=(\d+)"):
        m = re.search(pat, s)
        if m:
            return m.group(1)
    return ""


def compute_normalized_unit_price(cand: Supplier1688Candidate, base_qty: int) -> tuple[float, str]:
    """Приводит цену поставщика к базовому тиражу `base_qty` (приоритет у verified_quote_cny)."""
    if cand.verified_quote_cny is not None and cand.verified_quote_cny > 0:
        return round(float(cand.verified_quote_cny), 4), "verified_quote"

    best_tier_price = 0.0
    if cand.tier_prices:
        sorted_tiers = sorted(
            (t for t in cand.tier_prices if float(t.get("price_cny") or 0) > 0),
            key=lambda t: int(t.get("min_qty") or 1),
        )
        for t in sorted_tiers:
            if base_qty >= int(t.get("min_qty") or 1):
                best_tier_price = float(t["price_cny"])
        if best_tier_price <= 0 and sorted_tiers:
            best_tier_price = float(sorted_tiers[0]["price_cny"])

    if best_tier_price > 0:
        return round(best_tier_price, 4), "tier_list_price"
    return round(max(0.0, float(cand.list_price_cny or 0.0)), 4), "list_price"


def build_negotiation_script_cn(
    *,
    title: str,
    base_qty: int,
    target_price_cny: float,
    ask_fapiao: bool = True,
) -> dict[str, str]:
    """Генерирует готовый скрипт торга для AliWangWang / WeChat на китайском + перевод на русский."""
    price_hint = f"目标单价在 ¥{target_price_cny:.2f} 左右" if target_price_cny > 0 else "请给一下阶梯批发价"
    fapiao_cn = "请问能否开13%增值税专用发票（出口报关用）？" if ask_fapiao else ""
    cn = (
        f"您好！我们是长期出口俄罗斯的贸易公司，正在采购这款产品：{title[:60]}。\n"
        f"首单计划采购 {base_qty} 件，后续每月稳定复购，{price_hint}，请问这个数量最低实价是多少？\n"
        f"另外请发一下：\n"
        f"1. 外箱尺寸（长×宽×高 cm）、每箱数量和毛重（kg）；\n"
        f"2. 现货交期以及是否支持免费贴条码/箱唛；\n"
        f"3. {fapiao_cn or '含税/不含税价格分别是多少？'}\n"
        f"谢谢！"
    )
    ru = (
        f"Здравствуйте! Мы торговая компания, регулярно экспортируем в РФ, планируем закупку: {title[:60]}.\n"
        f"Первый заказ — {base_qty} шт. с ежемесячными повторными закупками"
        + (f", целевая цена около ¥{target_price_cny:.2f}/шт." if target_price_cny > 0 else ".")
        + " Подскажите минимальную реальную цену на этот объём?\n"
        "Также пришлите, пожалуйста:\n"
        "1. Габариты мастер-короба (Д×Ш×В см), кол-во в коробе и вес брутто (кг);\n"
        "2. Срок отгрузки со склада и возможность оклейки баркодов/маркировки коробов;\n"
        + ("3. Выдаёте ли китайскую НДС-фактуру 13% (Fapiao) для официального экспорта?" if ask_fapiao else "3. Цены с налогом и без налога.")
    )
    return {"zh": cn, "ru": ru}


def compute_comparison_fingerprint(
    candidates: list[Supplier1688Candidate],
    base_qty: int,
    cny_rate: float,
) -> str:
    payload = {
        "base_qty": base_qty,
        "cny_rate": round(cny_rate, 2),
        "items": [
            (c.offer_id, c.list_price_cny, c.verified_quote_cny, c.moq, c.match_tier)
            for c in candidates
        ],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def normalize_and_rank_1688_candidates(
    candidates: list[Supplier1688Candidate],
    *,
    title: str = "Товар с 1688",
    base_qty: int = 500,
    cny_rate: float = 12.24,
    reference_price_cny: float = 0.0,
) -> dict[str, Any]:
    """Схема shiyalun1126/1688-Price-comparison: слои exact/equivalent/excluded, нормализация MOQ и экономия."""
    qty = max(1, int(base_qty))
    fp = compute_comparison_fingerprint(candidates, qty, cny_rate)
    if fp in _FINGERPRINT_CACHE:
        return {**_FINGERPRINT_CACHE[fp], "fingerprint_cached": True}

    enriched: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, c in enumerate(candidates):
        oid = c.offer_id or f"cand-{idx + 1}"
        if oid in seen_ids:
            continue
        seen_ids.add(oid)
        norm_cny, price_source = compute_normalized_unit_price(c, qty)
        row = c.to_dict()
        row["offer_id"] = oid
        row["normalized_price_cny"] = norm_cny
        row["normalized_price_rub"] = round(norm_cny * cny_rate, 2)
        row["price_source"] = price_source
        row["meets_moq"] = qty >= max(1, int(c.moq or 1))
        enriched.append(row)

    exact = [r for r in enriched if r["match_tier"] == "exact" and r["normalized_price_cny"] > 0]
    equivalent = [r for r in enriched if r["match_tier"] == "equivalent" and r["normalized_price_cny"] > 0]
    excluded = [r for r in enriched if r["match_tier"] in ("excluded", "unverified") or r["normalized_price_cny"] <= 0]

    # Сортировка: сначала кто проходит по MOQ, затем по нормированной цене, затем по % повторных покупок
    exact.sort(key=lambda r: (not r["meets_moq"], r["normalized_price_cny"], -(r["repurchase_rate_pct"] or 0.0)))
    equivalent.sort(key=lambda r: (r["normalized_price_cny"], -(r["repurchase_rate_pct"] or 0.0)))

    best_exact = exact[0] if exact else None
    ref_cny = reference_price_cny
    if ref_cny <= 0:
        ref_row = next((r for r in exact if r.get("is_reference_offer")), None)
        ref_cny = ref_row["normalized_price_cny"] if ref_row else (exact[-1]["normalized_price_cny"] if len(exact) > 1 else 0.0)

    savings_per_unit_cny = 0.0
    savings_pct = 0.0
    savings_batch_rub = 0.0
    if best_exact and ref_cny > best_exact["normalized_price_cny"]:
        savings_per_unit_cny = round(ref_cny - best_exact["normalized_price_cny"], 4)
        savings_pct = round(savings_per_unit_cny / ref_cny * 100.0, 1)
        savings_batch_rub = round(savings_per_unit_cny * qty * cny_rate, 0)

    warnings: list[str] = []
    if best_exact and best_exact["price_source"] != "verified_quote":
        warnings.append(
            "Лучшая цена взята с витрины (标价) — на 1688 это часто рекламная цена. Подтвердите итоговую цену и наличие Fapiao через скрипт торга ниже."
        )
    if best_exact and best_exact.get("has_fapiao_invoice") is False:
        warnings.append(
            "У выбранного продавца не указана НДС-фактура (No Invoice / Fapiao) — уточните экспорт через торговый дом (WhiteRoute / Selby)."
        )

    target_negotiation_cny = round(best_exact["normalized_price_cny"] * 0.92, 2) if best_exact else round(ref_cny * 0.85, 2)
    negotiation = build_negotiation_script_cn(
        title=title,
        base_qty=qty,
        target_price_cny=target_negotiation_cny,
        ask_fapiao=True,
    )

    result = {
        "fingerprint": fp,
        "fingerprint_cached": False,
        "title": title,
        "base_qty": qty,
        "cny_rate": cny_rate,
        "reference_price_cny": round(ref_cny, 4),
        "best_factory": best_exact,
        "savings_per_unit_cny": savings_per_unit_cny,
        "savings_pct": savings_pct,
        "savings_batch_rub": savings_batch_rub,
        "exact_count": len(exact),
        "equivalent_count": len(equivalent),
        "excluded_count": len(excluded),
        "exact_candidates": exact,
        "equivalent_candidates": equivalent,
        "excluded_candidates": excluded,
        "warnings": warnings,
        "negotiation_script": negotiation,
        "search_links_1688": {
            "keyword_search": f"https://s.1688.com/selloffer/offer_search.htm?keywords={quote(title[:40])}",
            "image_search_home": "https://www.1688.com/",
        },
    }
    _FINGERPRINT_CACHE[fp] = result
    return result


async def search_1688_via_dataxapi(
    *,
    api_key: str,
    image_url: str = "",
    keyword: str = "",
    offer_id: str = "",
    limit: int = 10,
    timeout: float = 15.0,
) -> tuple[list[Supplier1688Candidate], dict[str, Any]]:
    """Pay-per-call DataXAPI клиент для 1688 (image search $0.015 / keyword $0.002 / get $0.005)."""
    key = str(api_key or "").strip()
    if not key:
        return [], {"status": "no_key", "provider": "dataxapi", "cost_usd": 0.0}

    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    candidates: list[Supplier1688Candidate] = []
    total_cost_usd = 0.0
    mode_used = ""

    try:
        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            if image_url.strip():
                mode_used = "image_search"
                resp = await client.post(
                    f"{DATAXAPI_BASE}/products/image/search",
                    json={"image_url": image_url.strip(), "view": "full", "limit": min(limit, 10)},
                )
            elif keyword.strip():
                mode_used = "keyword_search"
                resp = await client.get(
                    f"{DATAXAPI_BASE}/products/search",
                    params={"query": keyword.strip(), "view": "full", "limit": min(limit, 20)},
                )
            elif offer_id.strip():
                mode_used = "detail"
                resp = await client.get(
                    f"{DATAXAPI_BASE}/products/get",
                    params={"id": offer_id.strip(), "view": "full"},
                )
            else:
                return [], {"status": "skipped", "provider": "dataxapi", "cost_usd": 0.0}

            if resp.status_code != 200:
                return [], {
                    "status": "error",
                    "provider": "dataxapi",
                    "mode": mode_used,
                    "http_status": resp.status_code,
                    "message": resp.text[:220],
                }

            payload = resp.json()
            billing = ((payload.get("meta") or {}).get("billing") or {}) if isinstance(payload, dict) else {}
            total_cost_usd = float(billing.get("amount") or 0.0)
            data = payload.get("data") or {}
            items = data.get("items") if isinstance(data, dict) else None
            if items is None and isinstance(data, dict) and data.get("item"):
                items = [data["item"]]

            for item in (items or [])[:limit]:
                if not isinstance(item, dict):
                    continue
                oid = str(item.get("id") or item.get("offer_id") or "").strip()
                price = float(item.get("price") or item.get("price_cny") or 0.0)
                if not oid:
                    continue
                candidates.append(
                    Supplier1688Candidate(
                        offer_id=oid,
                        title=str(item.get("title") or "1688 Offer")[:180],
                        supplier_name=str(item.get("shop_name") or item.get("seller") or "Фабрика 1688"),
                        url=str(item.get("url") or f"https://detail.1688.com/offer/{oid}.html"),
                        image_url=str(item.get("image") or item.get("image_url") or ""),
                        list_price_cny=price,
                        moq=int(item.get("moq") or item.get("min_order_quantity") or 10),
                        location=str(item.get("location") or "КНР"),
                        repurchase_rate_pct=(
                            float(item["repurchase_rate"]) if item.get("repurchase_rate") is not None else None
                        ),
                        match_tier="exact" if mode_used == "image_search" else "equivalent",
                        match_reason=f"Найдено через DataXAPI ({mode_used})",
                        source=f"dataxapi:{mode_used}",
                    )
                )
        return candidates, {
            "status": "live",
            "provider": "dataxapi",
            "mode": mode_used,
            "count": len(candidates),
            "cost_usd": round(total_cost_usd, 4),
        }
    except Exception as exc:
        return [], {"status": "error", "provider": "dataxapi", "mode": mode_used, "message": str(exc)}


async def compare_1688_sourcing(
    *,
    source_url: str = "",
    image_url: str = "",
    keyword: str = "",
    base_qty: int = 500,
    cny_rate: float = 12.24,
    usd_rate: float = 81.90,
    dataxapi_key: str = "",
    extra_candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Единый оркестратор поиска фабрики дешевле на 1688 (URL / фото / текст + DataXAPI + ручные КП)."""
    candidates: list[Supplier1688Candidate] = []
    diagnostics: dict[str, Any] = {}

    offer_id = extract_1688_offer_id(source_url)
    title = keyword.strip() or (f"Товар 1688 #{offer_id}" if offer_id else "Товар из КНР (1688)")
    ref_price_cny = 0.0
    eff_image = image_url.strip()

    # 1. Если передана ссылка 1688 — пробуем распарсить карточку нашим парсером
    if source_url.strip():
        try:
            from core.product_parser import parse_product_url

            parsed = await parse_product_url(source_url.strip())
            if parsed and parsed.title:
                title = parsed.title
            if parsed and parsed.unit_price:
                if parsed.currency == "USD":
                    ref_price_cny = round(parsed.unit_price * usd_rate / max(1.0, cny_rate), 4)
                else:
                    ref_price_cny = round(parsed.unit_price, 4)
            if parsed and getattr(parsed, "image_url", "") and not eff_image:
                eff_image = str(parsed.image_url)
            if offer_id or ref_price_cny > 0:
                candidates.append(
                    Supplier1688Candidate(
                        offer_id=offer_id or "source-offer",
                        title=title,
                        supplier_name=getattr(parsed, "supplier_name", "") or "Текущая ссылка 1688",
                        url=source_url.strip(),
                        image_url=eff_image,
                        list_price_cny=ref_price_cny,
                        moq=int(getattr(parsed, "moq", 10) or 10),
                        match_tier="exact",
                        match_reason="Исходная карточка пользователя",
                        source="source_url",
                        is_reference_offer=True,
                    )
                )
            diagnostics["source_parser"] = {"status": "ok", "offer_id": offer_id, "ref_price_cny": ref_price_cny}
        except Exception as exc:
            diagnostics["source_parser"] = {"status": "partial", "message": str(exc)}

    # 2. Pay-per-call DataXAPI fallback (image search $0.015 / keyword search $0.002)
    eff_key = (dataxapi_key or os.getenv("DATAXAPI_API_KEY", "")).strip()
    if eff_key:
        dx_cands, dx_diag = await search_1688_via_dataxapi(
            api_key=eff_key,
            image_url=eff_image,
            keyword="" if eff_image else (keyword.strip() or title),
            offer_id=offer_id if not eff_image and not keyword.strip() else "",
        )
        candidates.extend(dx_cands)
        diagnostics["dataxapi"] = dx_diag
    else:
        diagnostics["dataxapi"] = {
            "status": "no_key",
            "message": "Укажите временный DataXAPI ключ (от $0.002/запрос) для авто-поиска фабрик по фото/ссылке, либо добавьте КП поставщиков вручную ниже.",
        }

    # 3. Пользовательские / вставленные КП фабрик (Inquiry Workbench из shiyalun1126)
    for idx, raw in enumerate(extra_candidates or []):
        if not isinstance(raw, dict):
            continue
        raw_url = str(raw.get("url") or "").strip()
        oid = extract_1688_offer_id(raw_url) or str(raw.get("offer_id") or f"quote-{idx + 1}")
        lp = float(raw.get("list_price_cny") or 0.0)
        vq = raw.get("verified_quote_cny")
        vq_val = float(vq) if vq not in (None, "") else None
        if lp <= 0 and (vq_val is None or vq_val <= 0):
            continue
        tier = str(raw.get("match_tier") or "exact").lower()
        if tier not in ("exact", "equivalent", "excluded", "unverified"):
            tier = "exact"
        candidates.append(
            Supplier1688Candidate(
                offer_id=oid,
                title=str(raw.get("title") or title)[:180],
                supplier_name=str(raw.get("supplier_name") or f"Фабрика #{idx + 1}"),
                url=raw_url or (f"https://detail.1688.com/offer/{oid}.html" if oid.isdigit() else ""),
                list_price_cny=lp,
                verified_quote_cny=vq_val,
                moq=int(raw.get("moq") or 10),
                tier_prices=list(raw.get("tier_prices") or []),
                location=str(raw.get("location") or "КНР"),
                repurchase_rate_pct=(
                    float(raw["repurchase_rate_pct"]) if raw.get("repurchase_rate_pct") not in (None, "") else None
                ),
                has_fapiao_invoice=raw.get("has_fapiao_invoice"),
                match_tier=tier,
                match_reason=str(raw.get("match_reason") or "Добавлено в рабочую таблицу сравнения"),
                source="manual_workbench",
                is_reference_offer=bool(raw.get("is_reference_offer", False)),
            )
        )

    report = normalize_and_rank_1688_candidates(
        candidates,
        title=title,
        base_qty=base_qty,
        cny_rate=cny_rate,
        reference_price_cny=ref_price_cny,
    )
    report["diagnostics"] = diagnostics
    return report
