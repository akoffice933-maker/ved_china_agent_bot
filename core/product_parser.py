"""SSRF-защищённый парсер ссылок на товары (1688, Alibaba, Taobao, Tmall, Made-in-China и др.) + классификатор ВЭД 2026."""
from __future__ import annotations

import asyncio
import html as html_lib
import ipaddress
import json
import logging
import re
import socket
from dataclasses import asdict, dataclass, field
from typing import Literal
from urllib.parse import urljoin, urlparse

import httpx

logger = logging.getLogger(__name__)

MAX_HTML_BYTES = 2 * 1024 * 1024  # 2 МБ
MAX_REDIRECTS = 5

MarketplaceCode = Literal[
    "1688", "alibaba", "taobao", "tmall", "made_in_china",
    "aliexpress", "jd", "pinduoduo", "poizon", "generic",
]

URL_RE = re.compile(r"https?://[^\s<>\"'\]\)]+", re.IGNORECASE)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class UnsafeURLError(ValueError):
    """URL не прошёл проверку безопасности (SSRF / недопустимая схема)."""


@dataclass
class CategoryProfile:
    code: str
    label: str
    hs_hint: str
    duty_pct: float
    is_radioelectronics: bool
    requires_cz: bool
    cz_note: str
    cert_label: str
    cert_rub: float
    default_weight_kg: float
    default_volume_m3_per_unit: float
    default_batch_qty: int
    cz_label_rub_per_unit: float = 2.0


CATEGORY_PROFILES: dict[str, CategoryProfile] = {
    "electronics": CategoryProfile(
        code="electronics",
        label="Электроника / радиоэлектроника (гр. 85)",
        hs_hint="8517 / 8504 / 8518 / 8525",
        duty_pct=5.0,
        is_radioelectronics=True,  # ПП РФ № 1638: фикс. сбор 73 860 ₽!
        requires_cz=True,          # Обязательная маркировка с 01.05.2026
        cz_note="Обязателен с 01.05.2026 (0,61 ₽/код + нанесение, АТК)",
        cert_label="СС ТР ТС 004/020/037 (партия)",
        cert_rub=65_000.0,
        default_weight_kg=0.35,
        default_volume_m3_per_unit=0.0018,
        default_batch_qty=500,
    ),
    "apparel": CategoryProfile(
        code="apparel",
        label="Одежда / обувь / легпром (гр. 61–64)",
        hs_hint="6109 / 6201 / 6402 / 6403",
        duty_pct=12.0,
        is_radioelectronics=False,
        requires_cz=True,
        cz_note="Обязателен для легпрома и обуви (0,61 ₽/код + печать)",
        cert_label="СС / ДС ТР ТС 017 (лёгкая пром.)",
        cert_rub=35_000.0,
        default_weight_kg=0.55,
        default_volume_m3_per_unit=0.0035,
        default_batch_qty=300,
    ),
    "cosmetics": CategoryProfile(
        code="cosmetics",
        label="Косметика и уход (гр. 33)",
        hs_hint="3304 / 3305 / 3307",
        duty_pct=6.5,
        is_radioelectronics=False,
        requires_cz=True,
        cz_note="Обязателен для парфюмерии/косметики (0,61 ₽/код)",
        cert_label="ДС ТР ТС 009 (спец. товары — СГР ~2,5 мес.)",
        cert_rub=22_000.0,
        default_weight_kg=0.25,
        default_volume_m3_per_unit=0.0010,
        default_batch_qty=500,
    ),
    "toys_kids": CategoryProfile(
        code="toys_kids",
        label="Игрушки и детские товары (гр. 95)",
        hs_hint="9503 / 9504",
        duty_pct=10.0,
        is_radioelectronics=False,
        requires_cz=True,
        cz_note="Проверьте поэтапную маркировку игр и игрушек (0,61 ₽/код)",
        cert_label="СС ТР ТС 008 (безопасность игрушек)",
        cert_rub=60_000.0,
        default_weight_kg=0.45,
        default_volume_m3_per_unit=0.0040,
        default_batch_qty=300,
    ),
    "food_tea_coffee": CategoryProfile(
        code="food_tea_coffee",
        label="Чай / кофе / шоколад / снеки (гр. 09, 18, 21)",
        hs_hint="0901 / 0902 / 1806",
        duty_pct=8.0,
        is_radioelectronics=False,
        requires_cz=True,
        cz_note="Обязателен в 2026: чай (01.04), кофе (01.06), шоколад (01.07)",
        cert_label="ДС ТР ТС 021/022 (пищевая продукция)",
        cert_rub=25_000.0,
        default_weight_kg=0.40,
        default_volume_m3_per_unit=0.0020,
        default_batch_qty=500,
    ),
    "machinery": CategoryProfile(
        code="machinery",
        label="Оборудование / станки / запчасти (гр. 84, 90)",
        hs_hint="8422 / 8479 / 8481 / 9031",
        duty_pct=5.0,
        is_radioelectronics=False,
        requires_cz=False,
        cz_note="Не требуется (проверить код ТН ВЭД и ст. 150 НК РФ!)",
        cert_label="ДС ТР ТС 010/020 (пром. оборудование)",
        cert_rub=25_000.0,
        default_weight_kg=25.0,
        default_volume_m3_per_unit=0.12,
        default_batch_qty=5,
    ),
    "furniture_home": CategoryProfile(
        code="furniture_home",
        label="Мебель / товары для дома (гр. 94, 73, 39)",
        hs_hint="9401 / 9403 / 9405 / 7323",
        duty_pct=12.0,
        is_radioelectronics=False,
        requires_cz=False,
        cz_note="Не требуется для базовой мебели (проверьте светильники/текстиль)",
        cert_label="ДС ТР ТС 025 / отказное письмо",
        cert_rub=21_500.0,
        default_weight_kg=4.0,
        default_volume_m3_per_unit=0.025,
        default_batch_qty=50,
    ),
    "general": CategoryProfile(
        code="general",
        label="Общий товар ТНП (уточнить ТН ВЭД)",
        hs_hint="уточнить у брокера",
        duty_pct=10.0,
        is_radioelectronics=False,
        requires_cz=False,
        cz_note="Проверить перечень ГИС МТ «Честный ЗНАК» по коду ТН ВЭД",
        cert_label="ДС ТР ТС / отказное письмо (ориентир)",
        cert_rub=21_500.0,
        default_weight_kg=0.80,
        default_volume_m3_per_unit=0.0040,
        default_batch_qty=200,
    ),
}

