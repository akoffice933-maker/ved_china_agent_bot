"""Сравнение цен на маркетплейсах РФ (Wildberries + Ozon + Яндекс Маркет).

Архитектура вдохновлена MIT-проектами:
  - `d3c0r1x/marketplace-price-compare`: параллельный поиск (`asyncio.gather`), единая модель `RfOffer`,
    дедупликация, пересчёт цен WB из копеек, рекурсивный разбор `widgetStates` Ozon, TTL-кэш.
  - `alex-pro27/skill-marketplace-prices`: статистическая очистка выбросов (`min / p25 / median / p75 / max`
    и усечённая медиана) + опциональный вызов Patchright-воркера (`SCRAPER_API_URL`) для обхода WAF.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import statistics
import time
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import quote_plus

import httpx

_CACHE_TTL_SEC = 600.0
_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
}


@dataclass
class RfOffer:
    marketplace: str  # "wb" | "ozon" | "ym"
    sku_id: str
    title: str
    price_rub: float
    old_price_rub: float = 0.0
    rating: float = 0.0
    reviews: int = 0
    seller: str = ""
    url: str = ""
    is_outlier: bool = False
    outlier_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_rf_search_links(query: str) -> dict[str, str]:
    q = quote_plus(query.strip())
    return {
        "wb": f"https://www.wildberries.ru/catalog/0/search.aspx?search={q}",
        "ozon": f"https://www.ozon.ru/search/?text={q}&from_global=true",
        "ym": f"https://market.yandex.ru/search?text={q}",
    }


def _parse_rub_value(val: Any) -> float:
    """Нормализует цену из строки ('1 490 ₽'), числа или вложенного dict."""
    if val is None or isinstance(val, bool):
        return 0.0
    if isinstance(val, (int, float)):
        return float(val) if val > 0 else 0.0
    if isinstance(val, dict):
        for k in ("price", "finalPrice", "cardPrice", "value", "amount"):
            if k in val:
                parsed = _parse_rub_value(val[k])
                if parsed > 0:
                    return parsed
        return 0.0
    s = str(val).replace("\xa0", "").replace("\u2009", "").replace(" ", "")
    m = re.search(r"(\d+(?:[.,]\d{1,2})?)", s)
    if not m:
        return 0.0
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return 0.0


def _find_ozon_products(node: Any, out: list[RfOffer], limit: int) -> None:
    """Рекурсивный поиск карточек в `widgetStates` Ozon composer-api (схема d3c0r1x)."""
    if len(out) >= limit:
        return
    if isinstance(node, list):
        for el in node:
            _find_ozon_products(el, out, limit)
            if len(out) >= limit:
                return
        return
    if not isinstance(node, dict):
        return

    # Карточка товара Ozon обычно содержит skuId/id + title/name + price/finalPrice
    sku = node.get("skuId") or node.get("sku") or node.get("id")
    title = ""
    price = 0.0
    old_price = 0.0
    url = ""

    if isinstance(node.get("mainState"), list):
        for st in node["mainState"]:
            if not isinstance(st, dict):
                continue
            atom_box = st.get("atom") if isinstance(st.get("atom"), dict) else st
            atom_type = st.get("type") or atom_box.get("type") or st.get("id") or ""
            if (atom_type in ("textAtom", "name") or "textAtom" in atom_box) and not title:
                t = (atom_box.get("textAtom") or {}).get("text") or ""
                if len(t) > 6:
                    title = t
            elif atom_type in ("priceV2", "price") or "priceV2" in atom_box:
                pv = atom_box.get("priceV2") or {}
                prices = pv.get("price") or []
                if isinstance(prices, list) and prices:
                    price = _parse_rub_value(prices[0].get("text"))
                    if len(prices) > 1:
                        old_price = _parse_rub_value(prices[1].get("text"))

    if not title:
        for tk in ("title", "name", "productName"):
            if isinstance(node.get(tk), str) and len(node[tk].strip()) > 5:
                title = node[tk].strip()
                break
    if price <= 0:
        for pk in ("finalPrice", "cardPrice", "price", "salePrice"):
            if pk in node:
                price = _parse_rub_value(node[pk])
                if price > 0:
                    break
    if isinstance(node.get("action"), dict) and isinstance(node["action"].get("link"), str):
        link = node["action"]["link"]
        url = link if link.startswith("http") else f"https://www.ozon.ru{link}"
        if not sku:
            m_sku = re.search(r"-(\d{5,})/?", link)
            if m_sku:
                sku = m_sku.group(1)

    if sku and title and price > 0:
        sku_str = str(sku).strip()
        if not url and sku_str.isdigit():
            url = f"https://www.ozon.ru/product/{sku_str}/"
        out.append(
            RfOffer(
                marketplace="ozon",
                sku_id=sku_str,
                title=title[:180],
                price_rub=round(price, 2),
                old_price_rub=round(old_price, 2),
                rating=float(node.get("rating") or 0.0),
                reviews=int(node.get("reviewsCount") or node.get("feedbacks") or 0),
                seller=str(node.get("sellerName") or ""),
                url=url,
            )
        )
        return

    for v in node.values():
        if isinstance(v, (dict, list)):
            _find_ozon_products(v, out, limit)
            if len(out) >= limit:
                return
        elif isinstance(v, str) and len(v) > 20 and v.lstrip().startswith(("{", "[")):
            try:
                parsed_v = json.loads(v)
            except Exception:
                continue
            _find_ozon_products(parsed_v, out, limit)
            if len(out) >= limit:
                return


async def search_wb_public(
    query: str,
    *,
    proxy: str | None = None,
    limit: int = 15,
    timeout: float = 8.0,
) -> tuple[list[RfOffer], dict[str, Any]]:
    """Поиск на Wildberries (search.wb.ru, пересчёт копеек в рубли)."""
    endpoints = [
        "https://search.wb.ru/exactmatch/ru/common/v9/search",
        "https://search.wb.ru/exactmatch/ru/common/v7/search",
    ]
    params = {
        "ab_testing": "false",
        "appType": "1",
        "curr": "rub",
        "dest": "-1257786",
        "query": query,
        "resultset": "catalog",
        "sort": "popular",
        "spp": "30",
    }
    client_kwargs: dict[str, Any] = {"timeout": timeout, "headers": _HEADERS, "follow_redirects": True}
    if proxy:
        client_kwargs["proxy"] = proxy

    last_status = 0
    last_err = ""
    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            for url in endpoints:
                resp = await client.get(url, params=params)
                last_status = resp.status_code
                if resp.status_code in (403, 429, 498):
                    last_err = f"WB антибот (HTTP {resp.status_code}) — нужен RU-прокси (MARKET_PROXY) или Patchright VPS"
                    continue
                if resp.status_code != 200:
                    last_err = f"HTTP {resp.status_code}"
                    continue
                data = resp.json()
                raw_products = (
                    (data.get("data") or {}).get("products")
                    if isinstance(data, dict)
                    else []
                ) or []
                if not raw_products:
                    last_err = "WB вернул пустую выдачу (часто с зарубежного IP — укажите MARKET_PROXY)"
                    continue

                offers: list[RfOffer] = []
                for p in raw_products[:limit]:
                    if not isinstance(p, dict):
                        continue
                    sku = str(p.get("id") or "").strip()
                    title = str(p.get("name") or "").strip()
                    brand = str(p.get("brand") or "").strip()
                    if brand and brand.lower() not in title.lower():
                        title = f"{brand} {title}".strip()

                    # WB хранит цены в копейках (salePriceU или sizes[0].price.product)
                    price_u = p.get("salePriceU") or p.get("priceU") or 0
                    old_u = p.get("priceU") or 0
                    if not price_u and isinstance(p.get("sizes"), list) and p["sizes"]:
                        sp = (p["sizes"][0] or {}).get("price") or {}
                        price_u = sp.get("product") or sp.get("total") or 0
                        old_u = sp.get("basic") or 0

                    price_rub = round(float(price_u) / 100.0, 2) if price_u else 0.0
                    old_rub = round(float(old_u) / 100.0, 2) if old_u else 0.0
                    if sku and title:
                        offers.append(
                            RfOffer(
                                marketplace="wb",
                                sku_id=sku,
                                title=title[:180],
                                price_rub=price_rub,
                                old_price_rub=old_rub,
                                rating=float(p.get("reviewRating") or p.get("rating") or 0.0),
                                reviews=int(p.get("feedbacks") or 0),
                                seller=str(p.get("supplier") or brand),
                                url=f"https://www.wildberries.ru/catalog/{sku}/detail.aspx",
                            )
                        )
                return offers, {"status": "live", "count": len(offers), "http_status": 200}
    except Exception as exc:
        last_err = f"{type(exc).__name__}: {exc}"

    return [], {
        "status": "blocked_needs_proxy" if last_status in (403, 429, 498, 200) else "error",
        "http_status": last_status,
        "message": last_err or "Не удалось получить выдачу WB",
    }


async def search_ozon_public(
    query: str,
    *,
    proxy: str | None = None,
    limit: int = 15,
    timeout: float = 8.0,
) -> tuple[list[RfOffer], dict[str, Any]]:
    """Поиск на Ozon через composer-api с рекурсивным разбором `widgetStates`."""
    url = "https://www.ozon.ru/api/entrypoint-api.bx/page/json/v2"
    params = {"url": f"/search/?text={quote_plus(query)}&from_global=true"}
    client_kwargs: dict[str, Any] = {"timeout": timeout, "headers": _HEADERS, "follow_redirects": False}
    if proxy:
        client_kwargs["proxy"] = proxy

    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            resp = await client.get(url, params=params)
            if resp.status_code in (307, 403, 429):
                return [], {
                    "status": "blocked_needs_proxy",
                    "http_status": resp.status_code,
                    "message": f"Ozon Kasada WAF (HTTP {resp.status_code}) — нужен RU-прокси или Patchright VPS",
                }
            if resp.status_code != 200:
                return [], {"status": "error", "http_status": resp.status_code, "message": f"HTTP {resp.status_code}"}

            data = resp.json()
            widget_states = data.get("widgetStates") if isinstance(data, dict) else {}
            offers: list[RfOffer] = []
            if isinstance(widget_states, dict):
                for wk, wv in widget_states.items():
                    if "search" not in wk.lower() and "tile" not in wk.lower() and "catalog" not in wk.lower():
                        continue
                    try:
                        parsed = json.loads(wv) if isinstance(wv, str) else wv
                    except Exception:
                        continue
                    _find_ozon_products(parsed, offers, limit)
                    if len(offers) >= limit:
                        break
            return offers, {
                "status": "live" if offers else "blocked_needs_proxy",
                "count": len(offers),
                "http_status": 200,
                "message": "" if offers else "Ozon вернул пустой widgetStates (нужен RU-прокси / Patchright)",
            }
    except Exception as exc:
        return [], {"status": "error", "http_status": 0, "message": f"{type(exc).__name__}: {exc}"}


async def search_ym_api(
    query: str,
    *,
    api_key: str | None = None,
    limit: int = 10,
    timeout: float = 8.0,
) -> tuple[list[RfOffer], dict[str, Any]]:
    """Поиск на Яндекс Маркете (требует YM_API_KEY)."""
    key = (api_key or os.getenv("YM_API_KEY", "")).strip()
    if not key:
        return [], {
            "status": "no_key",
            "http_status": 0,
            "message": "YM_API_KEY не задан — доступна прямая ссылка поиска на Яндекс Маркете",
        }
    url = "https://api.content.market.yandex.ru/v2/models"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(
                url,
                params={"query": query, "count": limit, "geo_id": 213},
                headers={"Authorization": key, "Accept": "application/json"},
            )
            if resp.status_code != 200:
                return [], {"status": "error", "http_status": resp.status_code, "message": f"HTTP {resp.status_code}"}
            models = (resp.json().get("models") or []) if isinstance(resp.json(), dict) else []
            offers: list[RfOffer] = []
            for m in models[:limit]:
                if not isinstance(m, dict):
                    continue
                mid = str(m.get("id") or "")
                name = str(m.get("name") or "")
                p_obj = m.get("prices") or {}
                price = _parse_rub_value(p_obj.get("min") or p_obj.get("avg"))
                if mid and name:
                    offers.append(
                        RfOffer(
                            marketplace="ym",
                            sku_id=mid,
                            title=name[:180],
                            price_rub=round(price, 2),
                            rating=float(m.get("rating") or 0.0),
                            reviews=int(m.get("reviewsCount") or 0),
                            url=str(m.get("link") or f"https://market.yandex.ru/product/{mid}"),
                        )
                    )
            return offers, {"status": "live", "count": len(offers), "http_status": 200}
    except Exception as exc:
        return [], {"status": "error", "http_status": 0, "message": f"{type(exc).__name__}: {exc}"}


def _shorten_ru_query(query: str) -> list[str]:
    """Строит резервные укороченные запросы (без '10 шт', цифр, предлогов) для агрегаторов со строгим AND-поиском."""
    words = [w for w in re.split(r"[\s,/+-]+", query.strip()) if w]
    stop = {"шт", "штук", "уп", "упаковка", "набор", "комплект", "для", "на", "из", "в", "с", "по", "и"}
    clean = [w for w in words if not w.isdigit() and w.lower() not in stop and len(w) > 1]
    out: list[str] = []
    if len(clean) >= 2:
        cand2 = " ".join(clean[:2])
        if cand2.lower() != query.strip().lower():
            out.append(cand2)
    if clean:
        cand1 = clean[0]
        if cand1.lower() != query.strip().lower() and cand1 not in out:
            out.append(cand1)
    return out


async def search_price_ru(
    query: str,
    *,
    limit: int = 12,
    timeout: float = 7.0,
) -> tuple[list[RfOffer], dict[str, Any]]:
    """Агрегатор цен РФ Price.ru (POST /v4/search, Москва region_id=1) — работает напрямую без прокси."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Referer": "https://price.ru/search/",
    }
    queries_to_try = [query.strip()] + _shorten_ru_query(query)
    offers: list[RfOffer] = []
    seen_ids: set[str] = set()
    used_query = query.strip()

    try:
        async with httpx.AsyncClient(headers=headers, timeout=timeout, follow_redirects=True) as client:
            for q_try in queries_to_try:
                r = await client.post(
                    "https://price.ru/v4/search",
                    params={"region_id": 1, "page": 1, "per_page": min(24, max(8, limit))},
                    json={"query": q_try},
                )
                if r.status_code != 200:
                    continue
                payload = r.json()
                items = payload.get("items") or []
                if not items:
                    continue
                used_query = q_try
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    oid = str(it.get("id") or "")
                    if not oid or oid in seen_ids:
                        continue
                    title = str(it.get("title") or it.get("name") or "").strip()
                    price_val = 0.0
                    p_info = it.get("price_info")
                    if isinstance(p_info, dict):
                        price_val = _parse_rub_value(p_info.get("min") or p_info.get("avg"))
                    if price_val <= 0:
                        price_val = _parse_rub_value(it.get("price"))
                    if not title or price_val <= 0:
                        continue
                    seen_ids.add(oid)
                    slug = str(it.get("slug") or "").strip("/")
                    click_url = str(it.get("click_url") or "").strip()
                    if slug:
                        item_url = f"https://price.ru/{slug}/"
                    elif click_url.startswith("/"):
                        item_url = f"https://price.ru{click_url}"
                    else:
                        item_url = f"https://price.ru/search/?query={quote(q_try)}"
                    brand_name = ""
                    if isinstance(it.get("brand"), dict):
                        brand_name = str(it["brand"].get("name") or "")
                    offers.append(
                        RfOffer(
                            marketplace="price_ru",
                            sku_id=oid,
                            title=title[:180],
                            price_rub=round(price_val, 2),
                            rating=round(float(it.get("rating") or 0) / 20.0, 1) if float(it.get("rating") or 0) > 5 else float(it.get("rating") or 0),
                            reviews=int(it.get("offer_count") or 0),
                            seller=brand_name or "Price.ru (магазины РФ)",
                            url=item_url,
                        )
                    )
                    if len(offers) >= limit:
                        break
                if len(offers) >= 3:
                    break
        if offers:
            return offers, {
                "status": "live",
                "count": len(offers),
                "http_status": 200,
                "message": f"Price.ru (Москва, запрос «{used_query}»)",
            }
        return [], {"status": "empty", "count": 0, "http_status": 200, "message": "Price.ru: совпадений не найдено"}
    except Exception as exc:
        return [], {"status": "error", "http_status": 0, "message": f"Price.ru error: {exc}"}


