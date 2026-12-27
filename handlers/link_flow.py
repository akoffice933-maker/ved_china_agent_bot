"""Сценарий «Расчёт полной цены по ссылке на товар + схема действий 2026»."""
from __future__ import annotations

import html as html_lib
import logging
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from config import settings
from core.calculator import fmt_pct, fmt_rub
from core.cbr_rates import fetch_cbr_rates
from core.documents import generate_product_scheme_docx
from core.link_scheme import LinkSchemeResult, build_product_scheme
from core.logistics import ROUTE_META
from core.product_parser import (
    ProductInfo,
    extract_first_url,
    fetch_and_parse_product,
    parse_manual_overrides,
)
from core.storage import Storage
from core.vision_extractor import extract_product_from_image
from keyboards.menus import BTN_LINK, cancel_kb, link_result_kb

logger = logging.getLogger(__name__)
router = Router()


class LinkFSM(StatesGroup):
    waiting_url = State()
    waiting_refine = State()
    waiting_lead_contact = State()


def _serialize_product(p: ProductInfo) -> dict[str, Any]:
    return p.to_dict()


def _deserialize_product(d: dict[str, Any]) -> ProductInfo:
    return ProductInfo(**d)


def _split_scheme_messages(res: LinkSchemeResult) -> tuple[str, str]:
    """Два чистых HTML-сообщения без риска превысить лимит Telegram 4096 символов."""
    p = res.product
    title = html_lib.escape(p.title or "Товар по ссылке (название не считано)")
    status_badge = {
        "ok": "✅ карточка считана автоматически",
        "partial": "⚠️ считано частично (типовые ориентиры)",
        "blocked": "🛡 капча площадки (использованы ориентиры)",
        "error": "⚠️ сайт не открылся (использованы ориентиры)",
        "manual": "✏️ уточнено вручную",
    }.get(p.fetch_status, "")
    tax_label = "ОСНО 22% (с вычетом)" if res.tax_mode in ("osno22", "osno10", "art150") else "УСН (без вычета ввозного НДС)"
    by_code = {r.route: r for r in res.routes}
    best = by_code[res.recommended_route]

    part1 = [
        f"🔗 <b>Расчёт по ссылке — {html_lib.escape(p.marketplace_label)}</b>",
        f"<i>{status_badge} · движок: {html_lib.escape(p.fetch_engine)}</i>",
        f"<b>{title}</b>",
        f"Категория: {html_lib.escape(p.category_label)}",
        (
            f"Партия: <b>{res.qty:,} шт.</b> × {res.unit_price:g} {res.currency} = "
            f"<b>{fmt_rub(res.goods_rub)}</b> ({res.amount_cny:,.0f} CNY)\n"
            f"Вес / объём: <b>{res.total_weight_kg:,.1f} кг</b> ({res.unit_weight_kg:g} кг/шт.) · {res.total_volume_m3:.2f} м³\n"
            f"Режим: <b>{tax_label}</b> · пошлина {res.duty_pct:g}% · сбор ПП № 1638: <b>{fmt_rub(best.customs_fee_rub)}</b>"
        ).replace(",", " "),
        "",
        "<b>5 официальных маршрутов (полная цена в РФ):</b>",
    ]
    for r in res.routes:
        star = "⭐ " if r.route == res.recommended_route else "• "
        part1.append(
            f"{star}<b>{ROUTE_META[r.route]['short']}</b> ({r.days_range}):\n"
            f"   <code>{fmt_rub(r.net_landed_cost_rub)}</code> · <b>{fmt_rub(r.cost_per_unit_rub)}/шт.</b> (+{fmt_pct(r.overhead_pct_of_goods, 1)})"
        )
    part1.extend([
        "",
        f"🏆 <b>Рекомендуем: {ROUTE_META[best.route]['short']}</b>\n{html_lib.escape(res.recommendation_reason)}",
    ])
    if res.warnings:
        part1.append("")
        part1.extend(res.warnings)

    part2 = ["🧭 <b>Пошаговая схема действий для этой партии:</b>", ""]
    part2.extend(res.action_steps)
    part2.append(
        f"\n<i>Курсы ЦБ: CNY {res.cny_rate:.4f} / USD {res.usd_rate:.4f} · КС {res.key_rate_pct:.2f}%. "
        "Можно просто написать уточнение через кнопку ниже (например: <code>цена 38 cny, 500 шт, вес 0.4 кг</code>).</i>"
    )
    return "\n".join(part1), "\n".join(part2)