_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("electronics", (
        "наушник", "tws", "earbud", "headphone", "смарт-час", "smartwatch", "заряд", "charger",
        "powerbank", "power bank", "повербанк", "роутер", "router", "bluetooth", "wifi", "камер",
        "camera", "led", "светодиод", "смартфон", "phone", "ноутбук", "laptop", "планшет", "tablet",
        "колонк", "speaker", "плата", "pcb", "controller", "контроллер", "электроник", "electronic",
        "usb", "type-c", "hdmi", "adapter", "адаптер", "микрофон", "microphone", "bluetooth",
        "耳机", "手表", "充电", "移动电源", "音箱", "摄像头", "路由器", "平板", "电脑", "电子", "灯",
    )),
    ("apparel", (
        "одежд", "куртк", "футболк", "худи", "платье", "брюки", "джинс", "обув", "кроссовк",
        "ботинк", "пальто", "рубашк", "свитер", "костюм", "носк", "бельё", "shirt", "t-shirt",
        "jacket", "hoodie", "dress", "pants", "jeans", "shoe", "sneaker", "boot", "coat",
        "sweater", "sock", "apparel", "clothing", "garment",
        "衣服", "外套", "T恤", "卫衣", "连衣裙", "裤", "鞋", "运动鞋", "服装", "袜",
    )),
    ("cosmetics", (
        "косметик", "крем", "сыворот", "шампун", "парфюм", "духи", "маск", "помад", "лосьон",
        "cosmetic", "cream", "serum", "shampoo", "perfume", "lipstick", "lotion", "skincare",
        "makeup", "mask", "面霜", "精华", "洗发", "香水", "口红", "护肤", "化妆", "面膜",
    )),
    ("toys_kids", (
        "игрушк", "конструктор", "кукл", "детск", "lego", "toy", "doll", "plush", "baby", "kids",
        "puzzle", "stroller", "玩具", "积木", "娃娃", "儿童", "婴儿", "毛绒",
    )),
    ("food_tea_coffee", (
        "чай", "кофе", "шоколад", "какао", "снек", "чайник пуэр", "tea", "coffee", "chocolate",
        "matcha", "puer", "snack", "茶", "咖啡", "巧克力", "零食", "食品",
    )),
    ("machinery", (
        "станок", "насос", "компрессор", "двигател", "пресс", "клапан", "арматур", "редуктор",
        "принтер", "фрезер", "конвейер", "запчаст", "датчик", "cnc", "machine", "pump", "compressor",
        "motor", "valve", "gearbox", "bearing", "подшипник", "laser", "лазер", "printer", "excavator",
        "machine tool", "equipment", "机械", "机床", "泵", "压缩机", "电机", "阀门", "轴承", "传感器", "设备",
    )),
    ("furniture_home", (
        "мебел", "стул", "стол", "диван", "кресл", "шкаф", "кроват", "посуд", "термос", "кружк",
        "органайзер", "furniture", "chair", "table", "sofa", "cabinet", "bed", "desk", "mug",
        "thermos", "kitchen", "home", "家具", "椅子", "桌子", "沙发", "床", "保温杯", "厨具",
    )),
]

_DG_KEYWORDS = (
    "battery", "lithium", "li-ion", "powerbank", "power bank", "18650", "батаре", "аккумулятор",
    "литий", "повербанк", "аэрозол", "aerosol", "жидкост", "liquid", "магнит", "magnet",
    "powder", "порошок", "电池", "锂电", "移动电源", "液体", "磁铁", "粉末",
)

_SANCTION_KEYWORDS = (
    "drone", "uav", "quadcopter", "дрон", "бпла", "квадрокоптер", "тепловизор", "thermal imaging",
    "h100", "a100", "b200", "fpga", "asic", "miner", "майнер", "military", "военн", "ballistic",
    "бронежилет", "night vision", "прицел", "optic scope", "无人机", "热成像", "矿机", "军用",
)

_ANTIBOT_MARKERS = (
    "baxia-dialog", "x5sec", "punish", "_____tmd_____", "sec.1688.com", "login.taobao.com",
    "captcha", "cf-browser-verification", "just a moment...", "enable javascript and cookies",
    "robot check", "access denied", "verify you are human", "请拖动滑块", "验证码",
)


@dataclass
class ProductInfo:
    url: str
    marketplace: MarketplaceCode
    marketplace_label: str
    fetch_status: Literal["ok", "blocked", "partial", "error", "manual"]
    fetch_note: str
    title: str = ""
    description: str = ""
    unit_price: float | None = None
    currency: str = "CNY"
    price_range_text: str = ""
    moq: int | None = None
    unit_weight_kg: float | None = None
    unit_volume_m3: float | None = None
    dimensions_cm: str = ""
    category_code: str = "general"
    category_label: str = "Общий товар ТНП (уточнить ТН ВЭД)"
    hs_hint: str = "уточнить у брокера"
    duty_pct: float = 10.0
    is_radioelectronics: bool = False
    requires_cz: bool = False
    cz_note: str = ""
    cert_label: str = ""
    cert_rub: float = 21_500.0
    has_dg_risk: bool = False
    has_sanction_risk: bool = False
    missing_fields: list[str] = field(default_factory=list)
    used_default_weight: bool = False
    used_default_volume: bool = False
    raw_qty_override: int | None = None
    fetch_engine: str = "httpx"
    price_tiers: list[dict] = field(default_factory=list)
    tnved_match_code: str = ""
    tnved_match_title: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def extract_1688_offer_id(url: str) -> str | None:
    """Извлекает offerId из ссылок detail.1688.com/offer/997267311734.html (референс: buxian-trade/1688-product-scraper-pro)."""
    m = re.search(r"1688\.com/offer/(\d{6,16})", url, re.IGNORECASE)
    return m.group(1) if m else None