def _percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    idx = (len(sorted_vals) - 1) * p
    lo = int(idx)
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = idx - lo
    return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac, 2)


def merge_and_analyze_rf_offers(offers: list[RfOffer], query: str) -> dict[str, Any]:
    """Чистая функция компаратора (d3c0r1x merge_results + статистика выбросов alex-pro27)."""
    # 1. Дедупликация по (marketplace, sku_id)
    seen: set[tuple[str, str]] = set()
    unique: list[RfOffer] = []
    for o in offers:
        key = (o.marketplace, str(o.sku_id))
        if key in seen:
            continue
        seen.add(key)
        unique.append(o)

    # 2. Первичная медиана для детектора выбросов (< 35% или > 250% от медианы)
    priced = [o.price_rub for o in unique if o.price_rub > 0]
    raw_median = statistics.median(priced) if priced else 0.0
    if len(priced) >= 4 and raw_median > 0:
        for o in unique:
            if o.price_rub <= 0:
                continue
            if o.price_rub < raw_median * 0.35:
                o.is_outlier = True
                o.outlier_reason = "Подозрительно низкая цена (возможен аксессуар/запчасть)"
            elif o.price_rub > raw_median * 2.5:
                o.is_outlier = True
                o.outlier_reason = "Сильно выше рынка (выброс)"

    # 3. Сортировка: валидные цены по возрастанию, затем выбросы, затем 0 ₽ в конце
    unique.sort(key=lambda o: (o.price_rub <= 0, o.is_outlier, o.price_rub if o.price_rub > 0 else 1e12))

    clean_prices = sorted(o.price_rub for o in unique if o.price_rub > 0 and not o.is_outlier)
    if not clean_prices:
        clean_prices = sorted(priced)

    def _stats(vals: list[float]) -> dict[str, Any]:
        if not vals:
            return {"count": 0, "min": 0.0, "p25": 0.0, "median": 0.0, "p75": 0.0, "max": 0.0, "trimmed_median": 0.0}
        s = sorted(vals)
        trim = s[1:-1] if len(s) >= 5 else s
        return {
            "count": len(s),
            "min": round(s[0], 2),
            "p25": _percentile(s, 0.25),
            "median": round(statistics.median(s), 2),
            "p75": _percentile(s, 0.75),
            "max": round(s[-1], 2),
            "trimmed_median": round(statistics.median(trim), 2),
        }

    by_mp: dict[str, dict[str, Any]] = {}
    for mp in ("wb", "ozon", "ym"):
        mp_vals = [o.price_rub for o in unique if o.marketplace == mp and o.price_rub > 0 and not o.is_outlier]
        if not mp_vals:
            mp_vals = [o.price_rub for o in unique if o.marketplace == mp and o.price_rub > 0]
        by_mp[mp] = _stats(mp_vals)

    best_deal = next((o.to_dict() for o in unique if o.price_rub > 0 and not o.is_outlier), None)
    if best_deal is None:
        best_deal = next((o.to_dict() for o in unique if o.price_rub > 0), None)

    overall = _stats(clean_prices)
    return {
        "query": query,
        "total_offers": len(unique),
        "clean_offers": len(clean_prices),
        "best_deal": best_deal,
        "stats": overall,
        "by_marketplace": by_mp,
        "recommended_retail_price_rub": overall["trimmed_median"] or overall["median"],
        "search_links": build_rf_search_links(query),
        "offers": [o.to_dict() for o in unique],
    }