async def _run_and_reply(
    message: Message,
    state: FSMContext,
    storage: Storage,
    product: ProductInfo,
    *,
    overrides: dict[str, Any] | None = None,
    user_id: int | None = None,
) -> None:
    ov = overrides or {}
    rates = await fetch_cbr_rates()
    scheme = build_product_scheme(
        product,
        cny_rate=rates.cny,
        usd_rate=rates.usd,
        eur_rate=rates.eur,
        key_rate_pct=rates.key_rate,
        tax_mode=ov.get("tax_mode", "osno22"),
        qty=ov.get("qty"),
        unit_price=ov.get("unit_price"),
        currency=ov.get("currency"),
        unit_weight_kg=ov.get("unit_weight_kg"),
        duty_pct=ov.get("duty_pct"),
        requires_cz=ov.get("requires_cz"),
        is_radioelectronics=ov.get("is_radioelectronics"),
        agent_fee_pct=settings.default_agent_fee_pct,
        fx_spread_pct=settings.default_fx_spread_pct,
        title_hint=ov.get("title_hint"),
        tnved_db_path=settings.tnved_db_path,
    )
    await state.update_data(
        last_calc_source="link",
        last_link_product=_serialize_product(scheme.product),
        last_link_overrides={
            "tax_mode": scheme.tax_mode,
            "qty": scheme.qty,
            "unit_price": scheme.unit_price,
            "currency": scheme.currency,
            "unit_weight_kg": scheme.unit_weight_kg,
            "duty_pct": scheme.duty_pct,
            "requires_cz": scheme.requires_cz,
            "is_radioelectronics": scheme.is_radioelectronics,
        },
        last_quote_summary=f"Товар по ссылке: {scheme.product.title[:50]} ({scheme.qty} шт.)",
        last_amount=round(scheme.unit_price * scheme.qty, 2),
        last_currency=scheme.currency,
        last_tax_mode=scheme.tax_mode,
    )
    effective_uid = user_id if user_id is not None else (message.from_user.id if message.from_user else 0)
    storage.log_calc(
        effective_uid,
        "product_link",
        {
            "url": product.url,
            "marketplace": product.marketplace,
            "status": product.fetch_status,
            "qty": scheme.qty,
            "unit_price": scheme.unit_price,
            "currency": scheme.currency,
            "recommended_route": scheme.recommended_route,
            "tax_mode": scheme.tax_mode,
        },
    )
    m1, m2 = _split_scheme_messages(scheme)
    await message.answer(m1, parse_mode="HTML", disable_web_page_preview=True)
    await message.answer(
        m2,
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=link_result_kb(scheme.tax_mode),
    )


@router.message(Command("link"))
@router.message(F.text == BTN_LINK)
async def ask_product_link(message: Message, state: FSMContext) -> None:
    await state.set_state(LinkFSM.waiting_url)
    await message.answer(
        "🔗 <b>Расчёт полной цены по ссылке или скриншоту товара</b>\n\n"
        "• Пришлите <b>ссылку</b> с Alibaba, 1688, Made-in-China, Taobao, Tmall, AliExpress или сайта поставщика.\n"
        "• Или просто отправьте <b>фото / скриншот карточки 1688/Taobao</b> (если площадка закрыта капчей!) — "
        "можно сразу с подписью: <code>500 шт, вес 0.4 кг, усн</code>.\n\n"
        "Бот считает товар, рассчитает <b>все 5 официальных маршрутов</b> "
        "(Море+ЖД, Прямое ЖД, Авто РФ, Авто ЕАЭС+СПОТ, Авиа), налоги 2026 г. (НДС 22%, ПП № 1638, «Честный ЗНАК» 0,61 ₽) "
        "и даст <b>пошаговую схему действий</b>.",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )


async def _handle_image_bytes(
    message: Message,
    state: FSMContext,
    storage: Storage,
    image_bytes: bytes,
    mime_type: str,
) -> None:
    caption = (message.caption or "").strip()
    wait_msg = await message.answer("🖼 Распознаю карточку товара по изображению и считаю 5 маршрутов…")
    product = await extract_product_from_image(
        image_bytes,
        mime_type=mime_type,
        caption_hint=caption,
        base_url=settings.effective_vision_base_url,
        api_key=settings.effective_vision_api_key,
        model=settings.effective_vision_model,
    )
    inline_ov = parse_manual_overrides(caption) if caption else {}
    if product.title and "title_hint" in inline_ov:
        inline_ov.pop("title_hint", None)
    try:
        await wait_msg.delete()
    except Exception:
        pass
    await state.set_state(None)
    await _run_and_reply(message, state, storage, product, overrides=inline_ov)


