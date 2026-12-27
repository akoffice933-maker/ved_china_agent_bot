"""Telegram-хендлер `/compare`: поиск лучшей цены в РФ (WB + Ozon + ЯМ) и фабрик на 1688."""
from __future__ import annotations

import html

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from config import settings
from core.cbr_rates import fetch_cbr_rates
from core.price_compare_rf import compare_rf_marketplaces
from core.sourcing_1688_compare import compare_1688_sourcing, extract_1688_offer_id
from keyboards.menus import BTN_COMPARE, MAIN_MENU_BUTTONS

router = Router(name="price_compare_flow")


class CompareFSM(StatesGroup):
    waiting_query = State()


def _format_rf_report(report: dict) -> str:
    q = html.escape(str(report.get("query") or ""))
    st = report.get("stats") or {}
    links = report.get("search_links") or {}
    best = report.get("best_deal")

    lines = [f"🔍 <b>Сравнение цен в РФ (WB + Ozon + ЯМ):</b> <code>{q}</code>\n"]
    if st.get("count", 0) > 0:
        lines.append(
            f"📊 Найдено предложений: <b>{report['total_offers']}</b> (без выбросов: {report['clean_offers']})\n"
            f"• Минимум: <b>{st['min']:,.0f} ₽</b> · P25: {st['p25']:,.0f} ₽\n"
            f"• <b>Медиана рынка: {st['median']:,.0f} ₽</b> (усечённая: {st['trimmed_median']:,.0f} ₽)\n"
            f"• P75: {st['p75']:,.0f} ₽ · Максимум: {st['max']:,.0f} ₽\n"
        )
        if best:
            lines.append(
                f"👑 <b>Лучшая цена:</b> {best['price_rub']:,.0f} ₽ ({best['marketplace'].upper()}) — "
                f"<a href=\"{html.escape(best.get('url') or '#')}\">{html.escape(best['title'][:70])}</a>\n"
            )
    else:
        lines.append(
            "⚠️ Публичные API WB/Ozon ограничили запрос с текущего IP (нужен <code>MARKET_PROXY</code> "
            "или Patchright VPS). Откройте выдачу в 1 клик или проверьте на веб-панели:\n"
        )

    lines.append(
        f"🔗 <a href=\"{html.escape(links.get('wb', ''))}\">Wildberries</a> · "
        f"<a href=\"{html.escape(links.get('ozon', ''))}\">Ozon</a> · "
        f"<a href=\"{html.escape(links.get('ym', ''))}\">Яндекс Маркет</a>"
    )
    return "\n".join(lines)