def parse_1688_apify_item(url: str, item: dict) -> ProductInfo:
    """Нормализует JSON-выход MIT-актора buxian-trade/1688-product-scraper-pro (без логина/куки 1688)."""
    title = str(item.get("title") or "").strip()
    price_obj = item.get("price") or {}
    tiers = item.get("priceTiers") or []
    unit_price: float | None = None
    price_range_text = ""
    if isinstance(price_obj, dict) and price_obj.get("min"):
        p_min = _normalize_number(str(price_obj.get("min")))
        p_max = _normalize_number(str(price_obj.get("max") or price_obj.get("min")))
        if p_min:
            unit_price = p_min
            price_range_text = f"{p_min:g}–{p_max:g} CNY" if (p_max and p_max > p_min) else f"{p_min:g} CNY"
    if unit_price is None and tiers and isinstance(tiers[0], dict) and tiers[0].get("price"):
        unit_price = _normalize_number(str(tiers[0]["price"]))
        if unit_price:
            price_range_text = f"{unit_price:g} CNY"

    moq = None
    if item.get("minOrderQuantity"):
        try:
            moq = int(item["minOrderQuantity"])
        except (TypeError, ValueError):
            pass

    weight_kg = None
    if item.get("weight_g"):
        try:
            wg = float(item["weight_g"])
            if wg > 0:
                weight_kg = round(wg / 1000.0, 3)
        except (TypeError, ValueError):
            pass

    dims_str = ""
    vol_m3 = None
    dim = item.get("dimension") or {}
    if isinstance(dim, dict) and dim.get("length_cm") and dim.get("width_cm") and dim.get("height_cm"):
        length_cm, w, h = float(dim["length_cm"]), float(dim["width_cm"]), float(dim["height_cm"])
        dims_str = f"{length_cm:g}×{w:g}×{h:g} см"
        vol_m3 = round((length_cm * w * h) / 1_000_000.0, 6)
    elif isinstance(dim, dict) and dim.get("volume_cm3"):
        vol_m3 = round(float(dim["volume_cm3"]) / 1_000_000.0, 6)

    cat, dg, sanct = classify_product(f"{title} {url}")
    missing: list[str] = []
    if not title:
        missing.append("title")
    if unit_price is None:
        missing.append("unit_price")
    if weight_kg is None:
        missing.append("unit_weight_kg")

    return ProductInfo(
        url=url,
        marketplace="1688",
        marketplace_label="1688.com (внутр. опт КНР)",
        fetch_status="ok" if not missing else "partial",
        fetch_note="Считано через MIT-актор 1688-product-scraper-pro (без логина/куки, с priceTiers и весом).",
        title=title[:180],
        unit_price=unit_price,
        currency="CNY",
        price_range_text=price_range_text,
        moq=moq,
        unit_weight_kg=weight_kg,
        unit_volume_m3=vol_m3,
        dimensions_cm=dims_str,
        category_code=cat.code,
        category_label=cat.label,
        hs_hint=cat.hs_hint,
        duty_pct=cat.duty_pct,
        is_radioelectronics=cat.is_radioelectronics,
        requires_cz=cat.requires_cz,
        cz_note=cat.cz_note,
        cert_label=cat.cert_label,
        cert_rub=cat.cert_rub,
        has_dg_risk=dg,
        has_sanction_risk=sanct,
        missing_fields=missing,
        used_default_weight=weight_kg is None,
        used_default_volume=vol_m3 is None,
        fetch_engine="apify_1688",
        price_tiers=[t for t in tiers if isinstance(t, dict)],
    )


def _try_extruct_structured(html: str, base_url: str) -> dict:
    """Опционально использует scrapinghub/extruct (BSD-3-Clause) для Microdata / JSON-LD / OpenGraph."""
    try:
        import extruct  # type: ignore
    except ImportError:
        return {}
    try:
        data = extruct.extract(html, base_url=base_url, syntaxes=["json-ld", "microdata", "opengraph"], errors="ignore")
    except Exception:
        return {}
    out: dict = {}
    for item in data.get("microdata", []) + data.get("json-ld", []):
        if not isinstance(item, dict):
            continue
        t = str(item.get("@type") or item.get("type") or "").lower()
        raw_props = item.get("properties")
        props = raw_props if isinstance(raw_props, dict) else item
        if "product" in t:
            if props.get("name") and not out.get("name"):
                out["name"] = str(props["name"]).strip()
            offers = props.get("offers")
            if isinstance(offers, dict):
                raw_op = offers.get("properties")
                op = raw_op if isinstance(raw_op, dict) else offers
                if op.get("price") and out.get("price") is None:
                    out["price"] = _normalize_number(str(op["price"]))
                if op.get("priceCurrency") and not out.get("currency"):
                    out["currency"] = str(op["priceCurrency"]).upper()
    return out


def extract_first_url(text: str) -> str | None:
    if not text:
        return None
    m = URL_RE.search(text)
    if not m:
        return None
    return m.group(0).rstrip(".,;!?)")


def detect_marketplace(url: str) -> tuple[MarketplaceCode, str]:
    host = (urlparse(url).hostname or "").lower()
    mapping: list[tuple[tuple[str, ...], MarketplaceCode, str]] = [
        (("1688.com",), "1688", "1688.com (внутр. опт КНР)"),
        (("alibaba.com",), "alibaba", "Alibaba.com (экспорт B2B)"),
        (("tmall.com", "tmall.hk"), "tmall", "Tmall (КНР)"),
        (("taobao.com",), "taobao", "Taobao (КНР)"),
        (("made-in-china.com",), "made_in_china", "Made-in-China (экспорт B2B)"),
        (("aliexpress.com", "aliexpress.ru"), "aliexpress", "AliExpress"),
        (("jd.com", "jd.hk"), "jd", "JD.com (КНР)"),
        (("pinduoduo.com", "yangkeduo.com"), "pinduoduo", "Pinduoduo (КНР)"),
        (("dewu.com", "poizon.com"), "poizon", "Poizon / Dewu"),
    ]
    for domains, code, label in mapping:
        if any(host == d or host.endswith("." + d) for d in domains):
            return code, label
    return "generic", host or "Веб-сайт"


def _default_currency_for_marketplace(mp: MarketplaceCode) -> str:
    if mp in ("alibaba", "made_in_china"):
        return "USD"
    return "CNY"


def _is_forbidden_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