@router.message(F.photo)
async def handle_product_photo(message: Message, state: FSMContext, storage: Storage) -> None:
    photo = message.photo[-1]
    buf = await message.bot.download(photo)
    img_bytes = buf.read() if buf else b""
    await _handle_image_bytes(message, state, storage, img_bytes, "image/jpeg")


@router.message(F.document & F.document.mime_type.startswith("image/"))
async def handle_product_image_doc(message: Message, state: FSMContext, storage: Storage) -> None:
    doc = message.document
    if not doc or (doc.file_size and doc.file_size > 10 * 1024 * 1024):
        await message.answer("Изображение слишком большое (макс. 10 МБ). Пришлите скриншот как фото.")
        return
    buf = await message.bot.download(doc)
    img_bytes = buf.read() if buf else b""
    await _handle_image_bytes(message, state, storage, img_bytes, doc.mime_type or "image/png")


@router.message(LinkFSM.waiting_url)
async def handle_url_state(message: Message, state: FSMContext, storage: Storage) -> None:
    await _process_message_with_url(message, state, storage)


@router.message(F.text.regexp(r"https?://\S+"))
async def handle_pasted_url_anywhere(message: Message, state: FSMContext, storage: Storage) -> None:
    await _process_message_with_url(message, state, storage)


async def _process_message_with_url(message: Message, state: FSMContext, storage: Storage) -> None:
    text = message.text or ""
    url = extract_first_url(text)
    if not url:
        await message.answer("Не увидел ссылку <code>http(s)://...</code>. Пришлите ссылку на карточку товара или /cancel.", parse_mode="HTML")
        return

    wait_msg = await message.answer("🔎 Читаю карточку товара и считаю 5 маршрутов доставки…")
    product = await fetch_and_parse_product(
        url,
        timeout_sec=settings.link_fetch_timeout_sec,
        crawl4ai_url=settings.crawl4ai_url,
        crawl4ai_token=settings.crawl4ai_token,
        apify_token=settings.apify_token,
        apify_1688_actor=settings.apify_1688_actor,
        scraper_api_url=settings.scraper_api_url,
        scraper_api_key=settings.scraper_api_key,
    )
    # Если пользователь сразу дописал "500 шт, 35 cny, вес 0.4 кг" рядом со ссылкой — применяем мгновенно!
    tail = text.replace(url, " ").strip()
    inline_ov = parse_manual_overrides(tail) if tail else {}
    if inline_ov:
        inline_ov.pop("title_hint", None) if product.title else None
    try:
        await wait_msg.delete()
    except Exception:
        pass
    await state.set_state(None)
    await _run_and_reply(message, state, storage, product, overrides=inline_ov)


@router.callback_query(F.data == "lnk:toggle_tax")
async def cb_toggle_tax(cb: CallbackQuery, state: FSMContext, storage: Storage) -> None:
    await cb.answer("Пересчитываю режим НДС…")
    data = await state.get_data()
    if not data.get("last_link_product"):
        await cb.message.answer("Сначала пришлите ссылку на товар (/link).")
        return
    product = _deserialize_product(data["last_link_product"])
    ov = dict(data.get("last_link_overrides") or {})
    ov["tax_mode"] = "usn_exempt" if ov.get("tax_mode", "osno22") in ("osno22", "osno10", "art150") else "osno22"
    await _run_and_reply(cb.message, state, storage, product, overrides=ov, user_id=cb.from_user.id)


