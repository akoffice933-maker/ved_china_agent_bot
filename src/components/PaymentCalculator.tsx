import { useEffect, useState } from 'react'
import { AlertTriangle, ArrowRight, Calculator, CheckCircle2, FileText, Loader2, ShieldAlert } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { buildBotQuoteDeepLink, fetchQuote } from '../lib/api'
import { fmtMln, fmtPct, fmtRub } from '../lib/format'
import { hapticTap } from '../lib/telegram'
import type { Currency, LeadContext, QuoteResponse, TaxMode } from '../types'

interface PaymentCalculatorProps {
  dark: boolean
  defaultFee: number
  defaultSpread: number
  onRequestLead: (ctx: LeadContext) => void
}

const TAX_OPTIONS: Array<{ value: TaxMode; label: string }> = [
  { value: 'osno22', label: 'ОСНО · НДС 22% (с вычетом)' },
  { value: 'osno10', label: 'ОСНО · НДС 10% (льготные товары)' },
  { value: 'usn_exempt', label: 'УСН ≤ 20 млн (ст. 145, без вычета)' },
  { value: 'usn5', label: 'УСН 5% (без вычета ввозного НДС)' },
  { value: 'usn7', label: 'УСН 7% (без вычета ввозного НДС)' },
  { value: 'art150', label: 'ОСНО · ст. 150 НК (0% ввозн. НДС)' },
]

const CURRENCIES: Currency[] = ['CNY', 'USD', 'EUR', 'RUB']