async def validate_public_url(url: str) -> str:
    """Проверяет схему (только http/https) и отсутствие приватных/loopback IP (защита от SSRF)."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ("http", "https"):
        raise UnsafeURLError("Допускаются только ссылки http:// и https://")
    host = parsed.hostname
    if not host:
        raise UnsafeURLError("Некорректный адрес сайта в ссылке.")
    low_host = host.lower()
    if low_host in ("localhost", "localhost.localdomain") or low_host.endswith((".local", ".internal")):
        raise UnsafeURLError("Локальные и внутренние адреса запрещены (SSRF-защита).")

    # Если передан литеральный IP
    try:
        if _is_forbidden_ip(host):
            raise UnsafeURLError("Приватный или служебный IP запрещён (SSRF-защита).")
        return url.strip()
    except ValueError:
        pass

    # DNS-резолв в отдельном потоке (чтобы не блокировать event loop)
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except OSError:
        # Ошибка DNS не является SSRF — пусть её красиво обработает fetcher
        return url.strip()

    for info in infos:
        ip_str = str(info[4][0])
        if _is_forbidden_ip(ip_str):
            raise UnsafeURLError(f"Хост {host} указывает на запрещённый внутренний IP.")
    return url.strip()


def validate_public_url_sync(url: str) -> str:
    """Синхронная проверка (для CLI/валидаторов без event loop)."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ("http", "https"):
        raise UnsafeURLError("Допускаются только ссылки http:// и https://")
    host = parsed.hostname
    if not host:
        raise UnsafeURLError("Некорректный адрес сайта в ссылке.")
    low_host = host.lower()
    if low_host in ("localhost", "localhost.localdomain") or low_host.endswith((".local", ".internal")):
        raise UnsafeURLError("Локальные и внутренние адреса запрещены (SSRF-защита).")
    try:
        if _is_forbidden_ip(host):
            raise UnsafeURLError("Приватный или служебный IP запрещён (SSRF-защита).")
    except ValueError:
        try:
            for info in socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM):
                if _is_forbidden_ip(str(info[4][0])):
                    raise UnsafeURLError(f"Хост {host} указывает на запрещённый внутренний IP.")
        except OSError:
            pass
    return url.strip()


def _normalize_number(raw: str) -> float | None:
    s = raw.strip().replace("\u00a0", "").replace(" ", "")
    if not s:
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    try:
        val = float(s)
        return val if val > 0 else None
    except ValueError:
        return None


def _normalize_currency(raw: str | None, default: str = "CNY") -> str:
    if not raw:
        return default
    t = raw.upper().strip()
    if t in ("CNY", "RMB", "¥", "￥", "元", "ЮАНЬ", "ЮАНЯ", "ЮАНЕЙ"):
        return "CNY"
    if t in ("USD", "$", "US$", "ДОЛЛ", "ДОЛЛАР", "ДОЛЛАРОВ"):
        return "USD"
    if t in ("EUR", "€", "ЕВРО"):
        return "EUR"
    if t in ("RUB", "RUR", "₽", "РУБ"):
        return "RUB"
    return default


def classify_product(text: str) -> tuple[CategoryProfile, bool, bool]:
    low = (text or "").lower()
    cat_code = "general"
    for code, kws in _CATEGORY_KEYWORDS:
        if any(kw in low for kw in kws):
            cat_code = code
            break
    dg_risk = any(kw in low for kw in _DG_KEYWORDS)
    sanction_risk = any(kw in low for kw in _SANCTION_KEYWORDS)
    return CATEGORY_PROFILES[cat_code], dg_risk, sanction_risk


def _is_antibot_page(html: str, title: str = "") -> bool:
    low = (html[:60000] + " " + title).lower()
    if any(m in low for m in _ANTIBOT_MARKERS):
        return True
    # Если есть структурированные мета-теги товара (JSON-LD / OpenGraph), это нормальная карточка
    if any(k in low for k in ("application/ld+json", "og:title", "product:price:amount", "og:price:amount")):
        return False
    stripped = re.sub(r"<[^>]+>", " ", html).strip()
    if len(stripped) < 120 and ("<script" in low or "window." in low):
        return True
    return False