@router.callback_query(F.data == "lnk:refine")
async def cb_refine_params(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await state.set_state(LinkFSM.waiting_refine)
    await cb.message.answer(
        "✏️ Пришлите уточнения одним сообщением (только те поля, которые нужно изменить):\n"
        "• <code>цена 38 cny, 500 шт, вес 0.4 кг</code>\n"
        "• <code>цена 12.5 usd, 200 шт, пошлина 5%, усн</code>\n"
        "• <code>1000 шт, без чз, TWS наушники</code>",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )


@router.message(LinkFSM.waiting_refine)
async def handle_refine_message(message: Message, state: FSMContext, storage: Storage) -> None:
    data = await state.get_data()
    if not data.get("last_link_product"):
        await state.set_state(None)
        await message.answer("Нет сохранённого товара. Пришлите ссылку (/link).")
        return
    product = _deserialize_product(data["last_link_product"])
    product.fetch_status = "manual"
    ov = dict(data.get("last_link_overrides") or {})
    parsed = parse_manual_overrides(message.text or "")
    if not parsed:
        await message.answer(
            "Не распознал параметры. Пример: <code>цена 38 cny, 500 шт, вес 0.4 кг</code> или /cancel.",
            parse_mode="HTML",
        )
        return
    ov.update(parsed)
    await state.set_state(None)
    await _run_and_reply(message, state, storage, product, overrides=ov)


@router.callback_query(F.data == "lnk:docx")
async def cb_export_docx(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer("Формирую КП и схему (.docx)…")
    data = await state.get_data()
    if not data.get("last_link_product"):
        await cb.message.answer("Сначала пришлите ссылку на товар (/link).")
        return
    product = _deserialize_product(data["last_link_product"])
    ov = dict(data.get("last_link_overrides") or {})
    rates = await fetch_cbr_rates()
    scheme = build_product_scheme(
        product,
        cny_rate=rates.cny,
        usd_rate=rates.usd,
        eur_rate=rates.eur,
        key_rate_pct=rates.key_rate,
        **ov,
        agent_fee_pct=settings.default_agent_fee_pct,
        fx_spread_pct=settings.default_fx_spread_pct,
        tnved_db_path=settings.tnved_db_path,
    )
    client_name = cb.from_user.full_name or "Уважаемый клиент"
    docx_bytes = generate_product_scheme_docx(scheme, client_name=client_name)
    fname = f"KP_shema_{product.marketplace}_{scheme.qty}pcs.docx"
    await cb.message.answer_document(
        BufferedInputFile(docx_bytes, filename=fname),
        caption=f"📄 Готово! КП + схема поставки (5 маршрутов, {ROUTE_META[scheme.recommended_route]['short']}).",
    )


@router.callback_query(F.data == "lnk:lead")
async def cb_link_lead(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await state.set_state(LinkFSM.waiting_lead_contact)
    await cb.message.answer(
        "📞 Оставьте ваш телефон, Telegram или email — менеджер пересчитает точную ставку перевозчика и проверит код ТН ВЭД по вашей ссылке:",
        reply_markup=cancel_kb(),
    )


@router.message(LinkFSM.waiting_lead_contact)
async def handle_link_lead_contact(message: Message, state: FSMContext, storage: Storage) -> None:
    contact = (message.text or "").strip()
    if len(contact) < 3:
        await message.answer("Укажите корректный контакт (телефон / @username / email) или /cancel.")
        return
    data = await state.get_data()
    prod = data.get("last_link_product") or {}
    ov = data.get("last_link_overrides") or {}
    amount = (float(ov["unit_price"]) * int(ov["qty"])) if (ov.get("unit_price") and ov.get("qty")) else None
    lead_id = storage.add_lead(
        tg_user_id=message.from_user.id if message.from_user else 0,
        tg_username=(message.from_user.username or "") if message.from_user else "",
        contact=contact,
        company_name="",
        amount=amount,
        currency=str(ov.get("currency", "CNY")),
        tax_mode=str(ov.get("tax_mode", "osno22")),
        channel="link_calc",
        comment=f"URL: {prod.get('url', '')} | Товар: {prod.get('title', '')[:80]} | {ov.get('qty', '')} шт.",
        utm_source=str(data.get("utm_source") or ""),
        utm_campaign=str(data.get("utm_campaign") or ""),
    )
    await state.set_state(None)
    await message.answer(f"✅ Заявка #{lead_id} принята! Ссылка и расчёт приложены — менеджер свяжется с вами.")

    # Уведомление администраторам (с обязательным HTML-экранированием)
    admin_msg = (
        f"🔥 <b>Заявка со ссылки #{lead_id}</b>\n"
        f"От: {html_lib.escape((message.from_user.full_name or '—') if message.from_user else '—')} "
        f"(@{html_lib.escape((message.from_user.username or '—') if message.from_user else '—')})\n"
        f"Контакт: {html_lib.escape(contact)}\n"
        f"Товар: {html_lib.escape(str(prod.get('title', '—'))[:120])}\n"
        f"Ссылка: {html_lib.escape(str(prod.get('url', '—'))[:200])}\n"
        f"Партия: {html_lib.escape(str(ov.get('qty', '—')))} шт. · {html_lib.escape(str(ov.get('tax_mode', 'osno22')))}"
    )
    targets: list[int | str] = list(settings.admin_user_ids)
    if settings.admin_chat_id:
        targets.append(settings.admin_chat_id)
    from keyboards.menus import admin_lead_alert_kb
    for target in targets:
        try:
            await message.bot.send_message(
                target,
                admin_msg,
                parse_mode="HTML",
                reply_markup=admin_lead_alert_kb(lead_id),
            )
        except Exception as exc:
            logger.warning("Failed to notify admin %s about link lead #%s: %s", target, lead_id, exc)
