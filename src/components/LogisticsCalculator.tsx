import { useEffect, useState } from 'react'
import { ArrowRight, Award, Building2, FileSignature, FileText, Loader2, Package, ShieldCheck, Ship, TrendingUp } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { buildBotQuoteDeepLink, fetchLogistics, fetchPartnersQuote } from '../lib/api'
import { fmtPct, fmtRub } from '../lib/format'
import { hapticTap } from '../lib/telegram'
import type {
  CargoProfile,
  Currency,
  LeadContext,
  LogisticsResponse,
  PartnerQuoteItem,
  SignPrefill,
  UnitEconPrefill,
} from '../types'

interface LogisticsCalculatorProps {
  dark: boolean
  profiles: Record<string, CargoProfile>
  onRequestLead: (ctx: LeadContext) => void
  onPickPartnerForSign?: (prefill: SignPrefill) => void
  onOpenUnitEcon?: (prefill: UnitEconPrefill) => void
}

export function LogisticsCalculator({
  dark,
  profiles,
  onRequestLead,
  onPickPartnerForSign,
  onOpenUnitEcon,
}: LogisticsCalculatorProps) {
  const [amount, setAmount] = useState<number>(500000)
  const [currency, setCurrency] = useState<Currency>('CNY')
  const [weightKg, setWeightKg] = useState<number>(1500)
  const [volumeM3, setVolumeM3] = useState<number>(6)
  const [units, setUnits] = useState<number>(1000)
  const [dutyPct, setDutyPct] = useState<number>(10)
  const [taxMode, setTaxMode] = useState<'osno22' | 'usn_exempt'>('osno22')
  const [isRadio, setIsRadio] = useState<boolean>(false)
  const [requiresCz, setRequiresCz] = useState<boolean>(false)

  const [data, setData] = useState<LogisticsResponse | null>(null)
  const [partnerQuotes, setPartnerQuotes] = useState<PartnerQuoteItem[]>([])
  const [loading, setLoading] = useState<boolean>(false)

  const applyProfile = (key: string) => {
    const p = profiles[key]
    if (!p) return
    hapticTap('light')
    setCurrency('CNY')
    setAmount(p.amount_cny)
    setWeightKg(p.weight_kg)
    setVolumeM3(p.volume_m3)
    setUnits(p.units)
    setDutyPct(p.duty_pct)
    setIsRadio(p.is_radioelectronics)
    setRequiresCz(p.requires_cz)
  }

  useEffect(() => {
    let active = true
    const timer = setTimeout(async () => {
      setLoading(true)
      try {
        const payload = {
          amount,
          currency,
          weight_kg: weightKg,
          volume_m3: volumeM3,
          units,
          duty_pct: dutyPct,
          tax_mode: taxMode,
          is_radioelectronics: isRadio,
          requires_cz: requiresCz,
        }
        const [res, pRes] = await Promise.all([
          fetchLogistics(payload),
          fetchPartnersQuote({ ...payload, route: 'direct_rail' }).catch(() => null),
        ])
        if (active) {
          setData(res)
          if (pRes?.ok && Array.isArray(pRes.quotes)) {
            setPartnerQuotes(pRes.quotes)
          }
        }
      } finally {
        if (active) setLoading(false)
      }
    }, 240)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [amount, currency, weightKg, volumeM3, units, dutyPct, taxMode, isRadio, requiresCz])

  const routes = data?.routes || []
  const best = routes.find((r) => r.route === data?.recommended_route) || routes[0]

  return (
    <div className="space-y-5">
      {/* Quick Presets */}
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-slate-500 dark:text-slate-400 mr-1">Эталонные партии:</span>
        {Object.entries(profiles).map(([key, p]) => (
          <button
            key={key}
            type="button"
            onClick={() => applyProfile(key)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-emerald-500 hover:text-emerald-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:border-emerald-500 dark:hover:text-emerald-300 transition-colors cursor-pointer"
          >
            <Package className="h-3.5 w-3.5 text-emerald-600" />
            {p.short}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Form */}
        <div className="card-surface rounded-2xl p-5 lg:col-span-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-base font-bold text-slate-900 dark:text-white">
              <Ship className="h-4.5 w-4.5 text-blue-600 dark:text-blue-400" />
              Параметры груза
            </h2>
            {loading && <Loader2 className="h-4 w-4 animate-spin text-blue-600" />}
          </div>

          <div className="grid grid-cols-3 gap-2">
            <div className="col-span-2">
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">Сумма товара</label>
              <input
                type="number"
                min={100}
                value={amount}
                onChange={(e) => setAmount(Math.max(100, Number(e.target.value) || 0))}
                className="input-field tabular-nums font-semibold"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">Валюта</label>
              <select
                value={currency}
                onChange={(e) => setCurrency(e.target.value as Currency)}
                className="input-field"
              >
                <option value="CNY">CNY</option>
                <option value="USD">USD</option>
                <option value="EUR">EUR</option>
                <option value="RUB">RUB</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2.5">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">Вес (кг)</label>
              <input
                type="number"
                min={1}
                value={weightKg}
                onChange={(e) => setWeightKg(Math.max(1, Number(e.target.value) || 1))}
                className="input-field tabular-nums"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">Объём (м³)</label>
              <input
                type="number"
                min={0.1}
                step={0.5}
                value={volumeM3}
                onChange={(e) => setVolumeM3(Math.max(0.1, Number(e.target.value) || 0.1))}
                className="input-field tabular-nums"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">Штук</label>
              <input
                type="number"
                min={1}
                value={units}
                onChange={(e) => setUnits(Math.max(1, Number(e.target.value) || 1))}
                className="input-field tabular-nums"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">Пошлина (%)</label>
              <input
                type="number"
                min={0}
                max={100}
                value={dutyPct}
                onChange={(e) => setDutyPct(Math.max(0, Math.min(100, Number(e.target.value) || 0)))}
                className="input-field tabular-nums"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">Налоговый режим</label>
              <div className="grid grid-cols-2 gap-1.5 pt-0.5">
                {(['osno22', 'usn_exempt'] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setTaxMode(m)}
                    className={`rounded-xl py-2.5 text-xs font-semibold cursor-pointer ${
                      taxMode === m
                        ? 'bg-emerald-600 text-white'
                        : 'border border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
                    }`}
                  >
                    {m === 'osno22' ? 'ОСНО 22%' : 'УСН (б/в)'}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Checkboxes */}
          <div className="space-y-2 pt-1">
            <label className="flex items-center gap-2.5 text-xs text-slate-700 dark:text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={isRadio}
                onChange={(e) => setIsRadio(e.target.checked)}
                className="h-4 w-4 rounded accent-emerald-600"
              />
              <span>Радиоэлектроника (фикс. сбор ПП РФ № 1638 = <b>73 860 ₽</b>)</span>
            </label>
            <label className="flex items-center gap-2.5 text-xs text-slate-700 dark:text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={requiresCz}
                onChange={(e) => setRequiresCz(e.target.checked)}
                className="h-4 w-4 rounded accent-emerald-600"
              />
              <span>Обязательная маркировка «Честный ЗНАК» (0,61 ₽/код + стикер)</span>
            </label>
          </div>

          <button
            type="button"
            onClick={() => {
              hapticTap('medium')
              onRequestLead({
                amount,
                currency,
                tax_mode: taxMode,
                summary: `Доставка 5 маршрутов: ${amount.toLocaleString('ru-RU')} ${currency}, ${weightKg} кг, ${volumeM3} м³, оптимум ${best?.short || ''}`,
              })
            }}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 py-3 text-sm font-semibold text-white hover:bg-slate-800 dark:bg-emerald-600 dark:hover:bg-emerald-500 transition-colors cursor-pointer"
          >
            <span>Запросить точную ставку перевозчика</span>
            <ArrowRight className="h-4 w-4" />
          </button>

          <a
            href={buildBotQuoteDeepLink({
              currency,
              amount,
              taxMode,
              dutyPct,
              freightRub: best ? Math.round(best.freight_pre_border_rub) : 400000,
            })}
            target="_blank"
            rel="noopener noreferrer"
            className="flex w-full items-center justify-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-semibold text-slate-700 hover:border-emerald-500 hover:text-emerald-700 dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-200 dark:hover:border-emerald-500 dark:hover:text-emerald-300 transition-colors"
          >
            <FileText className="h-3.5 w-3.5" />
            <span>Скачать КП (.docx) по этой партии в Telegram</span>
          </a>
        </div>

        {/* Results */}
        <div className="space-y-5 lg:col-span-7">
          {best && (
            <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-4 dark:border-emerald-900/60 dark:bg-emerald-950/30">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Award className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
                  <div>
                    <div className="text-xs font-medium text-emerald-800 dark:text-emerald-300">
                      Оптимальный маршрут ({best.days_range})
                    </div>
                    <div className="text-base font-bold text-slate-900 dark:text-white">{best.name}</div>
                  </div>
                </div>
                <div className="text-right">
                  <div className="text-lg font-bold tabular-nums text-emerald-700 dark:text-emerald-400">
                    {fmtRub(best.net_landed_cost_rub)}
                  </div>
                  <div className="text-[11px] tabular-nums text-slate-600 dark:text-slate-400">
                    +{fmtPct(best.overhead_pct, 1)} к товару · {fmtRub(best.cost_per_kg_rub)}/кг · {fmtRub(best.cost_per_unit_rub)}/шт.
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Chart */}
          {routes.length > 0 && (
            <div className="card-surface rounded-2xl p-5">
              <h3 className="mb-3 text-sm font-bold text-slate-900 dark:text-white">
                Полный Landed Cost по 5 официальным маршрутам
              </h3>
              <div className="h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={routes} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke={dark ? '#1f2937' : '#e2e8f0'} vertical={false} />
                    <XAxis dataKey="short" tick={{ fontSize: 11, fill: dark ? '#cbd5e1' : '#334155' }} />
                    <YAxis
                      tickFormatter={(v) => `${(v / 1_000_000).toFixed(1)}M`}
                      tick={{ fontSize: 11, fill: dark ? '#94a3b8' : '#64748b' }}
                    />
                    <Tooltip
                      formatter={(val: number) => [fmtRub(val), 'Чистая себестоимость']}
                      contentStyle={{
                        backgroundColor: dark ? '#0f172a' : '#ffffff',
                        borderColor: dark ? '#334155' : '#e2e8f0',
                        borderRadius: '12px',
                        fontSize: '12px',
                      }}
                    />
                    <Bar dataKey="net_landed_cost_rub" radius={[8, 8, 0, 0]} maxBarSize={48}>
                      {routes.map((entry) => (
                        <Cell
                          key={entry.route}
                          fill={entry.route === data?.recommended_route ? '#059669' : dark ? '#3b82f6' : '#64748b'}
                        />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          {/* Detailed Route Cards */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {routes.map((rt) => {
              const isBest = rt.route === data?.recommended_route
              return (
                <div
                  key={rt.route}
                  className={`card-surface rounded-2xl p-4 ${
                    isBest ? 'ring-2 ring-emerald-500/70' : ''
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-xs font-bold text-slate-900 dark:text-white">{rt.short}</div>
                      <div className="text-[11px] text-slate-500 dark:text-slate-400">{rt.days_range}</div>
                    </div>
                    <span
                      className={`rounded-lg px-2 py-0.5 text-[11px] font-semibold tabular-nums ${
                        isBest
                          ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300'
                          : 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300'
                      }`}
                    >
                      +{fmtPct(rt.overhead_pct, 1)}
                    </span>
                  </div>
                  <div className="mt-2.5 text-base font-bold tabular-nums text-slate-900 dark:text-white">
                    {fmtRub(rt.net_landed_cost_rub)}
                  </div>
                  <div className="mt-2 space-y-1 text-[11px] text-slate-600 dark:text-slate-400 tabular-nums">
                    <div className="flex justify-between">
                      <span>Фрахт (до ЕАЭС {fmtRub(rt.freight_pre_border_rub)})</span>
                      <b>{fmtRub(rt.freight_total_rub)}</b>
                    </div>
                    <div className="flex justify-between">
                      <span>Пошлина + сбор ПП № 1638</span>
                      <b>{fmtRub(rt.duty_rub + rt.customs_fee_rub)}</b>
                    </div>
                    <div className="flex justify-between">
                      <span>На 1 кг / 1 шт.</span>
                      <b>
                        {fmtRub(rt.cost_per_kg_rub)} / {fmtRub(rt.cost_per_unit_rub)}
                      </b>
                    </div>
                    {rt.is_eaeu_transit && (
                      <div className="pt-1 text-[10px] text-amber-700 dark:text-amber-400">
                        СПОТ (ФЗ № 101-ФЗ): ОП НДС {fmtRub(rt.spot_security_deposit_rub)} за 2 дн. до границы (КБК {data?.spot_kbk})
                      </div>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      </div>

      {/* 5 Export Partners Shortlist Comparison */}
      {partnerQuotes.length > 0 && (
        <div className="card-surface rounded-2xl p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                <Building2 className="h-4.5 w-4.5 text-emerald-600 dark:text-emerald-400" />
                Шорт-лист 5 экспорт-партнёров КНР (выкуп 1688/фабрика + экспортная лицензия КНР + белая таможня РФ)
              </h3>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Сравнение полной белой себестоимости с учётом комиссии выкупа, спреда конвертации, экспортных документов КНР и брокерского оформления ДТ.
              </p>
            </div>
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
              <ShieldCheck className="h-3.5 w-3.5" />
              Прямой ЖД + ФТС РФ
            </span>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {partnerQuotes.map((pq) => (
              <div
                key={pq.partner_id}
                className={`rounded-2xl border p-4 flex flex-col justify-between gap-3 transition-all ${
                  pq.is_best_net
                    ? 'border-emerald-500 bg-emerald-50/40 ring-1 ring-emerald-500/40 dark:border-emerald-500/70 dark:bg-emerald-950/20'
                    : 'border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900/70'
                }`}
              >
                <div className="space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-1.5 text-xs font-bold text-slate-900 dark:text-white">
                        <span>{pq.rank}. {pq.name}</span>
                        {pq.is_best_net && (
                          <span className="rounded-md bg-emerald-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                            Мин. цена
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500 dark:text-slate-400">{pq.fts_license}</div>
                    </div>
                    <span className="rounded-lg bg-slate-100 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                      +{fmtPct(pq.overhead_pct, 1)}
                    </span>
                  </div>

                  <div className="text-[11px] text-slate-600 dark:text-slate-300">
                    <div><b>Хабы КНР:</b> {pq.cn_hubs}</div>
                    <div className="mt-0.5 text-slate-500 dark:text-slate-400">{pq.best_for}</div>
                  </div>

                  <div className="rounded-xl bg-slate-50 p-2.5 text-[11px] space-y-1 tabular-nums dark:bg-slate-950/60">
                    <div className="flex justify-between text-slate-900 dark:text-white">
                      <span className="font-semibold">Чистая себестоимость:</span>
                      <b className="text-sm">{fmtRub(pq.net_landed_cost_rub)}</b>
                    </div>
                    <div className="flex justify-between text-slate-600 dark:text-slate-400">
                      <span>Cash Out (живые деньги):</span>
                      <b>{fmtRub(pq.cash_out_rub)}</b>
                    </div>
                    <div className="flex justify-between text-slate-600 dark:text-slate-400">
                      <span>Выкуп {pq.buyout_fee_pct}% + спред {pq.fx_spread_pct}%:</span>
                      <b>{fmtRub(pq.buyout_fee_rub + pq.fx_spread_rub)}</b>
                    </div>
                    <div className="flex justify-between text-slate-600 dark:text-slate-400">
                      <span>Брокер РФ + экспорт КНР:</span>
                      <b>{fmtRub(pq.broker_fee_rub + pq.cn_export_doc_rub)}</b>
                    </div>
                    <div className="flex justify-between text-slate-600 dark:text-slate-400">
                      <span>На 1 шт. / 1 кг:</span>
                      <b>{fmtRub(pq.cost_per_unit_rub)} / {fmtRub(pq.cost_per_kg_rub)}</b>
                    </div>
                    {pq.below_min_order && (
                      <div className="pt-1 text-[10px] font-medium text-amber-700 dark:text-amber-400">
                        ⚠️ Партия ниже ориентира мин. заказа (${pq.min_order_usd.toLocaleString('ru-RU')})
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1.5 pt-1">
                  {onOpenUnitEcon && (
                    <button
                      type="button"
                      onClick={() => {
                        hapticTap('light')
                        onOpenUnitEcon({
                          netCostPerUnit: pq.cost_per_unit_rub,
                          cashPerUnit: pq.cash_out_rub / Math.max(1, units),
                          units,
                          taxMode,
                          partnerId: pq.partner_id,
                          partnerName: pq.name,
                          amount,
                          currency,
                          dealAmountRub: pq.goods_rub,
                          commissionRub: pq.vedboten_revshare_rub,
                        })
                      }}
                      className="inline-flex items-center justify-center gap-1 rounded-xl border border-purple-200 bg-purple-50/70 px-2.5 py-2 text-[11px] font-semibold text-purple-800 hover:bg-purple-100 dark:border-purple-900/60 dark:bg-purple-950/30 dark:text-purple-300 transition-colors cursor-pointer"
                    >
                      <TrendingUp className="h-3.5 w-3.5" />
                      WB/Ozon
                    </button>
                  )}
                  {onPickPartnerForSign && (
                    <button
                      type="button"
                      onClick={() => {
                        hapticTap('medium')
                        onPickPartnerForSign({
                          partnerId: pq.partner_id,
                          amount,
                          currency,
                          taxMode,
                        })
                      }}
                      className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-xl bg-slate-900 px-3 py-2 text-[11px] font-semibold text-white hover:bg-slate-800 dark:bg-emerald-600 dark:hover:bg-emerald-700 transition-colors cursor-pointer"
                    >
                      <FileSignature className="h-3.5 w-3.5" />
                      На ЭЦП
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      hapticTap('light')
                      onRequestLead({
                        amount,
                        currency,
                        tax_mode: taxMode,
                        partner_name: pq.name,
                        deal_amount_rub: pq.goods_rub,
                        commission_rub: pq.vedboten_revshare_rub,
                        summary: `Экспорт-партнёр КНР: ${pq.name} (${pq.fts_license}) · ${amount} ${currency}, ${weightKg} кг, ${volumeM3} м³ · Чистая ${fmtRub(pq.net_landed_cost_rub)}`,
                      })
                    }}
                    className="inline-flex items-center justify-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[11px] font-semibold text-slate-700 hover:border-emerald-500 hover:text-emerald-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 transition-colors cursor-pointer"
                  >
                    Заявка
                    <ArrowRight className="h-3 w-3" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