def _extract_meta_tags(html: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    for m in re.finditer(r"<meta\s+([^>]+)>", html, re.IGNORECASE | re.DOTALL):
        attrs = m.group(1)
        km = re.search(r'(?:property|name|itemprop)\s*=\s*["\']([^"\']+)["\']', attrs, re.IGNORECASE)
        vm = re.search(r'content\s*=\s*["\']([^"\']*)["\']', attrs, re.IGNORECASE | re.DOTALL)
        if km and vm:
            meta[km.group(1).strip().lower()] = html_lib.unescape(vm.group(1).strip())
    return meta


def _extract_jsonld_product(html: str) -> dict:
    found: dict = {}
    for m in re.finditer(
        r'<script[^>]*type\s*=\s*["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.IGNORECASE | re.DOTALL,
    ):
        raw = m.group(1).strip()
        try:
            data = json.loads(raw)
        except Exception:
            continue
        candidates = data if isinstance(data, list) else [data]
        if isinstance(data, dict) and isinstance(data.get("@graph"), list):
            candidates.extend(data["@graph"])
        for obj in candidates:
            if not isinstance(obj, dict):
                continue
            otype = str(obj.get("@type", "")).lower()
            if "product" in otype:
                if obj.get("name") and not found.get("name"):
                    found["name"] = html_lib.unescape(str(obj["name"]).strip())
                if obj.get("description") and not found.get("description"):
                    found["description"] = html_lib.unescape(str(obj["description"]).strip())
                if obj.get("weight") and not found.get("weight"):
                    found["weight"] = obj["weight"]
                offers = obj.get("offers")
                offer_list = offers if isinstance(offers, list) else ([offers] if isinstance(offers, dict) else [])
                for off in offer_list:
                    if not isinstance(off, dict):
                        continue
                    price = off.get("price") or off.get("lowPrice") or off.get("highPrice")
                    cur = off.get("priceCurrency")
                    if price is not None and found.get("price") is None:
                        p = _normalize_number(str(price))
                        if p:
                            found["price"] = p
                    if off.get("lowPrice") and off.get("highPrice"):
                        found["price_range"] = f"{off['lowPrice']}–{off['highPrice']} {cur or ''}".strip()
                    if cur and not found.get("currency"):
                        found["currency"] = str(cur).upper()
                    elig = off.get("eligibleQuantity")
                    if isinstance(elig, dict) and elig.get("minValue"):
                        try:
                            found["moq"] = int(float(elig["minValue"]))
                        except ValueError:
                            pass
    return found


def _extract_weight_kg(text: str) -> float | None:
    # Явный вес в JSON/тексте (приоритет grossWeight / unitWeight / вес)
    patterns = [
        r'(?:grossweight|unitweight|netweight|single\s+gross\s+weight|вес\s*(?:брутто|товара|1\s*шт)?)["\':\s]{1,12}(\d{1,5}(?:[.,]\d{1,3})?)\s*(kg|кг|g|г|gr|gram)?',
        r'\b(\d{1,4}(?:[.,]\d{1,3})?)\s*(kg|кг|kilogram)\b',
        r'\b(\d{2,5}(?:[.,]\d{1,2})?)\s*(g|г|гр|gram)\b',
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if not m:
            continue
        val = _normalize_number(m.group(1))
        if val is None:
            continue
        unit = (m.group(2) or "kg").lower()
        kg = val / 1000.0 if unit in ("g", "г", "гр", "gram") else val
        if 0.005 <= kg <= 25_000.0:
            return round(kg, 3)
    return None


def _extract_dimensions(text: str) -> tuple[str, float | None]:
    m = re.search(
        r'(\d{1,3}(?:[.,]\d{1,2})?)\s*[xх×*]\s*(\d{1,3}(?:[.,]\d{1,2})?)\s*[xх×*]\s*(\d{1,3}(?:[.,]\d{1,2})?)\s*(cm|см|mm|мм)?',
        text,
        re.IGNORECASE,
    )
    if not m:
        return "", None
    length_val, w, h = _normalize_number(m.group(1)), _normalize_number(m.group(2)), _normalize_number(m.group(3))
    if not (length_val and w and h):
        return "", None
    unit = (m.group(4) or "cm").lower()
    if unit in ("mm", "мм"):
        l_cm, w_cm, h_cm = length_val / 10.0, w / 10.0, h / 10.0
    else:
        l_cm, w_cm, h_cm = length_val, w, h
    vol_m3 = (l_cm * w_cm * h_cm) / 1_000_000.0
    if 0.00001 <= vol_m3 <= 65.0:
        return f"{l_cm:g}×{w_cm:g}×{h_cm:g} см", round(vol_m3, 6)
    return "", None


def _extract_moq(text: str) -> int | None:
    patterns = [
        r'(?:"minOrder"|"moq"|"minOrderQuantity"|"beginAmount")\s*[:=]\s*["\']?(\d{1,6})',
        r'(?:moq|min\.?\s*order|minimum\s+order|起订量?|от)\s*[:\-]?\s*(\d{1,6})\s*(?:pcs|pc|pieces|units|sets|шт|件|套)?',
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            q = int(m.group(1))
            if 1 <= q <= 100_000:
                return q
    return None


def _extract_price_from_text(text: str, default_currency: str) -> tuple[float | None, str, str]:
    patterns = [
        # Диапазоны: $5.20 - $8.50 / ¥12.50 - ¥18.00 / US $12.00-15.00
        (r'(?:US\s*\$|\$)\s*(\d{1,6}(?:[.,]\d{1,2})?)\s*[-–~]\s*(?:US\s*\$|\$)?\s*(\d{1,6}(?:[.,]\d{1,2})?)', "USD"),
        (r'(?:CNY|RMB|¥|￥)\s*(\d{1,7}(?:[.,]\d{1,2})?)\s*[-–~]\s*(?:CNY|RMB|¥|￥)?\s*(\d{1,7}(?:[.,]\d{1,2})?)', "CNY"),
        (r'(?:EUR|€)\s*(\d{1,6}(?:[.,]\d{1,2})?)\s*[-–~]\s*(?:EUR|€)?\s*(\d{1,6}(?:[.,]\d{1,2})?)', "EUR"),
        # Одиночные цены с явным знаком/кодом валюты
        (r'(?:US\s*\$|\$)\s*(\d{1,6}(?:[.,]\d{1,2})?)', "USD"),
        (r'(\d{1,6}(?:[.,]\d{1,2})?)\s*(?:USD|US\$)', "USD"),
        (r'(?:CNY|RMB|¥|￥)\s*(\d{1,7}(?:[.,]\d{1,2})?)', "CNY"),
        (r'(\d{1,7}(?:[.,]\d{1,2})?)\s*(?:CNY|RMB|元|юан\w*)', "CNY"),
        (r'(?:EUR|€)\s*(\d{1,6}(?:[.,]\d{1,2})?)', "EUR"),
        (r'(\d{1,6}(?:[.,]\d{1,2})?)\s*(?:EUR|€|евро)', "EUR"),
        (r'(\d{1,8}(?:[.,]\d{1,2})?)\s*(?:₽|RUB|руб\.?)', "RUB"),
    ]
    for pat, cur in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if not m:
            continue
        p1 = _normalize_number(m.group(1))
        if p1 is None:
            continue
        if m.lastindex and m.lastindex >= 2 and m.group(2):
            p2 = _normalize_number(m.group(2))
            if p2 and p2 >= p1:
                avg = round((p1 + p2) / 2.0, 2)
                return avg, cur, f"{p1:g}–{p2:g} {cur}"
        return p1, cur, f"{p1:g} {cur}"
    return None, default_currency, ""


def parse_product_html(url: str, html: str, *, http_status: int = 200) -> ProductInfo:
    """Извлекает структурированные данные товара из HTML (JSON-LD, OpenGraph, JS-блобы, текст)."""
    mp, mp_label = detect_marketplace(url)
    default_cur = _default_currency_for_marketplace(mp)

    title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    html_title = html_lib.unescape(re.sub(r"\s+", " ", title_m.group(1))).strip() if title_m else ""

    if _is_antibot_page(html, html_title) or http_status in (403, 429, 503):
        note = (
            f"{mp_label} включил антибот/капчу (HTTP {http_status}) — авточтение заблокировано площадкой. "
            "Нажмите «Уточнить цену / кол-во / вес» и отправьте параметры одним сообщением "
            "(например: <code>цена 38 cny, 500 шт, вес 0.4 кг, TWS наушники</code>)."
        )
        cat, dg, sanct = classify_product(url + " " + html_title)
        return ProductInfo(
            url=url,
            marketplace=mp,
            marketplace_label=mp_label,
            fetch_status="blocked",
            fetch_note=note,
            title="",
            currency=default_cur,
            category_code=cat.code,
            category_label=cat.label,
            hs_hint=cat.hs_hint,
            duty_pct=cat.duty_pct,
            is_radioelectronics=cat.is_radioelectronics,
            requires_cz=cat.requires_cz,
            cz_note=cat.cz_note,
            cert_label=cat.cert_label,
            cert_rub=cat.cert_rub,
            has_dg_risk=dg,
            has_sanction_risk=sanct,
            missing_fields=["title", "unit_price", "unit_weight_kg"],
        )

    meta = _extract_meta_tags(html)
    ld = _extract_jsonld_product(html)
    ext = _try_extruct_structured(html, url)
    if ext:
        for k, v in ext.items():
            ld.setdefault(k, v)

    title = (
        ld.get("name")
        or meta.get("og:title")
        or meta.get("twitter:title")
        or html_title
        or ""
    ).strip()
    # Чистим хвосты площадок
    title = re.sub(r"\s*[-|–]\s*(?:1688\.com|Alibaba\.com|Made-in-China\.com|Taobao|Tmall|AliExpress).*$", "", title, flags=re.IGNORECASE).strip()

    description = (
        ld.get("description")
        or meta.get("og:description")
        or meta.get("description")
        or ""
    ).strip()[:600]

    # Цена: JSON-LD -> Meta -> embedded JS -> plain text
    price: float | None = ld.get("price")
    cur: str = _normalize_currency(ld.get("currency"), default_cur)
    price_range_text: str = ld.get("price_range", "")

    if price is None:
        mp_price = (
            meta.get("product:price:amount")
            or meta.get("og:price:amount")
            or meta.get("price")
        )
        if mp_price:
            price = _normalize_number(mp_price)
            cur = _normalize_currency(meta.get("product:price:currency") or meta.get("og:price:currency"), default_cur)

    # Embedded JS blobs (Alibaba / 1688 / Made-in-China / Shopify)
    if price is None:
        js_m = re.search(
            r'(?:"price"|"skuPrice"|"discountPrice"|"minPrice"|"offerPrice")\s*:\s*["\']?(\d{1,7}(?:[.,]\d{1,2})?)["\']?',
            html,
            re.IGNORECASE,
        )
        if js_m:
            price = _normalize_number(js_m.group(1))
            cm = re.search(r'(?:"priceCurrency"|"currency"|"currencyCode")\s*:\s*["\']([A-Z]{3})["\']', html, re.IGNORECASE)
            cur = _normalize_currency(cm.group(1) if cm else None, default_cur)

    plain_text = html_lib.unescape(re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.IGNORECASE | re.DOTALL))
    plain_text = re.sub(r"<[^>]+>", " ", plain_text)
    plain_text = re.sub(r"\s+", " ", plain_text)[:40000]

    if price is None:
        price, cur, price_range_text = _extract_price_from_text(f"{title} {description} {plain_text[:8000]}", default_cur)
    elif not price_range_text:
        price_range_text = f"{price:g} {cur}"

    # Вес
    weight_kg: float | None = None
    ld_w = ld.get("weight")
    if isinstance(ld_w, dict):
        wv = _normalize_number(str(ld_w.get("value", "")))
        unit_code = str(ld_w.get("unitCode", "KGM")).upper()
        if wv:
            weight_kg = round(wv / 1000.0 if unit_code in ("GRM", "G") else wv, 3)
    elif isinstance(ld_w, str):
        weight_kg = _extract_weight_kg(ld_w)
    if weight_kg is None:
        weight_kg = _extract_weight_kg(f"{description} {html[:120000]}")

    # Габариты и объём
    dims_str, vol_m3 = _extract_dimensions(f"{description} {plain_text[:15000]}")

    # MOQ
    moq = ld.get("moq") or _extract_moq(f"{description} {html[:120000]}")

    # Классификация ВЭД 2026
    cat, dg_risk, sanction_risk = classify_product(f"{title} {description} {meta.get('keywords', '')} {url}")

    missing: list[str] = []
    if not title:
        missing.append("title")
    if price is None:
        missing.append("unit_price")
    if weight_kg is None:
        missing.append("unit_weight_kg")

    status: Literal["ok", "partial"] = "ok" if not missing else "partial"
    note = (
        f"Карточка прочитана с {mp_label}."
        if status == "ok"
        else f"Карточка прочитана частично ({mp_label}): не найдены {', '.join(missing)} — использованы типовые ориентиры категории."
    )

    return ProductInfo(
        url=url,
        marketplace=mp,
        marketplace_label=mp_label,
        fetch_status=status,
        fetch_note=note,
        title=title[:180],
        description=description[:400],
        unit_price=price,
        currency=cur,
        price_range_text=price_range_text,
        moq=moq,
        unit_weight_kg=weight_kg,
        unit_volume_m3=vol_m3,
        dimensions_cm=dims_str,
        category_code=cat.code,
        category_label=cat.label,
        hs_hint=cat.hs_hint,
        duty_pct=cat.duty_pct,
        is_radioelectronics=cat.is_radioelectronics,
        requires_cz=cat.requires_cz,
        cz_note=cat.cz_note,
        cert_label=cat.cert_label,
        cert_rub=cat.cert_rub,
        has_dg_risk=dg_risk,
        has_sanction_risk=sanction_risk,
        missing_fields=missing,
        used_default_weight=weight_kg is None,
        used_default_volume=vol_m3 is None,
    )


async def _fetch_via_curl_cffi(url: str, timeout_sec: float) -> tuple[int, str] | None:
    """Tier 1: опциональный lexiforest/curl_cffi (Apache-2.0) — TLS/JA3 + HTTP/2 с SSRF-проверкой каждого редиректа."""
    try:
        from curl_cffi.requests import AsyncSession  # type: ignore
    except ImportError:
        return None
    try:
        cur_url = await validate_public_url(url)
        async with AsyncSession(impersonate="chrome", timeout=timeout_sec) as s:
            for _ in range(MAX_REDIRECTS + 1):
                r = await s.get(cur_url, allow_redirects=False)
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    next_url = urljoin(cur_url, str(r.headers["location"]))
                    cur_url = await validate_public_url(next_url)
                    continue
                return r.status_code, r.text[:MAX_HTML_BYTES]
    except UnsafeURLError:
        raise
    except Exception as exc:
        logger.debug("curl_cffi fallback failed for %s: %s", url, exc)
        return None
    return None


async def _fetch_via_crawl4ai(url: str, crawl4ai_url: str, crawl4ai_token: str, timeout_sec: float) -> tuple[int, str] | None:
    """Tier 2: self-hosted unclecode/crawl4ai v0.8.5 (Apache-2.0, JS + Shadow DOM + 3-tier anti-bot)."""
    if not crawl4ai_url:
        return None
    headers = {"Content-Type": "application/json"}
    if crawl4ai_token:
        headers["Authorization"] = f"Bearer {crawl4ai_token}"
    try:
        async with httpx.AsyncClient(timeout=max(timeout_sec, 25.0)) as client:
            r = await client.post(
                f"{crawl4ai_url.rstrip('/')}/crawl",
                headers=headers,
                json={"urls": [url], "crawler_config": {"type": "CrawlerRunConfig", "params": {"flatten_shadow_dom": True}}},
            )
            if r.status_code != 200:
                return None
            data = r.json()
            results = data.get("results") or []
            if results and isinstance(results[0], dict):
                html_out = results[0].get("html") or results[0].get("cleaned_html") or ""
                if html_out:
                    return 200, str(html_out)[:MAX_HTML_BYTES]
    except Exception as exc:
        logger.debug("Crawl4AI fallback failed for %s: %s", url, exc)
    return None


async def _fetch_via_apify_1688(url: str, apify_token: str, actor: str, timeout_sec: float) -> ProductInfo | None:
    """Tier 3: MIT-актор buxian-trade/1688-product-scraper-pro на Apify (1688 без логина/куки)."""
    offer_id = extract_1688_offer_id(url)
    if not (offer_id and apify_token) or not re.fullmatch(r"[A-Za-z0-9._~-]+", actor or ""):
        return None
    endpoint = f"https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"
    try:
        async with httpx.AsyncClient(timeout=max(timeout_sec, 45.0)) as client:
            r = await client.post(
                endpoint,
                params={"token": apify_token},
                json={"offerIds": [offer_id], "maxItems": 1},
            )
            if r.status_code in (200, 201):
                items = r.json()
                if isinstance(items, list) and items and isinstance(items[0], dict):
                    return parse_1688_apify_item(url, items[0])
    except Exception as exc:
        logger.debug("Apify 1688 actor failed for %s: %s", url, exc)
    return None


async def fetch_and_parse_product(
    url: str,
    *,
    timeout_sec: float = 12.0,
    crawl4ai_url: str = "",
    crawl4ai_token: str = "",
    apify_token: str = "",
    apify_1688_actor: str = "buxian_trade~1688-scraper",
    scraper_api_url: str = "",
    scraper_api_key: str = "",
    html_override: str | None = None,
) -> ProductInfo:
    """Многоуровневое SSRF-защищённое чтение: httpx → curl_cffi → Crawl4AI → Apify 1688 → Scraper API."""
    mp, mp_label = detect_marketplace(url)

    if html_override is not None:
        info = parse_product_html(url, html_override, http_status=200)
        info.fetch_engine = "html_override"
        return info

    try:
        current_url = await validate_public_url(url)
    except UnsafeURLError as exc:
        return ProductInfo(
            url=url,
            marketplace=mp,
            marketplace_label=mp_label,
            fetch_status="error",
            fetch_note=str(exc),
            currency=_default_currency_for_marketplace(mp),
            missing_fields=["title", "unit_price", "unit_weight_kg"],
        )

    # Для 1688 при наличии APIFY_TOKEN сразу используем специализированный MIT-актор (priceTiers + weight_g!)
    if mp == "1688" and apify_token:
        apify_res = await _fetch_via_apify_1688(current_url, apify_token, apify_1688_actor, timeout_sec)
        if apify_res is not None:
            return apify_res

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,ru;q=0.8,zh-CN;q=0.7",
    }

    best_info: ProductInfo | None = None

    # Tier 0: быстрый SSRF-безопасный httpx
    try:
        async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=False, headers=headers) as client:
            resp = None
            for _ in range(MAX_REDIRECTS + 1):
                r = await client.get(current_url)
                if r.status_code in (301, 302, 303, 307, 308):
                    loc = r.headers.get("location")
                    if not loc:
                        resp = r
                        break
                    next_url = urljoin(current_url, loc)
                    current_url = await validate_public_url(next_url)
                    continue
                resp = r
                break
            if resp is None:
                raise httpx.TooManyRedirects("Превышен лимит редиректов")

            raw_bytes = resp.content[:MAX_HTML_BYTES]
            enc = resp.encoding or "utf-8"
            try:
                html_text = raw_bytes.decode(enc, errors="replace")
            except LookupError:
                html_text = raw_bytes.decode("utf-8", errors="replace")
            best_info = parse_product_html(current_url, html_text, http_status=resp.status_code)
            best_info.fetch_engine = "httpx"
            if best_info.fetch_status == "ok":
                return best_info
    except UnsafeURLError as exc:
        return ProductInfo(
            url=url, marketplace=mp, marketplace_label=mp_label,
            fetch_status="error", fetch_note=str(exc),
            currency=_default_currency_for_marketplace(mp),
            missing_fields=["title", "unit_price", "unit_weight_kg"],
        )
    except Exception as exc:
        logger.warning("Tier 0 httpx error for %s: %s", url, exc)

    # Tier 1: curl_cffi (Chrome TLS/JA3 fingerprint, Apache-2.0)
    if best_info is None or best_info.fetch_status in ("blocked", "error"):
        cffi = await _fetch_via_curl_cffi(current_url, timeout_sec)
        if cffi is not None:
            cand = parse_product_html(current_url, cffi[1], http_status=cffi[0])
            cand.fetch_engine = "curl_cffi"
            if cand.fetch_status == "ok" or (cand.fetch_status == "partial" and (best_info is None or best_info.fetch_status != "partial")):
                return cand
            best_info = best_info or cand

    # Tier 2: Crawl4AI Docker (JS-rendering + Shadow DOM + anti-bot escalation, Apache-2.0)
    if (best_info is None or best_info.fetch_status in ("blocked", "error")) and crawl4ai_url:
        c4a = await _fetch_via_crawl4ai(current_url, crawl4ai_url, crawl4ai_token, timeout_sec)
        if c4a is not None:
            cand = parse_product_html(current_url, c4a[1], http_status=c4a[0])
            cand.fetch_engine = "crawl4ai"
            if cand.fetch_status in ("ok", "partial"):
                return cand
            best_info = cand

    # Tier 4: внешний proxy/scraper API (ScrapingBee / ZenRows / Patchright-сервис)
    if (best_info is None or best_info.fetch_status in ("blocked", "error")) and scraper_api_url and scraper_api_key:
        try:
            async with httpx.AsyncClient(timeout=max(timeout_sec, 25.0)) as client:
                r = await client.get(
                    scraper_api_url,
                    params={"api_key": scraper_api_key, "url": current_url, "render_js": "true"},
                )
                cand = parse_product_html(current_url, r.text[:MAX_HTML_BYTES], http_status=r.status_code)
                cand.fetch_engine = "scraper_api"
                if cand.fetch_status in ("ok", "partial"):
                    return cand
                best_info = cand
        except Exception as exc:
            logger.warning("Tier 4 scraper_api error for %s: %s", url, exc)

    if best_info is not None:
        return best_info

    cat, dg, sanct = classify_product(url)
    return ProductInfo(
        url=url,
        marketplace=mp,
        marketplace_label=mp_label,
        fetch_status="error",
        fetch_note=(
            f"Не удалось открыть ссылку {mp_label}. "
            "Введите параметры вручную одним сообщением, например: "
            "<code>цена 38 cny, 500 шт, вес 0.4 кг, наушники</code>."
        ),
        currency=_default_currency_for_marketplace(mp),
        category_code=cat.code,
        category_label=cat.label,
        hs_hint=cat.hs_hint,
        duty_pct=cat.duty_pct,
        is_radioelectronics=cat.is_radioelectronics,
        requires_cz=cat.requires_cz,
        cz_note=cat.cz_note,
        cert_label=cat.cert_label,
        cert_rub=cat.cert_rub,
        has_dg_risk=dg,
        has_sanction_risk=sanct,
        missing_fields=["title", "unit_price", "unit_weight_kg"],
    )


