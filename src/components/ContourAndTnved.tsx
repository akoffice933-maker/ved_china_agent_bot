import { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, Compass, Database, Loader2, Search } from 'lucide-react'
import { fetchContour, fetchTnved } from '../lib/api'
import type { ContourResponse, TaxMode, TnvedHit } from '../types'

const SAMPLE_QUERIES = ['наушники TWS', 'станок ЧПУ', 'куртки', 'аккумуляторы', 'автозапчасти', 'светильники LED']

export function ContourAndTnved() {
  // Contour advisor state
  const [tnvedGroup, setTnvedGroup] = useState<'clean' | 'dual' | 'sanct'>('clean')
  const [chinaBank, setChinaBank] = useState<'vtb' | 'regional' | 'big4'>('big4')
  const [taxMode, setTaxMode] = useState<TaxMode>('osno22')
  const [amountRub, setAmountRub] = useState<number>(6000000)
  const [contour, setContour] = useState<ContourResponse['recommendation'] | null>(null)
  const [contourLoading, setContourLoading] = useState<boolean>(false)

  // Live Supabase TN VED search state
  const [query, setQuery] = useState<string>('наушники TWS')
  const [hits, setHits] = useState<TnvedHit[]>([])
  const [tnvedLoading, setTnvedLoading] = useState<boolean>(false)

  useEffect(() => {
    let active = true
    const timer = setTimeout(async () => {
      setContourLoading(true)
      try {
        const res = await fetchContour({
          tnved_group: tnvedGroup,
          china_bank: chinaBank,
          tax_mode: taxMode,
          amount_rub: amountRub,
        })
        if (active) setContour(res.recommendation)
      } finally {
        if (active) setContourLoading(false)
      }
    }, 200)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [tnvedGroup, chinaBank, taxMode, amountRub])

  useEffect(() => {
    let active = true
    if (!query.trim()) {
      setHits([])
      return
    }
    const timer = setTimeout(async () => {
      setTnvedLoading(true)
      try {
        const res = await fetchTnved(query.trim(), 8)
        if (active) setHits(res.hits || [])
      } finally {
        if (active) setTnvedLoading(false)
      }
    }, 260)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [query])

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      {/* Contour Advisor */}
      <div className="card-surface rounded-2xl p-5 lg:col-span-6 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900 dark:text-white">
            <Compass className="h-4.5 w-4.5 text-emerald-600 dark:text-emerald-400" />
            Подбор платёжного контура (А / Б / В)
          </h2>
          {contourLoading && <Loader2 className="h-4 w-4 animate-spin text-emerald-600" />}
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">Категория ТН ВЭД</label>
            <select
              value={tnvedGroup}
              onChange={(e) => setTnvedGroup(e.target.value as 'clean' | 'dual' | 'sanct')}
              className="input-field text-xs"
            >
              <option value="clean">🟢 Гражданский товар</option>
              <option value="dual">🟡 Гр. 84/85/90 (станки, электроника)</option>
              <option value="sanct">🔴 Двойное назначение / санкции</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">Банк поставщика в КНР</label>
            <select
              value={chinaBank}
              onChange={(e) => setChinaBank(e.target.value as 'vtb' | 'regional' | 'big4')}
              className="input-field text-xs"
            >
              <option value="big4">ICBC / CCB / BOC / ABC (Big 4)</option>
              <option value="regional">Региональный банк КНР</option>
              <option value="vtb">Счёт фабрики в ВТБ Шанхай (только материк, без HK)</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">Режим НДС</label>
            <select
              value={taxMode}
              onChange={(e) => setTaxMode(e.target.value as TaxMode)}
              className="input-field text-xs"
            >
              <option value="osno22">ОСНО · НДС 22%</option>
              <option value="usn_exempt">УСН ≤ 20 млн</option>
              <option value="usn5">УСН 5%</option>
              <option value="usn7">УСН 7%</option>
              <option value="art150">ст. 150 НК РФ</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">Сумма контракта (₽)</label>
            <input
              type="number"
              min={100000}
              step={1000000}
              value={amountRub}
              onChange={(e) => setAmountRub(Math.max(100000, Number(e.target.value) || 0))}
              className="input-field text-xs tabular-nums"
            />
          </div>
        </div>

        {contour && (
          <div
            className={`rounded-xl border p-4 text-xs ${
              contour.risk_level === 'high'
                ? 'border-rose-200 bg-rose-50/70 dark:border-rose-900/60 dark:bg-rose-950/35'
                : 'border-emerald-200 bg-emerald-50/60 dark:border-emerald-900/60 dark:bg-emerald-950/30'
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm font-bold text-slate-900 dark:text-white">{contour.title}</div>
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                  contour.risk_level === 'high'
                    ? 'bg-rose-600 text-white'
                    : 'bg-emerald-600 text-white'
                }`}
              >
                Риск: {contour.risk_level}
              </span>
            </div>
            <p className="mt-2 text-slate-700 dark:text-slate-300">{contour.summary}</p>
            <div className="mt-3 space-y-1.5">
              {contour.action_items.map((item, idx) => (
                <div key={idx} className="flex items-start gap-1.5 text-slate-800 dark:text-slate-200">
                  <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
                  <span>{item}</span>
                </div>
              ))}
            </div>
            {contour.warnings.length > 0 && (
              <div className="mt-3 space-y-1 border-t border-slate-200/70 pt-2.5 dark:border-slate-700/70">
                {contour.warnings.map((w, idx) => (
                  <div key={idx} className="flex items-start gap-1.5 text-amber-800 dark:text-amber-300">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>{w}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Live Supabase TN VED Search */}
      <div className="card-surface rounded-2xl p-5 lg:col-span-6 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900 dark:text-white">
            <Database className="h-4.5 w-4.5 text-blue-600 dark:text-blue-400" />
            Поиск кода ТН ВЭД ЕАЭС (Supabase)
          </h2>
          {tnvedLoading && <Loader2 className="h-4 w-4 animate-spin text-blue-600" />}
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Введите товар или код (напр. наушники, станок, 8518)..."
            className="input-field pl-9 text-sm"
          />
        </div>

        <div className="flex flex-wrap gap-1.5">
          {SAMPLE_QUERIES.map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setQuery(s)}
              className="rounded-lg bg-slate-100 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-blue-50 hover:text-blue-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-blue-500/20 dark:hover:text-blue-300 cursor-pointer"
            >
              {s}
            </button>
          ))}
        </div>

        <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
          {hits.length === 0 && !tnvedLoading ? (
            <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400">
              Ничего не найдено в базе ТН ВЭД — попробуйте другое ключевое слово (например: «наушники», «куртки», «насосы»).
            </div>
          ) : (
            hits.map((h) => (
              <div
                key={h.code}
                className="flex items-start justify-between gap-3 rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-900/70"
              >
                <div>
                  <div className="font-mono text-xs font-bold text-blue-700 dark:text-blue-400">{h.code}</div>
                  <div className="mt-0.5 text-xs text-slate-700 dark:text-slate-300">{h.title}</div>
                </div>
                <div className="shrink-0 text-right">
                  <span className="inline-block rounded-lg bg-emerald-100 px-2 py-1 text-xs font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300 tabular-nums">
                    {h.duty_rate_raw || (h.duty_pct !== null ? `${h.duty_pct}%` : '—')}
                  </span>
                  <div className="mt-1 text-[10px] text-slate-400">{h.source}</div>
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  )
}
