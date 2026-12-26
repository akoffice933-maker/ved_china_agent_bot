"""Извлечение параметров товара из фото/скриншота карточки (1688, Taobao, Alibaba, прайс-лист).

Поддерживает:
1. Любую OpenAI-совместимую Vision LLM (OpenAI gpt-4o-mini, Qwen-VL / DashScope, OpenRouter,
   Gemini-compat, локальная Ollama qwen2.5vl / llama3.2-vision) через base64 image_url.
2. Опциональный локальный OCR-фолбэк (`pytesseract` + `Pillow`), если Vision API не настроен.
3. 5-уровневый JSON-парсер деградации (паттерн из GitHub: 77hu/scapy_1688) — устойчив к markdown,
   комментариям и частичным ответам моделей.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import re
from typing import Any

import httpx

from core.product_parser import (
    MarketplaceCode,
    ProductInfo,
    _extract_dimensions,
    _extract_moq,
    _extract_price_from_text,
    _extract_weight_kg,
    _normalize_currency,
    _normalize_number,
    classify_product,
)

logger = logging.getLogger(__name__)

VISION_SYSTEM_PROMPT = (
    "Ты экстрактор данных с карточек товаров (1688, Taobao, Alibaba, Made-in-China, инвойсов и прайсов). "
    "Верни СТРОГО валидный JSON-объект без пояснений со следующими полями:\n"
    "{\n"
    '  "title": "оригинальное название товара",\n'
    '  "title_ru": "краткое название на русском (3-8 слов)",\n'
    '  "marketplace": "1688 | alibaba | taobao | tmall | made_in_china | aliexpress | generic",\n'
    '  "unit_price": 0.0,\n'
    '  "currency": "CNY | USD | EUR | RUB",\n'
    '  "price_tiers": [{"beginAmount": 1, "price": 0.0}],\n'
    '  "moq": 1,\n'
    '  "unit_weight_kg": null,\n'
    '  "dimensions_cm": "",\n'
    '  "has_battery_or_liquid": false,\n'
    '  "notes": "важные детали упаковки/напряжения/MOQ"\n'
    "}\n"
    "Правила: не выдумывай вес или цену — ставь null, если не видно на изображении. "
    "Для ¥ / 元 / RMB ставь currency='CNY', для $ ставь 'USD', для € ставь 'EUR', для ₽ ставь 'RUB'."
)

_MP_LABELS: dict[str, str] = {
    "1688": "1688.com (внутр. опт КНР)",
    "alibaba": "Alibaba.com (экспорт B2B)",
    "taobao": "Taobao (КНР)",
    "tmall": "Tmall (КНР)",
    "made_in_china": "Made-in-China (экспорт B2B)",
    "aliexpress": "AliExpress",
    "generic": "Скриншот / фото товара",
}


def parse_llm_json_5layer(raw_text: str) -> dict[str, Any]:
    """5-уровневый устойчивый парсер JSON из ответа Vision LLM (паттерн 77hu/scapy_1688)."""
    txt = (raw_text or "").strip()
    if not txt:
        return {}

    # Layer 1: прямой JSON
    try:
        obj = json.loads(txt)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    # Layer 2: вырезаем ```json ... ``` блок
    fm = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, re.DOTALL | re.IGNORECASE)
    if fm:
        try:
            obj = json.loads(fm.group(1))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass

    # Layer 3: самый внешний { ... }
    start, end = txt.find("{"), txt.rfind("}")
    if start != -1 and end > start:
        chunk = txt[start : end + 1]
        try:
            obj = json.loads(chunk)
            if isinstance(obj, dict):
                return obj
        except Exception:
            # Layer 4: чиним частые опечатки (хвостовые запятые, одинарные кавычки, True/False/None)
            cleaned = re.sub(r",\s*([}\]])", r"\1", chunk)
            cleaned = cleaned.replace("True", "true").replace("False", "false").replace("None", "null")
            if '"' not in cleaned and "'" in cleaned:
                cleaned = cleaned.replace("'", '"')
            try:
                obj = json.loads(cleaned)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass

    # Layer 5: regex-деградация ключевых полей
    out: dict[str, Any] = {}
    for key in ("title", "title_ru", "currency", "marketplace", "dimensions_cm", "notes"):
        m = re.search(rf'["\']?{key}["\']?\s*[:=]\s*["\']([^"\'\n]+)["\']', txt, re.IGNORECASE)
        if m:
            out[key] = m.group(1).strip()
    for nkey in ("unit_price", "unit_weight_kg"):
        m = re.search(rf'["\']?{nkey}["\']?\s*[:=]\s*(\d+(?:[.,]\d+)?)', txt, re.IGNORECASE)
        if m:
            v = _normalize_number(m.group(1))
            if v is not None:
                out[nkey] = v
    mm = re.search(r'["\']?moq["\']?\s*[:=]\s*(\d+)', txt, re.IGNORECASE)
    if mm:
        out["moq"] = int(mm.group(1))
    if re.search(r'["\']?has_battery_or_liquid["\']?\s*[:=]\s*true', txt, re.IGNORECASE):
        out["has_battery_or_liquid"] = True
    return out


def build_product_from_vision_data(
    data: dict[str, Any],
    *,
    engine: str = "vision_llm",
    caption_hint: str = "",
    source_ref: str = "telegram_photo",
) -> ProductInfo:
    """Собирает нормализованный ProductInfo из JSON Vision-модели или OCR-текста."""
    title_ru = str(data.get("title_ru") or "").strip()
    title_orig = str(data.get("title") or "").strip()
    title = title_ru if (title_ru and title_orig and title_ru != title_orig) else (title_ru or title_orig or caption_hint[:100])
    if title_ru and title_orig and title_ru.lower() != title_orig.lower():
        title = f"{title_ru} ({title_orig[:70]})"

    mp_raw = str(data.get("marketplace") or "generic").lower().strip().replace("-", "_")
    if mp_raw not in _MP_LABELS:
        mp_raw = "generic"
    mp: MarketplaceCode = mp_raw  # type: ignore[assignment]
    mp_label = _MP_LABELS[mp_raw]

    unit_price = None
    if data.get("unit_price") is not None:
        unit_price = _normalize_number(str(data["unit_price"]))

    default_cur = "USD" if mp in ("alibaba", "made_in_china") else "CNY"
    currency = _normalize_currency(str(data.get("currency") or ""), default_cur)

    tiers_clean: list[dict] = []
    raw_tiers = data.get("price_tiers")
    if isinstance(raw_tiers, list):
        for t in raw_tiers:
            if not isinstance(t, dict):
                continue
            bp = _normalize_number(str(t.get("price", "")))
            ba = t.get("beginAmount") or t.get("min_qty") or 1
            try:
                ba_i = int(float(str(ba)))
            except ValueError:
                ba_i = 1
            if bp and ba_i >= 1:
                tiers_clean.append({"beginAmount": ba_i, "price": bp})
    if unit_price is None and tiers_clean:
        unit_price = min(t["price"] for t in tiers_clean)

    moq = None
    if data.get("moq"):
        try:
            mv = int(float(str(data["moq"])))
            if 1 <= mv <= 100_000:
                moq = mv
        except ValueError:
            pass

    weight_kg = None
    if data.get("unit_weight_kg") is not None:
        wv = _normalize_number(str(data["unit_weight_kg"]))
        if wv and 0.005 <= wv <= 25_000:
            weight_kg = round(wv, 3)

    dims_raw = str(data.get("dimensions_cm") or "").strip()
    dims_str, vol_m3 = _extract_dimensions(dims_raw) if dims_raw else ("", None)
    if not dims_str and dims_raw:
        dims_str = dims_raw[:40]

    notes = str(data.get("notes") or "").strip()
    combined_text = f"{title_orig} {title_ru} {notes} {caption_hint}"
    cat, dg_kw, sanct = classify_product(combined_text)
    has_dg = bool(data.get("has_battery_or_liquid")) or dg_kw

    missing: list[str] = []
    if not title:
        missing.append("title")
    if unit_price is None:
        missing.append("unit_price")
    if weight_kg is None:
        missing.append("unit_weight_kg")

    status = "ok" if not missing else ("partial" if (title or unit_price is not None) else "error")
    note = (
        f"Параметры распознаны с изображения (движок: {engine})."
        if status == "ok"
        else f"Изображение распознано частично ({engine}): проверьте {', '.join(missing)}."
    )

    price_range_text = ""
    if tiers_clean:
        p_min = min(t["price"] for t in tiers_clean)
        p_max = max(t["price"] for t in tiers_clean)
        price_range_text = f"{p_min:g}–{p_max:g} {currency}" if p_max > p_min else f"{p_min:g} {currency}"
    elif unit_price is not None:
        price_range_text = f"{unit_price:g} {currency}"

    return ProductInfo(
        url=source_ref,
        marketplace=mp,
        marketplace_label=mp_label,
        fetch_status=status,  # type: ignore[arg-type]
        fetch_note=note,
        title=title[:180],
        description=notes[:400],
        unit_price=unit_price,
        currency=currency,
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
        has_dg_risk=has_dg,
        has_sanction_risk=sanct,
        missing_fields=missing,
        used_default_weight=weight_kg is None,
        used_default_volume=vol_m3 is None,
        fetch_engine=engine,
        price_tiers=tiers_clean,
    )


def _try_local_ocr(image_bytes: bytes) -> str | None:
    """Опциональный локальный OCR-фолбэк (pytesseract + Pillow), если Vision LLM не настроен."""
    try:
        from PIL import Image  # type: ignore
        import pytesseract  # type: ignore
    except ImportError:
        return None
    try:
        img = Image.open(io.BytesIO(image_bytes))
        # Пробуем eng+rus+chi_sim если языковые пакеты установлены, иначе дефолтный lang
        for lang in ("chi_sim+eng+rus", "eng+rus", "eng"):
            try:
                text = pytesseract.image_to_string(img, lang=lang)
                if text and text.strip():
                    return text.strip()
            except Exception:
                continue
    except Exception as exc:
        logger.debug("Local OCR failed: %s", exc)
    return None


def _parse_ocr_text_to_dict(ocr_text: str) -> dict[str, Any]:
    price, cur, _ = _extract_price_from_text(ocr_text, "CNY")
    weight = _extract_weight_kg(ocr_text)
    dims, _ = _extract_dimensions(ocr_text)
    moq = _extract_moq(ocr_text)
    lines = [ln.strip() for ln in ocr_text.splitlines() if len(ln.strip()) >= 5]
    title = lines[0][:120] if lines else ""
    mp = "1688" if "1688" in ocr_text.lower() else ("alibaba" if "alibaba" in ocr_text.lower() else "generic")
    return {
        "title": title,
        "marketplace": mp,
        "unit_price": price,
        "currency": cur,
        "moq": moq,
        "unit_weight_kg": weight,
        "dimensions_cm": dims,
        "notes": ocr_text[:300],
    }


async def extract_product_from_image(
    image_bytes: bytes,
    *,
    mime_type: str = "image/jpeg",
    caption_hint: str = "",
    base_url: str = "",
    api_key: str = "",
    model: str = "",
    timeout_sec: float = 35.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ProductInfo:
    """Распознаёт товар с фото/скриншота через OpenAI-compat Vision LLM либо локальный OCR."""
    if not image_bytes:
        return build_product_from_vision_data({}, engine="empty_image", caption_hint=caption_hint)

    vision_ready = bool(
        base_url and model and (
            api_key or "localhost" in base_url or "127.0.0.1" in base_url or "ollama" in base_url
        )
    )

    if vision_ready:
        b64 = base64.b64encode(image_bytes).decode("ascii")
        user_text = (
            "Извлеки параметры товара с этого скриншота/фото для расчёта импорта Китай → Россия."
            + (f"\nКомментарий пользователя: {caption_hint}" if caption_hint else "")
        )
        payload = {
            "model": model,
            "temperature": 0.0,
            "max_tokens": 700,
            "messages": [
                {"role": "system", "content": VISION_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_text},
                        {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}},
                    ],
                },
            ],
        }
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        endpoint = f"{base_url.rstrip('/')}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=timeout_sec, transport=transport) as client:
                r = await client.post(endpoint, headers=headers, json=payload)
                r.raise_for_status()
                body = r.json()
                content = body["choices"][0]["message"]["content"]
                if isinstance(content, list):
                    content = "\n".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
                parsed = parse_llm_json_5layer(str(content))
                if parsed:
                    return build_product_from_vision_data(
                        parsed, engine=f"vision:{model}", caption_hint=caption_hint
                    )
        except Exception as exc:
            logger.warning("Vision LLM extraction failed (%s): %s", model, exc)

    # Локальный OCR-фолбэк (если установлен pytesseract)
    ocr_text = _try_local_ocr(image_bytes)
    if ocr_text:
        return build_product_from_vision_data(
            _parse_ocr_text_to_dict(ocr_text), engine="local_ocr", caption_hint=caption_hint
        )

    # Честный graceful fallback: просим уточнить параметры одним сообщением
    info = build_product_from_vision_data({}, engine="vision_not_configured", caption_hint=caption_hint)
    info.fetch_status = "blocked"
    info.fetch_note = (
        "Vision-модель не подключена (задайте LLM_BASE_URL / LLM_API_KEY / VISION_MODEL в .env "
        "либо установите pytesseract для локального OCR). "
        "Нажмите «Уточнить цену / кол-во / вес» и отправьте параметры одним сообщением."
    )
    return info
