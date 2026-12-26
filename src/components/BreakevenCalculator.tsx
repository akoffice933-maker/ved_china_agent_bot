import { useEffect, useState } from 'react'
import { AlertCircle, Loader2, Scale } from 'lucide-react'
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { fetchBreakeven } from '../lib/api'
import { fmtPct, fmtRub } from '../lib/format'
import type { BreakevenResponse } from '../types'

interface BreakevenCalculatorProps {
  dark: boolean
}

export function BreakevenCalculator({ dark }: BreakevenCalculatorProps) {
  const [revenue, setRevenue] = useState<number>(60000000)
  const [costs, setCosts] = useState<number>(38000000)
  const [salesType, setSalesType] = useState<'b2b' | 'b2c'>('b2c')
  const [usnObj, setUsnObj] = useState<'dr15' | 'd6'>('dr15')

  const [data, setData] = useState<BreakevenResponse | null>(null)
  const [loading, setLoading] = useState<boolean>(false)

  useEffect(() => {
    let active = true
    const timer = setTimeout(async () => {
      setLoading(true)
      try {
        const res = await fetchBreakeven({
          revenue_gross_rub: revenue,
          vatable_costs_gross_rub: costs,
          sales_type: salesType,
          usn_tax_object: usnObj,
        })
        if (active) setData(res)
      } finally {
        if (active) setLoading(false)
      }
    }, 220)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [revenue, costs, salesType, usnObj])

  const r = data?.result

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      {/* Controls */}
      <div className="card-surface rounded-2xl p-5 lg:col-span-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900 dark:text-white">
            <Scale className="h-4.5 w-4.5 text-emerald-600 dark:text-emerald-400" />
            УСН 5%/7% vs НДС 22%
          </h2>
          {loading && <Loader2 className="h-4 w-4 animate-spin text-emerald-600" />}
        </div>

        <p className="text-xs text-slate-600 dark:text-slate-400">
          Сравнение «ловушки 12 кварталов» (ФЗ № 425-ФЗ): пониженные ставки 5% (до 272,5 млн) и 7% (до 490,5 млн)
          не дают вычета ввозного НДС 22% и фиксируются на 3 года.
        </p>

        <div>
          <label className="mb-1.5 block text-xs font-medium text-slate-600 dark:text-slate-400">Тип продаж</label>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => setSalesType('b2c')}
              className={`rounded-xl py-2.5 text-xs font-semibold cursor-pointer ${
                salesType === 'b2c'
                  ? 'bg-emerald-600 text-white'
                  : 'border border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
              }`}
            >
              B2C / Маркетплейсы
            </button>
            <button
              type="button"
              onClick={() => setSalesType('b2b')}
              className={`rounded-xl py-2.5 text-xs font-semibold cursor-pointer ${
                salesType === 'b2b'
                  ? 'bg-emerald-600 text-white'
                  : 'border border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
              }`}
            >
              B2B (нужен НДС 22%)
            </button>
          </div>
        </div>

        <div>
          <label className="mb-1.5 block text-xs font-medium text-slate-600 dark:text-slate-400">Объект УСН</label>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => setUsnObj('dr15')}
              className={`rounded-xl py-2.5 text-xs font-semibold cursor-pointer ${
                usnObj === 'dr15'
                  ? 'bg-blue-600 text-white'
                  : 'border border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
              }`}
            >
              Доходы − Расходы 15%
            </button>
            <button
              type="button"
              onClick={() => setUsnObj('d6')}
              className={`rounded-xl py-2.5 text-xs font-semibold cursor-pointer ${
                usnObj === 'd6'
                  ? 'bg-blue-600 text-white'
                  : 'border border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
              }`}
            >
              Доходы 6%
            </button>
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
            Годовая выручка с НДС (₽)
          </label>
          <input
            type="number"
            min={1000000}
            step={5000000}
            value={revenue}
            onChange={(e) => setRevenue(Math.max(100000, Number(e.target.value) || 0))}
            className="input-field tabular-nums font-semibold"
          />
        </div>

        <div>
          <div className="mb-1 flex justify-between text-xs">
            <span className="text-slate-600 dark:text-slate-400">Импорт + закупки с НДС 22% (₽)</span>
            <span className="font-semibold tabular-nums text-emerald-700 dark:text-emerald-400">
              {r ? `доля ${fmtPct(r.cost_share_pct, 1)}` : ''}
            </span>
          </div>
          <input
            type="number"
            min={100000}
            step={2000000}
            value={costs}
            onChange={(e) => setCosts(Math.max(10000, Number(e.target.value) || 0))}
            className="input-field tabular-nums font-semibold"
          />
        </div>

        {r && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-3.5 text-xs dark:border-emerald-900/60 dark:bg-emerald-950/35">
            <div className="font-bold text-emerald-900 dark:text-emerald-300">
              Рекомендация: ставка НДС {r.recommended_rate}
            </div>
            <p className="mt-1 text-slate-700 dark:text-slate-300">{r.rationale}</p>
          </div>
        )}
      </div>

      {/* Results + Curve */}
      <div className="space-y-5 lg:col-span-7">
        {r && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="card-surface rounded-2xl p-4">
              <div className="text-xs text-slate-500 dark:text-slate-400">Прибыль на УСН 5%</div>
              <div className="mt-1 text-lg font-bold tabular-nums text-slate-900 dark:text-white">
                {fmtRub(r.profit_on_5_rub)}
              </div>
              <div className="mt-1 text-[11px] text-slate-500">Порог 5% vs 22%: {fmtPct(r.be_5_vs_22_pct, 1)}</div>
            </div>
            <div className="card-surface rounded-2xl p-4">
              <div className="text-xs text-slate-500 dark:text-slate-400">Прибыль на УСН 7%</div>
              <div className="mt-1 text-lg font-bold tabular-nums text-slate-900 dark:text-white">
                {fmtRub(r.profit_on_7_rub)}
              </div>
              <div className="mt-1 text-[11px] text-slate-500">Порог 7% vs 22%: {fmtPct(r.be_7_vs_22_pct, 1)}</div>
            </div>
            <div className="card-surface rounded-2xl p-4 ring-2 ring-emerald-500/40">
              <div className="text-xs text-slate-500 dark:text-slate-400">Прибыль на НДС 22% (вычет)</div>
              <div className="mt-1 text-lg font-bold tabular-nums text-emerald-700 dark:text-emerald-400">
                {fmtRub(r.profit_on_22_rub)}
              </div>
              <div className="mt-1 text-[11px] text-emerald-700 dark:text-emerald-400">Ввозной НДС к вычету</div>
            </div>
          </div>
        )}

        {data?.curve && data.curve.length > 0 && (
          <div className="card-surface rounded-2xl p-5">
            <h3 className="mb-1 text-sm font-bold text-slate-900 dark:text-white">
              Кривая чистой прибыли (млн ₽) в зависимости от доли импорта / закупок с НДС
            </h3>
            <p className="mb-4 text-xs text-slate-500 dark:text-slate-400">
              Вертикальная линия — ваша текущая доля закупок ({r ? fmtPct(r.cost_share_pct, 1) : ''})
            </p>
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={data.curve} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke={dark ? '#1f2937' : '#e2e8f0'} />
                  <XAxis
                    dataKey="share_pct"
                    tickFormatter={(v) => `${v}%`}
                    tick={{ fontSize: 11, fill: dark ? '#94a3b8' : '#64748b' }}
                  />
                  <YAxis
                    tickFormatter={(v) => `${v}M`}
                    tick={{ fontSize: 11, fill: dark ? '#94a3b8' : '#64748b' }}
                  />
                  <Tooltip
                    labelFormatter={(v) => `Доля импорта с НДС: ${v}%`}
                    formatter={(value: number, name: string) => [`${value.toFixed(2)} млн ₽`, name]}
                    contentStyle={{
                      backgroundColor: dark ? '#0f172a' : '#ffffff',
                      borderColor: dark ? '#334155' : '#e2e8f0',
                      borderRadius: '12px',
                      fontSize: '12px',
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: '12px' }} />
                  {r && (
                    <ReferenceLine
                      x={Math.round(r.cost_share_pct / 5) * 5}
                      stroke="#f59e0b"
                      strokeDasharray="4 4"
                    />
                  )}
                  <Line type="monotone" dataKey="profit_22" name="НДС 22% (с вычетом)" stroke="#059669" strokeWidth={2.5} dot={false} />
                  <Line type="monotone" dataKey="profit_5" name="УСН 5% (б/в)" stroke="#2563eb" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="profit_7" name="УСН 7% (б/в)" stroke="#8b5cf6" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        <div className="flex items-start gap-2.5 rounded-xl border border-blue-200 bg-blue-50/70 p-3.5 text-xs text-blue-900 dark:border-blue-900/50 dark:bg-blue-950/35 dark:text-blue-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-blue-600 dark:text-blue-400" />
          <div>
            <b>Важно для импортёров (ФЗ № 228-ФЗ):</b> порог освобождения УСН от НДС составляет <b>20 млн ₽</b> в 2026–2029 гг.,
            но <b>ввозной НДС 22% на таможне платится всегда</b> (кроме льгот ст. 150 НК РФ). При высокой доле импорта общая
            ставка 22% с вычетом часто выгоднее «льготных» 5%/7%!
          </div>
        </div>
      </div>
    </div>
  )
}