async def compare_rf_marketplaces(
    query: str,
    *,
    limit_per_mp: int = 12,
    proxy: str | None = None,
    ym_api_key: str | None = None,
    client_offers: list[dict[str, Any]] | None = None,
    manual_offers: list[dict[str, Any]] | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Параллельно опрашивает WB (включая прямой клиентский CORS с устройства РФ) + Price.ru + Ozon + ЯМ."""
    clean_query = " ".join(str(query or "").split()).strip()
    if not clean_query:
        raise ValueError("Укажите название товара или артикул для сравнения цен в РФ.")

    eff_proxy = (proxy or os.getenv("MARKET_PROXY", "")).strip() or None
    cache_key = hashlib.sha256(f"{clean_query.lower()}|{limit_per_mp}|{bool(eff_proxy)}".encode()).hexdigest()[:16]
    if use_cache and not manual_offers and not client_offers and cache_key in _CACHE:
        ts, cached = _CACHE[cache_key]
        if time.time() - ts < _CACHE_TTL_SEC:
            return {**cached, "cached": True}

    all_offers: list[RfOffer] = []
    diagnostics: dict[str, Any] = {}

    # 0. Живые офферы, собранные напрямую с IP устройства пользователя в Mini App (WB CORS)
    has_client_wb = False
    for idx, c in enumerate(client_offers or []):
        if not isinstance(c, dict):
            continue
        p = _parse_rub_value(c.get("price_rub"))
        if p <= 0:
            continue
        mp_name = str(c.get("marketplace") or "wb").lower()
        if mp_name == "wb":
            has_client_wb = True
        all_offers.append(
            RfOffer(
                marketplace=mp_name,
                sku_id=str(c.get("sku_id") or f"client-{idx + 1}"),
                title=str(c.get("title") or clean_query)[:180],
                price_rub=round(p, 2),
                old_price_rub=round(_parse_rub_value(c.get("old_price_rub")), 2),
                rating=float(c.get("rating") or 0.0),
                reviews=int(c.get("reviews") or 0),
                seller=str(c.get("seller") or ""),
                url=str(c.get("url") or ""),
            )
        )
    if has_client_wb:
        diagnostics["wb"] = {
            "status": "live_client_browser",
            "count": sum(1 for o in all_offers if o.marketplace == "wb"),
            "http_status": 200,
            "message": "Wildberries (прямой запрос с устройства пользователя)",
        }

    # 1. Опциональный удалённый Patchright-воркер (если развёрнут scraper_service на RU VPS)
    scraper_url = os.getenv("SCRAPER_API_URL", "").strip().rstrip("/")
    if scraper_url and "/scrape" in scraper_url:
        worker_base = scraper_url.rsplit("/scrape", 1)[0]
    else:
        worker_base = scraper_url

    worker_used = False
    if worker_base:
        try:
            async with httpx.AsyncClient(timeout=18.0) as client:
                w_headers = {}
                token = os.getenv("SCRAPER_API_KEY", "").strip()
                if token:
                    w_headers["Authorization"] = f"Bearer {token}"
                r = await client.post(
                    f"{worker_base}/rf-compare",
                    json={"query": clean_query, "limit": limit_per_mp},
                    headers=w_headers,
                )
                if r.status_code == 200:
                    wdata = r.json()
                    for item in wdata.get("offers") or []:
                        all_offers.append(
                            RfOffer(
                                marketplace=str(item.get("marketplace") or "wb"),
                                sku_id=str(item.get("sku_id") or ""),
                                title=str(item.get("title") or ""),
                                price_rub=float(item.get("price_rub") or 0.0),
                                old_price_rub=float(item.get("old_price_rub") or 0.0),
                                rating=float(item.get("rating") or 0.0),
                                reviews=int(item.get("reviews") or 0),
                                seller=str(item.get("seller") or ""),
                                url=str(item.get("url") or ""),
                            )
                        )
                    diagnostics["patchright_worker"] = {"status": "live", "count": len(all_offers)}
                    worker_used = bool(all_offers)
        except Exception as exc:
            diagnostics["patchright_worker"] = {"status": "error", "message": str(exc)}

    # 2. Прямые параллельные адаптеры (asyncio.gather — сбой одной площадки не ломает остальные)
    if not worker_used:
        tasks: list[tuple[str, Any]] = [
            ("price_ru", search_price_ru(clean_query, limit=limit_per_mp)),
        ]
        if not has_client_wb:
            tasks.append(("wb", search_wb_public(clean_query, proxy=eff_proxy, limit=limit_per_mp)))
        tasks.append(("ozon", search_ozon_public(clean_query, proxy=eff_proxy, limit=limit_per_mp)))
        tasks.append(("ym", search_ym_api(clean_query, api_key=ym_api_key, limit=limit_per_mp)))

        results = await asyncio.gather(*(t for _, t in tasks), return_exceptions=True)

        for (mp_key, _), res in zip(tasks, results):
            if isinstance(res, Exception):
                diagnostics[mp_key] = {"status": "error", "message": str(res)}
            else:
                mp_offers, mp_diag = res
                all_offers.extend(mp_offers)
                diagnostics[mp_key] = mp_diag

    # 3. Пользовательские / вручную добавленные цены конкурентов (если переданы)
    for idx, m in enumerate(manual_offers or []):
        if not isinstance(m, dict):
            continue
        p = _parse_rub_value(m.get("price_rub"))
        if p <= 0:
            continue
        all_offers.append(
            RfOffer(
                marketplace=str(m.get("marketplace") or "wb").lower(),
                sku_id=str(m.get("sku_id") or f"manual-{idx + 1}"),
                title=str(m.get("title") or clean_query)[:180],
                price_rub=round(p, 2),
                url=str(m.get("url") or ""),
                seller=str(m.get("seller") or "Ручной ввод"),
            )
        )

    report = merge_and_analyze_rf_offers(all_offers, clean_query)
    report["diagnostics"] = diagnostics
    report["cached"] = False

    if use_cache and not manual_offers and all_offers:
        _CACHE[cache_key] = (time.time(), report)
    return report
