"""Унифицированный Read-Only адаптер API маркетплейсов (Ozon Seller + Wildberries, 2026).

Принципы безопасности:
1. Строго Read-Only (ни одного write-метода — нельзя изменить цены, остатки или сломать витрину).
2. API-ключи клиентов используются только в оперативной памяти текущего запроса и НИКОГДА не пишутся
   в базу данных, файлы или логи.
3. Встроен справочник 12 популярных категорий WB/Ozon 2026 на случай работы без API-ключа.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

import httpx

OZON_API_BASE = "https://api-seller.ozon.ru"
WB_COMMON_BASE = "https://common-api.wildberries.ru"
WB_CONTENT_BASE = "https://content-api.wildberries.ru"

# Справочник типовых комиссий и % выкупа WB / Ozon 2026 (используется без API-ключа или как ориентир)
MP_CATEGORY_TARIFFS_2026: list[dict[str, Any]] = [
    {"id": "home_goods", "name": "Хозтовары / Товары для дома", "wb_comm": 19.5, "ozon_comm": 18.0, "buyout_pct": 88.0, "drr_pct": 8.0, "cz_required": False},
    {"id": "apparel", "name": "Одежда (лёгкая промышленность)", "wb_comm": 24.5, "ozon_comm": 20.5, "buyout_pct": 42.0, "drr_pct": 12.0, "cz_required": True},
    {"id": "shoes", "name": "Обувь", "wb_comm": 24.5, "ozon_comm": 20.0, "buyout_pct": 38.0, "drr_pct": 12.0, "cz_required": True},
    {"id": "electronics", "name": "Электроника и гаджеты (РЭА)", "wb_comm": 15.0, "ozon_comm": 14.0, "buyout_pct": 86.0, "drr_pct": 9.0, "cz_required": True},
    {"id": "phone_acc", "name": "Аксессуары для смартфонов", "wb_comm": 21.5, "ozon_comm": 19.5, "buyout_pct": 90.0, "drr_pct": 10.0, "cz_required": False},
    {"id": "beauty", "name": "Косметика и уход", "wb_comm": 22.5, "ozon_comm": 19.0, "buyout_pct": 91.0, "drr_pct": 11.0, "cz_required": True},
    {"id": "kids_toys", "name": "Детские товары и игрушки", "wb_comm": 20.5, "ozon_comm": 18.5, "buyout_pct": 85.0, "drr_pct": 9.0, "cz_required": True},
    {"id": "sport", "name": "Спорт и туризм", "wb_comm": 19.5, "ozon_comm": 17.5, "buyout_pct": 78.0, "drr_pct": 9.0, "cz_required": False},
    {"id": "auto", "name": "Автотовары и запчасти", "wb_comm": 18.0, "ozon_comm": 16.5, "buyout_pct": 89.0, "drr_pct": 7.0, "cz_required": False},
    {"id": "decor_furniture", "name": "Декор и компактная мебель", "wb_comm": 19.0, "ozon_comm": 17.0, "buyout_pct": 84.0, "drr_pct": 8.0, "cz_required": False},
    {"id": "pets", "name": "Зоотовары", "wb_comm": 19.5, "ozon_comm": 18.0, "buyout_pct": 92.0, "drr_pct": 8.0, "cz_required": False},
    {"id": "stationery", "name": "Канцелярия и хобби", "wb_comm": 21.0, "ozon_comm": 19.0, "buyout_pct": 90.0, "drr_pct": 8.0, "cz_required": False},
]


@dataclass
class MarketplaceSkuInfo:
    marketplace: str               # "ozon" | "wb"
    sku_id: str
    vendor_code: str
    title: str
    barcode: str
    category_name: str
    retail_price_rub: float
    commission_fbo_pct: float | None
    commission_fbs_pct: float | None
    logistics_fbo_rub: float | None
    logistics_fbs_rub: float | None
    length_cm: float | None = None
    width_cm: float | None = None
    height_cm: float | None = None
    weight_kg: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class MarketplaceAdapterError(RuntimeError):
    """Понятная пользователю ошибка при обращении к API Ozon / Wildberries."""


class OzonReadOnlyAdapter:
    """Тонкий Read-Only клиент Ozon Seller API (v3/v4, без сторонних нестабильных SDK)."""

    read_only = True

    def __init__(self, client_id: str, api_key: str, *, timeout: float = 12.0) -> None:
        cid = str(client_id or "").strip()
        key = str(api_key or "").strip()
        if not cid or not key:
            raise MarketplaceAdapterError("Для Ozon укажите и Client-Id, и Read-Only Api-Key.")
        self._headers = {
            "Client-Id": cid,
            "Api-Key": key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        self._timeout = timeout

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{OZON_API_BASE}{path}"
        try:
            with httpx.Client(timeout=self._timeout) as cli:
                resp = cli.post(url, headers=self._headers, json=payload)
        except httpx.HTTPError as exc:
            raise MarketplaceAdapterError(f"Сетевая ошибка при обращении к Ozon API: {exc}") from exc

        if resp.status_code in (401, 403):
            raise MarketplaceAdapterError("Ozon API отклонил ключ (401/403). Проверьте Client-Id и права Read-Only Api-Key.")
        if resp.status_code == 404:
            raise MarketplaceAdapterError(f"Ozon API вернул 404 для {path} (возможна смена версии эндпоинта).")
        if resp.status_code >= 400:
            raise MarketplaceAdapterError(f"Ozon API вернул HTTP {resp.status_code}: {resp.text[:180]}")
        data = resp.json()
        return data if isinstance(data, dict) else {}

    def fetch_skus_with_tariffs(self, *, limit: int = 15) -> list[MarketplaceSkuInfo]:
        lim = max(1, min(50, int(limit)))
        # 1. Получаем актуальные цены + точные комиссии и логистику FBO/FBS (v4/product/info/prices)
        prices_resp = self._post(
            "/v4/product/info/prices",
            {"filter": {"visibility": "ALL"}, "limit": lim},
        )
        items = prices_resp.get("items") or prices_resp.get("result", {}).get("items") or []
        if not isinstance(items, list):
            return []

        out: list[MarketplaceSkuInfo] = []
        for it in items[:lim]:
            if not isinstance(it, dict):
                continue
            price_obj = it.get("price") or {}
            comm_obj = it.get("commissions") or {}
            retail = float(price_obj.get("marketing_price") or price_obj.get("price") or 0.0)
            fbo_pct = float(comm_obj.get("sales_percent_fbo") or comm_obj.get("sales_percent") or 0.0) or None
            fbs_pct = float(comm_obj.get("sales_percent_fbs") or comm_obj.get("sales_percent") or 0.0) or None

            fbo_log = (
                float(comm_obj.get("fbo_direct_flow_trans_max_amount") or 0.0)
                + float(comm_obj.get("fbo_deliv_to_customer_amount") or 0.0)
            ) or None
            fbs_log = (
                float(comm_obj.get("fbs_direct_flow_trans_max_amount") or 0.0)
                + float(comm_obj.get("fbs_deliv_to_customer_amount") or 0.0)
            ) or None

            pid = str(it.get("product_id") or "")
            offer_id = str(it.get("offer_id") or pid)
            out.append(
                MarketplaceSkuInfo(
                    marketplace="ozon",
                    sku_id=pid,
                    vendor_code=offer_id,
                    title=f"Ozon SKU {offer_id}",
                    barcode="",
                    category_name="Ozon Seller API (live)",
                    retail_price_rub=round(retail, 2),
                    commission_fbo_pct=round(fbo_pct, 2) if fbo_pct else None,
                    commission_fbs_pct=round(fbs_pct, 2) if fbs_pct else None,
                    logistics_fbo_rub=round(fbo_log, 2) if fbo_log else None,
                    logistics_fbs_rub=round(fbs_log, 2) if fbs_log else None,
                )
            )
        return out


class WildberriesReadOnlyAdapter:
    """Тонкий Read-Only клиент Wildberries API (Content v2 + Common Tariffs v1)."""

    read_only = True

    def __init__(self, api_token: str, *, timeout: float = 12.0) -> None:
        tok = str(api_token or "").strip()
        if not tok:
            raise MarketplaceAdapterError("Для Wildberries укажите Read-Only API токен (категории Контент / Тарифы).")
        self._headers = {
            "Authorization": tok,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        self._timeout = timeout

    def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=self._timeout) as cli:
                resp = cli.request(method, url, headers=self._headers, **kwargs)
        except httpx.HTTPError as exc:
            raise MarketplaceAdapterError(f"Сетевая ошибка при обращении к Wildberries API: {exc}") from exc

        if resp.status_code in (401, 403):
            raise MarketplaceAdapterError("Wildberries API отклонил токен (401/403). Проверьте срок действия и права Read-Only.")
        if resp.status_code >= 400:
            raise MarketplaceAdapterError(f"Wildberries API вернул HTTP {resp.status_code}: {resp.text[:180]}")
        data = resp.json()
        return data if isinstance(data, dict) else {}

    def fetch_commission_map(self) -> dict[str, tuple[float, float]]:
        """Возвращает {subjectName_lower: (fbo_pct, fbs_pct)} из official common-api."""
        data = self._request(
            "GET",
            f"{WB_COMMON_BASE}/api/v1/tariffs/commission",
            params={"locale": "ru"},
        )
        rows = data.get("report") or []
        mapping: dict[str, tuple[float, float]] = {}
        for r in rows:
            if not isinstance(r, dict):
                continue
            subj = str(r.get("subjectName") or "").strip().lower()
            if not subj:
                continue
            fbo = float(r.get("kgvpMarketplace") or r.get("paidStorageKgvp") or 19.5)
            fbs = float(r.get("kgvpSupplier") or fbo)
            mapping[subj] = (round(fbo, 2), round(fbs, 2))
        return mapping

    def fetch_base_box_logistics_rub(self) -> float | None:
        """Возвращает медианную базовую ставку логистики короба (1 л) на сегодня."""
        today_iso = date.today().isoformat()
        try:
            data = self._request(
                "GET",
                f"{WB_COMMON_BASE}/api/v1/tariffs/box",
                params={"date": today_iso},
            )
            wh_list = (data.get("response") or {}).get("data", {}).get("warehouseList") or []
            vals = []
            for w in wh_list:
                raw = str(w.get("boxDeliveryBase") or "").replace(",", ".").strip()
                try:
                    v = float(raw)
                    if v > 0:
                        vals.append(v)
                except ValueError:
                    continue
            if vals:
                vals.sort()
                return round(vals[len(vals) // 2], 2)
        except MarketplaceAdapterError:
            return None
        return None

    def fetch_skus_with_tariffs(self, *, limit: int = 15) -> list[MarketplaceSkuInfo]:
        lim = max(1, min(50, int(limit)))
        comm_map: dict[str, tuple[float, float]] = {}
        try:
            comm_map = self.fetch_commission_map()
        except MarketplaceAdapterError:
            # Токен может иметь доступ только к Content без Tariffs — не падаем!
            comm_map = {}

        base_log = self.fetch_base_box_logistics_rub()

        cards_resp = self._request(
            "POST",
            f"{WB_CONTENT_BASE}/content/v2/get/cards/list",
            json={"settings": {"cursor": {"limit": lim}, "filter": {"withPhoto": -1}}},
        )
        cards = cards_resp.get("cards") or []
        out: list[MarketplaceSkuInfo] = []
        for c in cards[:lim]:
            if not isinstance(c, dict):
                continue
            subj = str(c.get("subjectName") or "")
            fbo_pct, fbs_pct = comm_map.get(subj.lower(), (19.5, 21.5))
            dims = c.get("dimensions") or {}
            length = float(dims.get("length") or 0.0) or None
            width = float(dims.get("width") or 0.0) or None
            height = float(dims.get("height") or 0.0) or None
            barcode = ""
            sizes = c.get("sizes") or []
            if sizes and isinstance(sizes[0], dict):
                skus = sizes[0].get("skus") or []
                if skus:
                    barcode = str(skus[0])

            out.append(
                MarketplaceSkuInfo(
                    marketplace="wb",
                    sku_id=str(c.get("nmID") or ""),
                    vendor_code=str(c.get("vendorCode") or ""),
                    title=str(c.get("title") or c.get("vendorCode") or "WB SKU")[:120],
                    barcode=barcode,
                    category_name=subj or "Wildberries API (live)",
                    retail_price_rub=0.0,
                    commission_fbo_pct=fbo_pct,
                    commission_fbs_pct=fbs_pct,
                    logistics_fbo_rub=base_log,
                    logistics_fbs_rub=round(base_log * 1.15, 2) if base_log else None,
                    length_cm=length,
                    width_cm=width,
                    height_cm=height,
                )
            )
        return out


def fetch_marketplace_readonly(
    *,
    marketplace: str,
    api_key: str,
    client_id: str = "",
    limit: int = 15,
) -> list[dict[str, Any]]:
    """Единая точка входа Read-Only адаптера для Ozon и Wildberries."""
    mp = str(marketplace or "").strip().lower()
    if mp == "ozon":
        adapter = OzonReadOnlyAdapter(client_id=client_id, api_key=api_key)
        return [x.to_dict() for x in adapter.fetch_skus_with_tariffs(limit=limit)]
    if mp in ("wb", "wildberries"):
        adapter = WildberriesReadOnlyAdapter(api_token=api_key)
        return [x.to_dict() for x in adapter.fetch_skus_with_tariffs(limit=limit)]
    raise MarketplaceAdapterError("Поддерживаются только маркетплейсы 'ozon' и 'wb'.")