export function PaymentCalculator({ dark, defaultFee, defaultSpread, onRequestLead }: PaymentCalculatorProps) {
  const [amount, setAmount] = useState<number>(500000)
  const [currency, setCurrency] = useState<Currency>('CNY')
  const [taxMode, setTaxMode] = useState<TaxMode>('osno22')
  const [freightRub, setFreightRub] = useState<number>(400000)
  const [dutyPct, setDutyPct] = useState<number>(10)
  const [agentFeePct, setAgentFeePct] = useState<number>(defaultFee)
  const [fxSpreadPct, setFxSpreadPct] = useState<number>(defaultSpread)

  const [data, setData] = useState<QuoteResponse | null>(null)
  const [loading, setLoading] = useState<boolean>(false)
  const [error, setError] = useState<string>('')

  useEffect(() => {
    let active = true
    const timer = setTimeout(async () => {
      setLoading(true)
      setError('')
      try {
        const res = await fetchQuote({
          amount,
          currency,
          tax_mode: taxMode,
          freight_rub: freightRub,
          duty_pct: dutyPct,
          agent_fee_pct: agentFeePct,
          fx_spread_pct: fxSpreadPct,
        })
        if (active) setData(res)
      } catch (e) {
        if (active) setError(e instanceof Error ? e.message : 'Ошибка расчёта')
      } finally {
        if (active) setLoading(false)
      }
    }, 220)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [amount, currency, taxMode, freightRub, dutyPct, agentFeePct, fxSpreadPct])

  const r = data?.result
  const CHANNEL_SHORT: Record<string, string> = {
    bank_a: 'Банк А · ВТБ/CIPS',
    agent_osno: 'Агент РФ (ОСНО 22%)',
    agent_usn: 'Агент РФ (УСН 0%)',
    cfa_282: '282-ФЗ · Цифр. права',
  }
  const chartData = (data?.comparison || []).map((item) => ({
    name: CHANNEL_SHORT[item.channel] || item.label,
    netCost: Math.round(item.net_cost_rub),
    infraPct: item.pay_infra_pct,
    channel: item.channel,
  }))

  const minNet = chartData.length ? Math.min(...chartData.map((d) => d.netCost)) : 0

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      {/* Controls */}
      <div className="card-surface rounded-2xl p-5 lg:col-span-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900 dark:text-white">
            <Calculator className="h-4.5 w-4.5 text-emerald-600 dark:text-emerald-400" />
            Параметры инвойса
          </h2>
          {loading && <Loader2 className="h-4 w-4 animate-spin text-emerald-600" />}
        </div>

        {/* Currency pills */}
        <div>
          <label className="mb-1.5 block text-xs font-medium text-slate-600 dark:text-slate-400">Валюта инвойса</label>
          <div className="grid grid-cols-4 gap-2">
            {CURRENCIES.map((c) => (
              <button
                key={c}
                type="button"
                onClick={() => {
                  hapticTap('light')
                  setCurrency(c)
                }}
                className={`rounded-xl py-2 text-xs font-semibold transition-all cursor-pointer ${
                  currency === c
                    ? 'bg-emerald-600 text-white shadow-sm shadow-emerald-600/25'
                    : 'border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-200'
                }`}
              >
                {c}
              </button>
            ))}
          </div>
        </div>

        {/* Amount */}
        <div>
          <label className="mb-1.5 block text-xs font-medium text-slate-600 dark:text-slate-400">
            Сумма инвойса ({currency})
          </label>
          <input
            type="number"
            min={100}
            step={10000}
            value={amount}
            onChange={(e) => setAmount(Math.max(100, Number(e.target.value) || 0))}
            className="input-field tabular-nums font-semibold"
          />
          <div className="mt-2 flex flex-wrap gap-1.5">
            {[100000, 300000, 500000, 1000000].map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => setAmount(v)}
                className="rounded-lg bg-slate-100 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-emerald-50 hover:text-emerald-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-emerald-500/15 dark:hover:text-emerald-300 cursor-pointer"
              >
                {(v / 1000).toFixed(0)}k
              </button>
            ))}
          </div>
        </div>

        {/* Tax mode */}
        <div>
          <label className="mb-1.5 block text-xs font-medium text-slate-600 dark:text-slate-400">Налоговый режим ООО РФ</label>
          <select
            value={taxMode}
            onChange={(e) => setTaxMode(e.target.value as TaxMode)}
            className="input-field text-sm"
          >
            {TAX_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>

        {/* Freight & Duty */}
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-600 dark:text-slate-400">
              Доставка до ЕАЭС (₽)
            </label>
            <input
              type="number"
              min={0}
              step={50000}
              value={freightRub}
              onChange={(e) => setFreightRub(Math.max(0, Number(e.target.value) || 0))}
              className="input-field tabular-nums"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-600 dark:text-slate-400">Пошлина (%)</label>
            <input
              type="number"
              min={0}
              max={100}
              step={1}
              value={dutyPct}
              onChange={(e) => setDutyPct(Math.max(0, Math.min(100, Number(e.target.value) || 0)))}
              className="input-field tabular-nums"
            />
          </div>
        </div>

        {/* Sliders: Agent fee & FX spread */}
        <div className="grid grid-cols-2 gap-4 pt-1">
          <div>
            <div className="mb-1 flex justify-between text-xs">
              <span className="text-slate-600 dark:text-slate-400">Комиссия агента</span>
              <span className="font-semibold tabular-nums text-emerald-700 dark:text-emerald-400">{fmtPct(agentFeePct, 1)}</span>
            </div>
            <input
              type="range"
              min={0.5}
              max={6.0}
              step={0.1}
              value={agentFeePct}
              onChange={(e) => setAgentFeePct(Number(e.target.value))}
              className="w-full accent-emerald-600"
            />
          </div>
          <div>
            <div className="mb-1 flex justify-between text-xs">
              <span className="text-slate-600 dark:text-slate-400">Спред к ЦБ</span>
              <span className="font-semibold tabular-nums text-blue-700 dark:text-blue-400">{fmtPct(fxSpreadPct, 1)}</span>
            </div>
            <input
              type="range"
              min={0}
              max={4.0}
              step={0.1}
              value={fxSpreadPct}
              onChange={(e) => setFxSpreadPct(Number(e.target.value))}
              className="w-full accent-blue-600"
            />
          </div>
        </div>

        <button
          type="button"
          onClick={() => {
            hapticTap('medium')
            onRequestLead({
              amount,
              currency,
              tax_mode: taxMode,
              summary: `Оплата ${amount.toLocaleString('ru-RU')} ${currency}, ${data?.tax_label || taxMode}, пошлина ${dutyPct}%, доставка ${freightRub.toLocaleString('ru-RU')} ₽`,
            })
          }}
          className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-emerald-600 to-blue-600 px-4 py-3 text-sm font-semibold text-white shadow-sm shadow-emerald-600/20 hover:opacity-95 transition-opacity cursor-pointer"
        >
          <span>Зафиксировать курс и получить КП</span>
          <ArrowRight className="h-4 w-4" />
        </button>

        <a
          href={buildBotQuoteDeepLink({
            currency,
            amount,
            taxMode,
            dutyPct,
            freightRub,
          })}
          target="_blank"
          rel="noopener noreferrer"
          className="flex w-full items-center justify-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-semibold text-slate-700 hover:border-emerald-500 hover:text-emerald-700 dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-200 dark:hover:border-emerald-500 dark:hover:text-emerald-300 transition-colors"
        >
          <FileText className="h-3.5 w-3.5" />
          <span>Забрать КП (.docx) этого расчёта в Telegram</span>
        </a>
      </div>

      {/* Results & Chart */}
      <div className="space-y-5 lg:col-span-7">
        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/50 dark:text-rose-300">
            {error}
          </div>
        )}

        {/* KPI Cards */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="card-surface rounded-2xl p-4">
            <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Чистая себестоимость</div>
            <div className="mt-1 text-xl font-bold tabular-nums text-emerald-700 dark:text-emerald-400">
              {r ? fmtRub(r.net_cost_rub) : '—'}
            </div>
            <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
              {r?.deductible ? 'После вычета НДС 22%' : 'НДС включён в Дт 41'}
            </div>
          </div>

          <div className="card-surface rounded-2xl p-4">
            <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Cash-out (денежный отток)</div>
            <div className="mt-1 text-xl font-bold tabular-nums text-slate-900 dark:text-white">
              {r ? fmtRub(r.cash_out_rub) : '—'}
            </div>
            <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
              Товар по ЦБ: {r ? fmtMln(r.goods_rub) + ' ₽' : '—'}
            </div>
          </div>

          <div className="card-surface rounded-2xl p-4">
            <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Невозврат на платёж</div>
            <div className="mt-1 text-xl font-bold tabular-nums text-blue-700 dark:text-blue-400">
              {r ? fmtPct(r.pay_infra_pct) : '—'}
            </div>
            <div className="mt-1 flex items-center gap-1 text-[11px] text-slate-500 dark:text-slate-400">
              {r?.need_unk ? (
                <span className="text-amber-600 dark:text-amber-400 font-medium">УНК обязателен (≥ 3 млн ₽)</span>
              ) : (
                <span>УНК не требуется</span>
              )}
            </div>
          </div>
        </div>

        {/* Comparison Chart */}
        {chartData.length > 0 && (
          <div className="card-surface rounded-2xl p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">Сравнение 4 официальных каналов (чистая себестоимость)</h3>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Режим: {data?.tax_label} · курс ЦБ {data?.rates_date} ({data?.fx_rate.toFixed(4)} ₽)
                </p>
              </div>
              <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
                Зелёный = оптимум
              </span>
            </div>
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} layout="vertical" margin={{ top: 4, right: 20, left: 8, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke={dark ? '#1f2937' : '#e2e8f0'} horizontal={false} />
                  <XAxis
                    type="number"
                    tickFormatter={(v) => `${(v / 1_000_000).toFixed(1)}M`}
                    tick={{ fontSize: 11, fill: dark ? '#94a3b8' : '#64748b' }}
                    domain={['dataMin - 150000', 'dataMax + 100000']}
                  />
                  <YAxis
                    type="category"
                    dataKey="name"
                    width={145}
                    tick={{ fontSize: 11, fill: dark ? '#e2e8f0' : '#334155' }}
                  />
                  <Tooltip
                    formatter={(value: number) => [fmtRub(value), 'Себестоимость']}
                    contentStyle={{
                      backgroundColor: dark ? '#0f172a' : '#ffffff',
                      borderColor: dark ? '#334155' : '#e2e8f0',
                      borderRadius: '12px',
                      fontSize: '12px',
                    }}
                  />
                  <Bar dataKey="netCost" radius={[0, 8, 8, 0]} barSize={24}>
                    {chartData.map((entry, idx) => (
                      <Cell key={idx} fill={entry.netCost === minNet ? '#059669' : dark ? '#3b82f6' : '#64748b'} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {/* Line-by-line table */}
        {r && (
          <div className="card-surface rounded-2xl p-5">
            <h3 className="mb-3 text-sm font-bold text-slate-900 dark:text-white">
              Структура расчёта ({data?.channel_label})
            </h3>
            <div className="divide-y divide-slate-100 text-xs dark:divide-slate-800">
              {[
                ['Товар по курсу ЦБ РФ', fmtRub(r.goods_rub)],
                ['Курсовой спред (FX)', fmtRub(r.spread_rub)],
                ['Комиссия канала (без НДС)', fmtRub(r.fee_net_rub)],
                ['НДС 22% на вознаграждение агента', fmtRub(r.agent_vat_rub)],
                ['Доставка до границы ЕАЭС', fmtRub(r.freight_rub)],
                ['Таможенная стоимость (Метод 1)', fmtRub(r.customs_value_rub)],
                [`Ввозная пошлина (${dutyPct}%)`, fmtRub(r.duty_rub)],
                [`Ввозной НДС (${r.import_vat_rate_pct}%, ${r.deductible ? 'вычет' : 'в себест.'})`, fmtRub(r.import_vat_rub)],
                ['Таможенный сбор (ПП РФ № 1638)', fmtRub(r.customs_fee_rub)],
              ].map(([k, v]) => (
                <div key={k} className="flex items-center justify-between py-2">
                  <span className="text-slate-600 dark:text-slate-400">{k}</span>
                  <span className="font-semibold tabular-nums text-slate-900 dark:text-slate-100">{v}</span>
                </div>
              ))}
            </div>

            {r.st40_delta_duty_rub > 0 && (
              <div className="mt-4 flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50/80 p-3 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/35 dark:text-amber-200">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                <div>
                  <b>Риск ст. 40 ТК ЕАЭС:</b> при неверной формулировке агентского договора ФТС может включить комиссию в ТС →
                  доначисление <b>+{fmtRub(r.st40_delta_duty_rub)}</b> пошлины и <b>+{fmtRub(r.st40_delta_vat_rub)}</b> НДС.
                  Используйте нашу защитную оговорку (ВС РФ № 303-ЭС26-8542).
                </div>
              </div>
            )}

            <div className="mt-3 flex items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
              {r.deductible ? (
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
              ) : (
                <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />
              )}
              <span>Все формулы синхронизированы с Telegram-ботом @Vedboten_bot и нормами 2026 г.</span>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