def parse_manual_overrides(text: str) -> dict:
    """Разбирает свободное уточнение пользователя: 'цена 38 cny, 500 шт, вес 0.4 кг, пошлина 5%, усн, TWS'."""
    out: dict = {}
    t = text.strip()
    low = t.lower()

    # Цена + валюта
    pm = re.search(
        r'(?:цена|price|стоим\w*)?\s*[:=]?\s*(\d{1,7}(?:[.,]\d{1,2})?)\s*(cny|rmb|¥|￥|元|юан\w*|usd|\$|евро|eur|€|rub|₽|руб\.?)',
        t,
        re.IGNORECASE,
    )
    if pm:
        p = _normalize_number(pm.group(1))
        if p:
            out["unit_price"] = p
            out["currency"] = _normalize_currency(pm.group(2), "CNY")
    else:
        pm2 = re.search(r'(?:цена|price)\s*[:=]?\s*(\d{1,7}(?:[.,]\d{1,2})?)', t, re.IGNORECASE)
        if pm2:
            p = _normalize_number(pm2.group(1))
            if p:
                out["unit_price"] = p

    # Количество
    qm = re.search(r'(\d{1,7})\s*(?:шт\.?|pcs|pc|ед\.?|pieces|sets)', low)
    if not qm:
        qm = re.search(r'(?:кол-?во|qty|тираж|партия)\s*[:=]?\s*(\d{1,7})', low)
    if qm:
        q = int(qm.group(1))
        if q >= 1:
            out["qty"] = q

    # Вес 1 шт.
    wm = re.search(r'(?:вес|weight)\s*[:=]?\s*(\d{1,5}(?:[.,]\d{1,3})?)\s*(кг|kg|г|гр|g)?', low)
    if wm:
        wv = _normalize_number(wm.group(1))
        if wv:
            unit = (wm.group(2) or "kg").lower()
            out["unit_weight_kg"] = round(wv / 1000.0 if unit in ("г", "гр", "g") else wv, 3)

    # Пошлина
    dm = re.search(r'(?:пошлин\w*|duty)\s*[:=]?\s*(\d{1,2}(?:[.,]\d{1,2})?)\s*%?', low)
    if dm:
        dv = _normalize_number(dm.group(1))
        if dv is not None and 0 <= dv <= 60:
            out["duty_pct"] = dv

    # Налоговый режим
    if any(w in low for w in ("без ндс", "усн", "usn", "упрощен")):
        out["tax_mode"] = "usn_exempt"
    elif any(w in low for w in ("осн", "osno", "ндс 22", "с вычетом")):
        out["tax_mode"] = "osno22"

    # Честный ЗНАК явно
    if "без чз" in low or "без маркир" in low:
        out["requires_cz"] = False
    elif "чз" in low or "честный знак" in low or "маркир" in low:
        out["requires_cz"] = True

    # Радиоэлектроника явно
    if "не рэ" in low:
        out["is_radioelectronics"] = False
    elif "радиоэлектр" in low or " рэ" in f" {low}":
        out["is_radioelectronics"] = True

    # Если пользователь вписал название товара (кириллица/латиница без служебных ключей)
    cleaned = re.sub(
        r'(?:цена|price|стоим\w*|кол-?во|qty|тираж|партия|вес|weight|пошлин\w*|duty)\s*[:=]?\s*\d[\d.,]*\s*(?:cny|rmb|¥|￥|юан\w*|usd|\$|eur|€|rub|₽|руб\.?|шт\.?|pcs|кг|kg|г|гр|g|%)?',
        "",
        t,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r'\d[\d.,]*\s*(?:шт\.?|pcs|cny|rmb|usd|eur|rub|кг|kg|г|гр|g|%)', "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\b(?:без ндс|усн|осн|ндс 22|без чз|честный знак|чз)\b', "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[,;:\s]+", " ", cleaned).strip()
    if len(cleaned) >= 4:
        out["title_hint"] = cleaned[:140]

    return out