def _compare_kb(recommended_price: float) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if recommended_price > 0:
        p_int = int(round(recommended_price))
        rows.append([
            InlineKeyboardButton(
                text=f"📈 Подставить {p_int:,} ₽ в Юнит-экономику WB/Ozon",
                callback_data=f"cmp:apply_unit:{p_int}",
            )
        ])
    rows.append([InlineKeyboardButton(text="🔎 Новый запрос / ссылка 1688", callback_data="cmp:open")])
    rows.append([InlineKeyboardButton(text="📊 Открыть Юнит-экономику", callback_data="ue:open")])
    if settings.public_base_url:
        rows.append([
            InlineKeyboardButton(
                text="🌐 Поиск цен в Mini App (WB/Ozon + 1688)",
                web_app=WebAppInfo(url=f"{settings.public_base_url.rstrip('/')}/?tab=compare"),
            )
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _run_compare_query(msg: Message, state: FSMContext, raw_query: str) -> None:
    q = raw_query.strip()
    if not q:
        await msg.answer("Пришлите название товара (например, <code>вешалки пластиковые 10 шт</code>) или ссылку на <b>1688</b>.")
        return

    offer_id = extract_1688_offer_id(q)
    if offer_id or "1688.com" in q.lower():
        rates = await fetch_cbr_rates()
        s1688 = await compare_1688_sourcing(
            source_url=q,
            base_qty=500,
            cny_rate=rates.cny,
            usd_rate=rates.usd,
        )
        neg = s1688.get("negotiation_script") or {}
        best_f = s1688.get("best_factory")
        parts = [
            f"🇨🇳 <b>Анализ поставщика 1688</b> (<code>#{html.escape(offer_id or 'offer')}</code>)",
            f"Товар: <b>{html.escape(str(s1688.get('title') or ''))}</b>",
        ]
        if best_f:
            parts.append(
                f"• Лучшая цена на 1688: <b>¥{best_f['normalized_price_cny']}</b> "
                f"(~{best_f['normalized_price_rub']:,.0f} ₽) · MOQ {best_f['moq']} шт."
            )
        if s1688.get("savings_batch_rub", 0) > 0:
            parts.append(
                f"💰 Потенциальная экономия на 500 шт.: <b>{s1688['savings_batch_rub']:,.0f} ₽</b> ({s1688['savings_pct']}%)"
            )
        if neg.get("zh"):
            parts.append(f"\n💬 <b>Готовый скрипт торга на китайском (AliWangWang / WeChat):</b>\n<pre>{html.escape(neg['zh'])}</pre>")
        await msg.answer("\n".join(parts), parse_mode="HTML", reply_markup=_compare_kb(0))
        return

    report = await compare_rf_marketplaces(q)
    rec = float(report.get("recommended_retail_price_rub") or 0.0)
    await state.update_data(last_rf_compare={"query": q, "recommended_price_rub": rec})
    await msg.answer(
        _format_rf_report(report),
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=_compare_kb(rec),
    )


@router.message(Command("compare"))
@router.message(F.text == BTN_COMPARE)
async def cmd_compare(msg: Message, state: FSMContext) -> None:
    text = (msg.text or "").strip()
    if text != BTN_COMPARE:
        parts = text.split(maxsplit=1)
        if len(parts) > 1 and parts[1].strip():
            await _run_compare_query(msg, state, parts[1].strip())
            return
    await state.set_state(CompareFSM.waiting_query)
    kb = None
    if settings.public_base_url:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🌐 Открыть Поиск цен в Mini App (WB/Ozon + 1688)",
                    web_app=WebAppInfo(url=f"{settings.public_base_url.rstrip('/')}/?tab=compare"),
                )
            ]
        ])
    await msg.answer(
        "🔍 <b>Поиск лучшей цены (РФ: WB + Ozon + ЯМ / КНР: 1688)</b>\n\n"
        "Пришлите <b>название товара</b> (узнать минимум и медиану на WB/Ozon) "
        "или <b>ссылку 1688</b> (получить анализ поставщика и скрипт торга на китайском):",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(F.data == "cmp:open")
async def cb_compare_open(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await state.set_state(CompareFSM.waiting_query)
    await cb.message.answer(
        "🔍 Пришлите <b>название товара</b> (сравню цены на WB + Ozon + ЯМ) "
        "или <b>ссылку с 1688</b> (проверю фабрики и дам скрипт торга на китайском):",
        parse_mode="HTML",
    )


@router.message(CompareFSM.waiting_query, ~F.text.in_(MAIN_MENU_BUTTONS))
async def on_compare_query(msg: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await _run_compare_query(msg, state, (msg.text or "").strip())


@router.callback_query(F.data.startswith("cmp:apply_unit:"))
async def cb_apply_compare_price(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer("Подставил медианную цену в Юнит-экономику!")
    try:
        price = float((cb.data or "").split(":")[-1])
    except ValueError:
        price = 0.0
    if price > 0:
        data = await state.get_data()
        saved = dict(data.get("last_unit_econ") or {})
        saved["retail_price_rub"] = price
        await state.update_data(last_unit_econ=saved)
    from handlers.unit_econ_flow import _render_and_send_unit_econ

    await _render_and_send_unit_econ(cb.message, state)
