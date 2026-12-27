import { useState } from 'react'
import {
  AlertTriangle,
  Award,
  Check,
  Copy,
  ExternalLink,
  Factory,
  Loader2,
  Plus,
  Search,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { fetchRfPriceCompare, fetchSourcing1688Compare } from '../lib/api'
import { fmtRub } from '../lib/format'
import { hapticTap } from '../lib/telegram'
import type { RfCompareReport, Sourcing1688Report } from '../types'

interface Props {
  defaultQuery: string
  units: number
  onApplyRetailPrice: (priceRub: number) => void
}

interface ManualSupplierDraft {
  id: string
  supplier_name: string
  url: string
  list_price_cny: string
  verified_quote_cny: string
  moq: string
  match_tier: 'exact' | 'equivalent' | 'excluded'
}

interface ManualRfDraft {
  id: string
  marketplace: 'wb' | 'ozon' | 'ym'
  title: string
  price_rub: string
}

export function PriceIntelligencePanel({ defaultQuery, units, onApplyRetailPrice }: Props) {
  const [mode, setMode] = useState<'rf' | '1688'>('rf')

  // --- RF Price Comparator (WB + Ozon + YM) ---
  const [rfQuery, setRfQuery] = useState<string>(defaultQuery || 'вешалки пластиковые 10 шт')
  const [rfLoading, setRfLoading] = useState<boolean>(false)
  const [rfError, setRfError] = useState<string>('')
  const [rfReport, setRfReport] = useState<RfCompareReport | null>(null)
  const [manualRf, setManualRf] = useState<ManualRfDraft[]>([])

  // --- 1688 Factory Price Finder (shiyalun1126 + DataXAPI fallback) ---
  const [url1688, setUrl1688] = useState<string>('')
  const [imageUrl, setImageUrl] = useState<string>('')
  const [keyword1688, setKeyword1688] = useState<string>('')
  const [dataxKey, setDataxKey] = useState<string>('')
  const [cands, setCands] = useState<ManualSupplierDraft[]>([
    {
      id: 'c1',
      supplier_name: 'Фабрика Иу (прямой опт)',
      url: '',
      list_price_cny: '0.29',
      verified_quote_cny: '0.26',
      moq: '1000',
      match_tier: 'exact',
    },
    {
      id: 'c2',
      supplier_name: 'Перекуп 1688 (текущая ссылка)',
      url: '',
      list_price_cny: '0.35',
      verified_quote_cny: '',
      moq: '100',
      match_tier: 'exact',
    },
  ])
  const [s1688Loading, setS1688Loading] = useState<boolean>(false)
  const [s1688Error, setS1688Error] = useState<string>('')
  const [s1688Report, setS1688Report] = useState<Sourcing1688Report | null>(null)
  const [copiedZh, setCopiedZh] = useState<boolean>(false)

  const fetchWbDirectFromBrowser = async (query: string, limit = 15) => {
    const endpoints = [
      'https://u-search.wb.ru/exactmatch/ru/common/v18/search',
      'https://search.wb.ru/exactmatch/ru/common/v13/search',
      'https://search.wb.ru/exactmatch/ru/common/v9/search',
      'https://search.wb.ru/exactmatch/ru/common/v5/search',
    ]
    for (const base of endpoints) {
      const controller = new AbortController()
      const timer = window.setTimeout(() => controller.abort(), 4500)
      try {
        const qs = new URLSearchParams({
          ab_testing: 'false',
          appType: '1',
          curr: 'rub',
          dest: '-1257786',
          lang: 'ru',
          page: '1',
          query,
          resultset: 'catalog',
          sort: 'popular',
          spp: '30',
        })
        const resp = await fetch(`${base}?${qs.toString()}`, { signal: controller.signal })
        window.clearTimeout(timer)
        if (!resp.ok) continue
        const data = (await resp.json()) as {
          products?: Array<Record<string, unknown>>
          data?: { products?: Array<Record<string, unknown>> }
        }
        const products = data.products || data.data?.products || []
        if (!products.length) continue
        const mapped = []
        for (const p of products.slice(0, limit)) {
          const id = String(p.id || '')
          const name = String(p.name || '').trim()
          const brand = String(p.brand || '').trim()
          let priceRub = 0
          let oldPriceRub = 0
          const sizes = Array.isArray(p.sizes) ? (p.sizes as Array<Record<string, unknown>>) : []
          if (sizes.length && sizes[0] && typeof sizes[0].price === 'object' && sizes[0].price) {
            const po = sizes[0].price as Record<string, unknown>
            priceRub = Number(po.product || po.total || po.basic || 0) / 100
            oldPriceRub = Number(po.basic || 0) / 100
          }
          if (priceRub <= 0) {
            priceRub = Number(p.salePriceU || p.priceU || 0) / 100
            oldPriceRub = Number(p.priceU || 0) / 100
          }
          if (!id || !name || priceRub <= 0) continue
          mapped.push({
            marketplace: 'wb',
            sku_id: id,
            title: brand ? `${brand} · ${name}` : name,
            price_rub: Math.round(priceRub * 100) / 100,
            old_price_rub: Math.round(oldPriceRub * 100) / 100,
            rating: Number(p.reviewRating || p.rating || 0),
            reviews: Number(p.feedbacks || 0),
            seller: String(p.supplier || brand || 'Wildberries'),
            url: `https://www.wildberries.ru/catalog/${id}/detail.aspx`,
          })
        }
        if (mapped.length) return mapped
      } catch {
        window.clearTimeout(timer)
      }
    }
    return []
  }

  const handleSearchRf = async () => {
    if (!rfQuery.trim()) return
    hapticTap('medium')
    setRfError('')
    setRfLoading(true)
    try {
      // 1. Пробуем прямой CORS-запрос к Wildberries прямо с IP устройства пользователя (в РФ работает без прокси!)
      const clientWbOffers = await fetchWbDirectFromBrowser(rfQuery.trim(), 15)

      const manualPayload = manualRf
        .filter((m) => Number(m.price_rub) > 0)
        .map((m) => ({
          marketplace: m.marketplace,
          title: m.title || rfQuery,
          price_rub: Number(m.price_rub),
        }))
      const res = await fetchRfPriceCompare({
        query: rfQuery.trim(),
        limit: 12,
        client_offers: clientWbOffers.length ? clientWbOffers : undefined,
        manual_offers: manualPayload.length ? manualPayload : undefined,
      })
      if (res.ok) setRfReport(res.report)
    } catch (e: unknown) {
      setRfError(e instanceof Error ? e.message : 'Ошибка поиска цен по маркетплейсам РФ')
    } finally {
      setRfLoading(false)
    }
  }

  const handleCompare1688 = async () => {
    hapticTap('medium')
    setS1688Error('')
    setS1688Loading(true)
    try {
      const extra = cands
        .filter((c) => Number(c.list_price_cny) > 0 || Number(c.verified_quote_cny) > 0)
        .map((c, i) => ({
          offer_id: `wb-${i + 1}`,
          supplier_name: c.supplier_name || `Поставщик #${i + 1}`,
          url: c.url.trim(),
          list_price_cny: Number(c.list_price_cny) || 0,
          verified_quote_cny: c.verified_quote_cny.trim() ? Number(c.verified_quote_cny) : null,
          moq: Number(c.moq) || 10,
          match_tier: c.match_tier,
        }))
      const res = await fetchSourcing1688Compare({
        source_url: url1688.trim(),
        image_url: imageUrl.trim(),
        keyword: keyword1688.trim(),
        base_qty: Math.max(10, units),
        dataxapi_key: dataxKey.trim() || undefined,
        extra_candidates: extra,
      })
      if (res.ok) setS1688Report(res.report)
    } catch (e: unknown) {
      setS1688Error(e instanceof Error ? e.message : 'Ошибка сравнения поставщиков 1688')
    } finally {
      setS1688Loading(false)
    }
  }

  const addCandRow = () => {
    setCands((prev) => [
      ...prev,
      {
        id: `c-${Date.now()}`,
        supplier_name: `Фабрика #${prev.length + 1}`,
        url: '',
        list_price_cny: '',
        verified_quote_cny: '',
        moq: '100',
        match_tier: 'exact',
      },
    ])
  }

  const addManualRfRow = () => {
    setManualRf((prev) => [
      ...prev,
      { id: `rf-${Date.now()}`, marketplace: 'wb', title: rfQuery, price_rub: '' },
    ])
  }

  const handleCopyZh = async () => {
    if (!s1688Report?.negotiation_script?.zh) return
    await navigator.clipboard.writeText(s1688Report.negotiation_script.zh)
    setCopiedZh(true)
    window.setTimeout(() => setCopiedZh(false), 1800)
  }

  return (
    <div className="card-surface rounded-2xl p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
            <Sparkles className="h-4.5 w-4.5 text-amber-500" />
            Поиск лучшей цены: РФ (WB + Ozon + ЯМ) и фабрики КНР (1688)
          </h3>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            Параллельный компаратор цен РФ с отсевом выбросов + рабочая таблица сравнения поставщиков 1688 со скриптом торга.
          </p>
        </div>

        <div className="flex rounded-xl border border-slate-200 bg-slate-100/70 p-1 dark:border-slate-700 dark:bg-slate-900">
          <button
            type="button"
            onClick={() => setMode('rf')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold cursor-pointer ${
              mode === 'rf'
                ? 'bg-white text-purple-700 shadow-2xs dark:bg-slate-800 dark:text-purple-300'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <Search className="h-3.5 w-3.5" />
            Цены РФ (WB / Ozon / ЯМ)
          </button>
          <button
            type="button"
            onClick={() => setMode('1688')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold cursor-pointer ${
              mode === '1688'
                ? 'bg-white text-amber-700 shadow-2xs dark:bg-slate-800 dark:text-amber-300'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <Factory className="h-3.5 w-3.5" />
            Фабрики 1688 (КНР)
          </button>
        </div>
      </div>

      {mode === 'rf' ? (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2">
            <input
              value={rfQuery}
              onChange={(e) => setRfQuery(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleSearchRf()}
              placeholder="Название товара (напр. вешалки пластиковые 10 шт)…"
              className="input-field flex-1 text-xs min-w-[220px]"
            />
            <button
              type="button"
              onClick={addManualRfRow}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:border-purple-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 cursor-pointer"
            >
              <Plus className="h-3.5 w-3.5" />
              Цена конкурента
            </button>
            <button
              type="button"
              disabled={rfLoading || !rfQuery.trim()}
              onClick={handleSearchRf}
              className="inline-flex items-center gap-1.5 rounded-xl bg-purple-600 px-4 py-2 text-xs font-semibold text-white hover:bg-purple-700 disabled:opacity-50 cursor-pointer"
            >
              {rfLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
              Найти лучшую цену в РФ
            </button>
          </div>

          {manualRf.length > 0 && (
            <div className="space-y-1.5 rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-900/50">
              <div className="text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                Дополнительные цены конкурентов (участвуют в расчёте медианы и лучшей цены):
              </div>
              {manualRf.map((row) => (
                <div key={row.id} className="grid grid-cols-12 gap-1.5 items-center">
                  <select
                    value={row.marketplace}
                    onChange={(e) =>
                      setManualRf((prev) =>
                        prev.map((x) => (x.id === row.id ? { ...x, marketplace: e.target.value as 'wb' | 'ozon' | 'ym' } : x)),
                      )
                    }
                    className="input-field col-span-3 text-xs"
                  >
                    <option value="wb">Wildberries</option>
                    <option value="ozon">Ozon</option>
                    <option value="ym">Я.Маркет</option>
                  </select>
                  <input
                    value={row.title}
                    onChange={(e) =>
                      setManualRf((prev) => prev.map((x) => (x.id === row.id ? { ...x, title: e.target.value } : x)))
                    }
                    placeholder="Карточка конкурента"
                    className="input-field col-span-5 text-xs"
                  />
                  <input
                    type="number"
                    value={row.price_rub}
                    onChange={(e) =>
                      setManualRf((prev) => prev.map((x) => (x.id === row.id ? { ...x, price_rub: e.target.value } : x)))
                    }
                    placeholder="Цена ₽"
                    className="input-field col-span-3 text-xs tabular-nums"
                  />
                  <button
                    type="button"
                    onClick={() => setManualRf((prev) => prev.filter((x) => x.id !== row.id))}
                    className="col-span-1 text-slate-400 hover:text-rose-500 cursor-pointer flex justify-center"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}

          {rfError && <div className="text-xs text-rose-600 dark:text-rose-400">{rfError}</div>}

          {rfReport && (
            <div className="space-y-3">
              {rfReport.stats.count > 0 ? (
                <>
                  <div className="grid grid-cols-2 gap-2.5 rounded-xl bg-purple-50/70 p-3.5 text-xs sm:grid-cols-5 tabular-nums dark:bg-purple-950/25">
                    <div>
                      <div className="text-[10px] text-slate-500">Минимум</div>
                      <div className="font-bold text-slate-900 dark:text-white">{fmtRub(rfReport.stats.min)}</div>
                    </div>
                    <div>
                      <div className="text-[10px] text-slate-500">P25</div>
                      <div className="font-bold text-slate-900 dark:text-white">{fmtRub(rfReport.stats.p25)}</div>
                    </div>
                    <div>
                      <div className="text-[10px] text-slate-500">Медиана рынка</div>
                      <div className="font-extrabold text-purple-700 dark:text-purple-300">
                        {fmtRub(rfReport.stats.median)}
                      </div>
                    </div>
                    <div>
                      <div className="text-[10px] text-slate-500">P75 / Макс</div>
                      <div className="font-bold text-slate-900 dark:text-white">
                        {fmtRub(rfReport.stats.p75)} / {fmtRub(rfReport.stats.max)}
                      </div>
                    </div>
                    <div className="flex items-center">
                      <button
                        type="button"
                        onClick={() => {
                          hapticTap('medium')
                          onApplyRetailPrice(Math.round(rfReport.recommended_retail_price_rub))
                        }}
                        className="w-full rounded-xl bg-emerald-600 px-2.5 py-2 text-[11px] font-bold text-white hover:bg-emerald-700 cursor-pointer"
                      >
                        Подставить {Math.round(rfReport.recommended_retail_price_rub).toLocaleString('ru-RU')} ₽
                      </button>
                    </div>
                  </div>

                  {rfReport.best_deal && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50/60 px-3.5 py-2.5 text-xs dark:border-emerald-900/50 dark:bg-emerald-950/20">
                      <div className="flex items-center gap-2">
                        <Award className="h-4 w-4 text-emerald-600 shrink-0" />
                        <span>
                          <b>Лучшая цена ({rfReport.best_deal.marketplace.toUpperCase()}):</b>{' '}
                          <b>{fmtRub(rfReport.best_deal.price_rub)}</b> — {rfReport.best_deal.title}
                        </span>
                      </div>
                      {rfReport.best_deal.url && (
                        <a
                          href={rfReport.best_deal.url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 font-semibold text-emerald-700 hover:underline dark:text-emerald-400"
                        >
                          Открыть <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </div>
                  )}

                  <div className="max-h-48 overflow-auto rounded-xl border border-slate-200 text-[11px] dark:border-slate-800">
                    <table className="w-full text-left">
                      <thead className="bg-slate-100 dark:bg-slate-800/80">
                        <tr>
                          <th className="px-2.5 py-1.5">МП</th>
                          <th className="px-2.5 py-1.5">Товар</th>
                          <th className="px-2.5 py-1.5 text-right">Цена</th>
                          <th className="px-2.5 py-1.5 text-right">Статус</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rfReport.offers.slice(0, 15).map((o, idx) => (
                          <tr
                            key={`${o.marketplace}-${o.sku_id}-${idx}`}
                            className={`border-t border-slate-100 dark:border-slate-800 ${
                              o.is_outlier ? 'opacity-55' : ''
                            }`}
                          >
                            <td className="px-2.5 py-1.5 font-bold uppercase">{o.marketplace}</td>
                            <td className="px-2.5 py-1.5 max-w-[260px] truncate">
                              {o.url ? (
                                <a href={o.url} target="_blank" rel="noreferrer" className="hover:underline">
                                  {o.title}
                                </a>
                              ) : (
                                o.title
                              )}
                            </td>
                            <td className="px-2.5 py-1.5 text-right font-bold tabular-nums">{fmtRub(o.price_rub)}</td>
                            <td className="px-2.5 py-1.5 text-right">
                              {o.is_outlier ? (
                                <span className="text-amber-600">Выброс</span>
                              ) : idx === 0 ? (
                                <span className="font-bold text-emerald-600">👑 Лучшая</span>
                              ) : (
                                <span className="text-slate-400">Рынок</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              ) : (
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-900 space-y-2 dark:border-amber-900/50 dark:bg-amber-950/20 dark:text-amber-300">
                  <div className="flex items-start gap-1.5">
                    <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
                    <span>
                      Антибот WB/Ozon ограничил прямой запрос с зарубежного IP Vercel (для live-парсинга без капчи задайте{' '}
                      <code>MARKET_PROXY</code> или подключите <code>scraper_service</code> на RU VPS). Вы можете открыть
                      прямую выдачу ниже или добавить 2–3 цены конкурентов кнопкой <b>«+ Цена конкурента»</b>.
                    </span>
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2 text-[11px]">
                <span className="text-slate-500">Прямая выдача:</span>
                <a
                  href={rfReport.search_links.wb}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg border border-purple-200 bg-purple-50 px-2.5 py-1 font-semibold text-purple-800 hover:bg-purple-100 dark:border-purple-900 dark:bg-purple-950/40 dark:text-purple-300"
                >
                  Wildberries <ExternalLink className="h-3 w-3" />
                </a>
                <a
                  href={rfReport.search_links.ozon}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 font-semibold text-blue-800 hover:bg-blue-100 dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-300"
                >
                  Ozon <ExternalLink className="h-3 w-3" />
                </a>
                <a
                  href={rfReport.search_links.ym}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 font-semibold text-amber-800 hover:bg-amber-100 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300"
                >
                  Яндекс Маркет <ExternalLink className="h-3 w-3" />
                </a>
              </div>
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            <input
              value={url1688}
              onChange={(e) => setUrl1688(e.target.value)}
              placeholder="Ссылка на карточку 1688 (offer/...html)"
              className="input-field text-xs"
            />
            <input
              value={imageUrl}
              onChange={(e) => setImageUrl(e.target.value)}
              placeholder="URL фото для поиска по картинке (опц.)"
              className="input-field text-xs"
            />
            <input
              value={keyword1688}
              onChange={(e) => setKeyword1688(e.target.value)}
              placeholder="Ключевое слово CN/RU (опц.)"
              className="input-field text-xs"
            />
            <input
              type="password"
              value={dataxKey}
              onChange={(e) => setDataxKey(e.target.value)}
              placeholder="DataXAPI key ($0.015/фото, не сохраняется)"
              className="input-field text-xs"
            />
          </div>

          {/* Inquiry Workbench (shiyalun1126/1688-Price-comparison) */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 space-y-2 dark:border-slate-800 dark:bg-slate-900/50">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-700 dark:text-slate-300">
                Рабочая таблица поставщиков 1688 (нормализация MOQ на партию {units.toLocaleString('ru-RU')} шт.):
              </span>
              <button
                type="button"
                onClick={addCandRow}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:border-amber-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 cursor-pointer"
              >
                <Plus className="h-3 w-3" /> Добавить фабрику
              </button>
            </div>

            {cands.map((c) => (
              <div key={c.id} className="grid grid-cols-12 gap-1.5 items-center">
                <input
                  value={c.supplier_name}
                  onChange={(e) =>
                    setCands((prev) => prev.map((x) => (x.id === c.id ? { ...x, supplier_name: e.target.value } : x)))
                  }
                  placeholder="Фабрика / магазин"
                  className="input-field col-span-3 text-xs"
                />
                <input
                  type="number"
                  step="0.01"
                  value={c.list_price_cny}
                  onChange={(e) =>
                    setCands((prev) => prev.map((x) => (x.id === c.id ? { ...x, list_price_cny: e.target.value } : x)))
                  }
                  placeholder="Витрина ¥"
                  className="input-field col-span-2 text-xs tabular-nums"
                />
                <input
                  type="number"
                  step="0.01"
                  value={c.verified_quote_cny}
                  onChange={(e) =>
                    setCands((prev) =>
                      prev.map((x) => (x.id === c.id ? { ...x, verified_quote_cny: e.target.value } : x)),
                    )
                  }
                  placeholder="КП фабрики ¥"
                  className="input-field col-span-2 text-xs tabular-nums"
                />
                <input
                  type="number"
                  value={c.moq}
                  onChange={(e) =>
                    setCands((prev) => prev.map((x) => (x.id === c.id ? { ...x, moq: e.target.value } : x)))
                  }
                  placeholder="MOQ"
                  className="input-field col-span-2 text-xs tabular-nums"
                />
                <select
                  value={c.match_tier}
                  onChange={(e) =>
                    setCands((prev) =>
                      prev.map((x) =>
                        x.id === c.id ? { ...x, match_tier: e.target.value as 'exact' | 'equivalent' | 'excluded' } : x,
                      ),
                    )
                  }
                  className="input-field col-span-2 text-xs"
                >
                  <option value="exact">Точный аналог</option>
                  <option value="equivalent">Эквивалент</option>
                  <option value="excluded">Исключить</option>
                </select>
                <button
                  type="button"
                  onClick={() => setCands((prev) => prev.filter((x) => x.id !== c.id))}
                  className="col-span-1 text-slate-400 hover:text-rose-500 cursor-pointer flex justify-center"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}

            <button
              type="button"
              disabled={s1688Loading}
              onClick={handleCompare1688}
              className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50 cursor-pointer"
            >
              {s1688Loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Factory className="h-3.5 w-3.5" />}
              Сравнить фабрики 1688 и сформировать скрипт торга
            </button>
          </div>

          {s1688Error && <div className="text-xs text-rose-600 dark:text-rose-400">{s1688Error}</div>}

          {s1688Report && (
            <div className="space-y-3">
              {s1688Report.best_factory && (
                <div className="grid grid-cols-2 gap-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3.5 text-xs sm:grid-cols-4 tabular-nums dark:border-emerald-900/50 dark:bg-emerald-950/20">
                  <div>
                    <div className="text-[10px] text-slate-500">Лучшая фабрика (exact)</div>
                    <div className="font-bold text-slate-900 dark:text-white truncate">
                      {s1688Report.best_factory.supplier_name}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500">Цена за 1 шт. (MOQ {s1688Report.best_factory.moq})</div>
                    <div className="font-extrabold text-emerald-700 dark:text-emerald-400">
                      ¥{s1688Report.best_factory.normalized_price_cny} ({fmtRub(s1688Report.best_factory.normalized_price_rub)})
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500">Экономия на партии</div>
                    <div className="font-extrabold text-amber-700 dark:text-amber-400">
                      {s1688Report.savings_batch_rub > 0
                        ? `${fmtRub(s1688Report.savings_batch_rub)} (−${s1688Report.savings_pct}%)`
                        : '—'}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500">Проверено / Статус цены</div>
                    <div className="font-semibold text-slate-800 dark:text-slate-200">
                      {s1688Report.exact_count} exact ·{' '}
                      {s1688Report.best_factory.price_source === 'verified_quote' ? 'КП фабрики' : 'Витрина (标价)'}
                    </div>
                  </div>
                </div>
              )}

              {s1688Report.warnings.length > 0 && (
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-2.5 text-[11px] text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/20 dark:text-amber-300">
                  {s1688Report.warnings.map((w, i) => (
                    <div key={i}>⚠️ {w}</div>
                  ))}
                </div>
              )}

              {/* Bilingual Chinese Negotiation Script */}
              <div className="rounded-xl border border-slate-200 bg-slate-950 text-slate-100 overflow-hidden dark:border-slate-700">
                <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2 text-[11px]">
                  <span className="font-bold text-amber-300">
                    💬 Готовый скрипт торга для фабрики 1688 (AliWangWang / WeChat · 议价话术)
                  </span>
                  <button
                    type="button"
                    onClick={handleCopyZh}
                    className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-700 cursor-pointer"
                  >
                    {copiedZh ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                    {copiedZh ? 'Скопировано' : 'Копировать (CN)'}
                  </button>
                </div>
                <div className="grid grid-cols-1 gap-3 p-3 text-[11px] sm:grid-cols-2">
                  <pre className="whitespace-pre-wrap font-sans text-emerald-200 leading-relaxed">
                    {s1688Report.negotiation_script.zh}
                  </pre>
                  <pre className="whitespace-pre-wrap font-sans text-slate-400 leading-relaxed border-t border-slate-800 pt-2 sm:border-t-0 sm:border-l sm:pl-3 sm:pt-0">
                    {s1688Report.negotiation_script.ru}
                  </pre>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
