import { useEffect, useState } from 'react'
import {
  ArrowRight,
  Award,
  Box,
  Download,
  FileSignature,
  KeyRound,
  Loader2,
  Lock,
  ShoppingBag,
  TrendingUp,
} from 'lucide-react'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { fetchFboPackingList, fetchMarketplaceReadOnly, fetchUnitEconomics } from '../lib/api'
import { fmtPct, fmtRub } from '../lib/format'
import { hapticTap } from '../lib/telegram'
import { PriceIntelligencePanel } from './PriceIntelligencePanel'
import { Wave3CzAndCards } from './Wave3CzAndCards'
import type {
  CzProductGroup,
  FboPackingResult,
  FboWarehouse,
  LeadContext,
  MarketplaceSkuInfo,
  MpCategoryTariff,
  SignPrefill,
  TaxMode,
  UnitEconPrefill,
  UnitEconResponse,
} from '../types'

interface Props {
  dark: boolean
  prefill?: UnitEconPrefill | null
  mpCategories?: MpCategoryTariff[]
  fboWarehouses?: FboWarehouse[]
  czGroups?: CzProductGroup[]
  onRequestLead: (ctx: LeadContext) => void
  onOpenEsign?: (prefill: SignPrefill) => void
}

function suggestRetail(cost: number): number {
  const raw = Math.max(290, cost * 3.2)
  return raw < 1000 ? Math.round(raw / 10) * 10 : Math.round(raw / 50) * 50
}

function triggerXlsxDownload(b64: string, filename: string) {
  const binary = window.atob(b64)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)
  const blob = new Blob([bytes], {
    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 4000)
}

export function UnitEconomicsCalculator({
  dark,
  prefill,
  mpCategories = [],
  fboWarehouses = [],
  czGroups = [],
  onRequestLead,
  onOpenEsign,
}: Props) {
  const [netCost, setNetCost] = useState<number>(prefill?.netCostPerUnit || 420)
  const [cashCost, setCashCost] = useState<number>(prefill?.cashPerUnit || 495)
  const [retailPrice, setRetailPrice] = useState<number>(suggestRetail(prefill?.netCostPerUnit || 420))
  const [units, setUnits] = useState<number>(prefill?.units || 1000)
  const [taxMode, setTaxMode] = useState<TaxMode>(prefill?.taxMode || 'osno22')
  const [buyoutPct, setBuyoutPct] = useState<number>(85)
  const [drrPct, setDrrPct] = useState<number>(8)
  const [commOverride, setCommOverride] = useState<string>('')
  const [selectedCat, setSelectedCat] = useState<string>('')

  const [data, setData] = useState<UnitEconResponse | null>(null)
  const [loading, setLoading] = useState<boolean>(false)

  // Read-Only Marketplace API Sync (ключи НИКОГДА не сохраняются)
  const [showApiSync, setShowApiSync] = useState<boolean>(false)
  const [apiMp, setApiMp] = useState<'ozon' | 'wb'>('ozon')
  const [ozonClientId, setOzonClientId] = useState<string>('')
  const [apiKey, setApiKey] = useState<string>('')
  const [apiLoading, setApiLoading] = useState<boolean>(false)
  const [apiError, setApiError] = useState<string>('')
  const [liveSkus, setLiveSkus] = useState<MarketplaceSkuInfo[]>([])

  // FBO Packing List for China Warehouse (.xlsx)
  const [skuTitle, setSkuTitle] = useState<string>('Товар из КНР (1688)')
  const [vendorCode, setVendorCode] = useState<string>('SKU-CN-001')
  const [barcode, setBarcode] = useState<string>('4600000000017')
  const [warehouseId, setWarehouseId] = useState<string>('wb_koledino')
  const [unitsPerBox, setUnitsPerBox] = useState<number>(50)
  const [boxL, setBoxL] = useState<number>(60)
  const [boxW, setBoxW] = useState<number>(40)
  const [boxH, setBoxH] = useState<number>(40)
  const [boxKg, setBoxKg] = useState<number>(12)
  const [requiresCz, setRequiresCz] = useState<boolean>(false)
  const [fboResult, setFboResult] = useState<FboPackingResult | null>(null)
  const [downloadingXlsx, setDownloadingXlsx] = useState<boolean>(false)

  useEffect(() => {
    if (!prefill) return
    const nc = Math.max(1, Number(prefill.netCostPerUnit.toFixed(2)))
    const cc = Math.max(1, Number((prefill.cashPerUnit || prefill.netCostPerUnit).toFixed(2)))
    setNetCost(nc)
    setCashCost(cc)
    setRetailPrice(prefill.retailPrice && prefill.retailPrice > 0 ? prefill.retailPrice : suggestRetail(nc))
    setUnits(Math.max(1, prefill.units))
    setTaxMode(prefill.taxMode || 'osno22')
  }, [prefill])

  useEffect(() => {
    let active = true
    const timer = setTimeout(async () => {
      setLoading(true)
      try {
        const res = await fetchUnitEconomics({
          retail_price_rub: retailPrice,
          net_landed_cost_per_unit_rub: netCost,
          cash_out_per_unit_rub: cashCost,
          units,
          tax_mode: taxMode,
          buyout_pct: buyoutPct,
          drr_pct: drrPct,
          commission_override_pct: commOverride.trim() ? Number(commOverride) : undefined,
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
  }, [retailPrice, netCost, cashCost, units, taxMode, buyoutPct, drrPct, commOverride])

  useEffect(() => {
    let active = true
    const timer = setTimeout(async () => {
      try {
        const res = await fetchFboPackingList({
          sku_title: skuTitle,
          vendor_code: vendorCode,
          barcode,
          partner_name: prefill?.partnerName || 'WhiteRoute (ООО «ВАЙТРОАД»)',
          warehouse_id: warehouseId,
          total_units: units,
          units_per_box: unitsPerBox,
          box_length_cm: boxL,
          box_width_cm: boxW,
          box_height_cm: boxH,
          box_gross_kg: boxKg,
          requires_cz: requiresCz,
          include_xlsx: false,
        })
        if (active && res.ok) setFboResult(res.packing)
      } catch {
        // ignore transient error
      }
    }, 260)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [skuTitle, vendorCode, barcode, warehouseId, units, unitsPerBox, boxL, boxW, boxH, boxKg, requiresCz, prefill])

  const applyCategory = (catId: string) => {
    setSelectedCat(catId)
    const c = mpCategories.find((x) => x.id === catId)
    if (!c) return
    hapticTap('light')
    setBuyoutPct(c.buyout_pct)
    setDrrPct(c.drr_pct)
    setCommOverride(String(c.wb_comm))
    setRequiresCz(c.cz_required)
  }

  const handleFetchLiveSkus = async () => {
    setApiError('')
    setApiLoading(true)
    try {
      const res = await fetchMarketplaceReadOnly({
        marketplace: apiMp,
        api_key: apiKey,
        client_id: ozonClientId,
        limit: 12,
      })
      setLiveSkus(res.skus || [])
      if (!res.skus?.length) {
        setApiError('Кабинет ответил успешно, но активных SKU не найдено.')
      }
    } catch (e: unknown) {
      setApiError(e instanceof Error ? e.message : 'Ошибка обращения к API маркетплейса')
    } finally {
      setApiLoading(false)
    }
  }

  const applyLiveSku = (sku: MarketplaceSkuInfo) => {
    hapticTap('medium')
    if (sku.retail_price_rub > 0) setRetailPrice(sku.retail_price_rub)
    if (sku.commission_fbo_pct) setCommOverride(String(sku.commission_fbo_pct))
    if (sku.title) setSkuTitle(sku.title)
    if (sku.vendor_code) setVendorCode(sku.vendor_code)
    if (sku.barcode) setBarcode(sku.barcode)
    setWarehouseId(sku.marketplace === 'ozon' ? 'ozon_khorugvino' : 'wb_koledino')
  }

  const handleDownloadFboXlsx = async () => {
    hapticTap('medium')
    setDownloadingXlsx(true)
    try {
      const res = await fetchFboPackingList({
        sku_title: skuTitle,
        vendor_code: vendorCode,
        barcode,
        partner_name: prefill?.partnerName || 'WhiteRoute (ООО «ВАЙТРОАД»)',
        warehouse_id: warehouseId,
        total_units: units,
        units_per_box: unitsPerBox,
        box_length_cm: boxL,
        box_width_cm: boxW,
        box_height_cm: boxH,
        box_gross_kg: boxKg,
        requires_cz: requiresCz,
        include_xlsx: true,
      })
      if (res.ok && res.xlsx_base64 && res.filename) {
        triggerXlsxDownload(res.xlsx_base64, res.filename)
      }
    } finally {
      setDownloadingXlsx(false)
    }
  }

  const results = data?.results || []
  const best = results[0]

  return (
    <div className="space-y-5">
      {prefill?.partnerName && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 text-xs dark:border-emerald-900/60 dark:bg-emerald-950/30">
          <div className="text-emerald-900 dark:text-emerald-200">
            <b>Связка с белым импортом КНР:</b> себестоимость подтянута из расчёта партнёра{' '}
            <b>{prefill.partnerName}</b> ({fmtRub(prefill.netCostPerUnit)}/шт. чистая · {prefill.units.toLocaleString('ru-RU')} шт.)
          </div>
          {onOpenEsign && prefill.partnerId && (
            <button
              type="button"
              onClick={() => {
                hapticTap('medium')
                onOpenEsign({
                  partnerId: prefill.partnerId,
                  amount: prefill.amount,
                  currency: prefill.currency,
                  taxMode,
                })
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-emerald-700 cursor-pointer"
            >
              <FileSignature className="h-3.5 w-3.5" />
              Запустить партию по ЭЦП
            </button>
          )}
        </div>
      )}

      {/* Read-Only API Sync Bar (Wave 2) */}
      <div className="card-surface rounded-2xl p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <KeyRound className="h-4 w-4 text-blue-600 dark:text-blue-400" />
            <span className="text-xs font-bold text-slate-900 dark:text-white">
              Тарифы WB / Ozon 2026: быстрая категория или Read-Only API кабинета
            </span>
          </div>
          <button
            type="button"
            onClick={() => setShowApiSync((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-blue-200 bg-blue-50/70 px-3 py-1.5 text-[11px] font-semibold text-blue-800 hover:bg-blue-100 dark:border-blue-900/60 dark:bg-blue-950/30 dark:text-blue-300 cursor-pointer"
          >
            <Lock className="h-3 w-3" />
            {showApiSync ? 'Скрыть Read-Only API' : 'Подтянуть реальные SKU из Ozon / WB (Read-Only)'}
          </button>
        </div>

        {mpCategories.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] text-slate-500 dark:text-slate-400">Категория 2026:</span>
            <select
              value={selectedCat}
              onChange={(e) => applyCategory(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
            >
              <option value="">— Выберите категорию для автоподстановки комиссий и выкупа —</option>
              {mpCategories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} (WB {c.wb_comm}% / Ozon {c.ozon_comm}% · выкуп {c.buyout_pct}%{c.cz_required ? ' · ЧЗ' : ''})
                </option>
              ))}
            </select>
          </div>
        )}

        {showApiSync && (
          <div className="rounded-xl border border-blue-200/80 bg-blue-50/40 p-3.5 space-y-3 dark:border-blue-900/50 dark:bg-blue-950/20">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-blue-900 dark:text-blue-300">
              <span>
                🔒 <b>Безопасный режим Read-Only:</b> токен используется только в памяти текущего запроса и <b>не сохраняется</b> в БД/логах.
              </span>
              <div className="flex gap-1.5">
                {(['ozon', 'wb'] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setApiMp(m)}
                    className={`rounded-lg px-2.5 py-1 text-[11px] font-bold cursor-pointer ${
                      apiMp === m
                        ? 'bg-blue-600 text-white'
                        : 'border border-blue-200 bg-white text-blue-800 dark:border-blue-800 dark:bg-slate-900 dark:text-blue-300'
                    }`}
                  >
                    {m === 'ozon' ? 'Ozon Seller' : 'Wildberries'}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {apiMp === 'ozon' && (
                <input
                  value={ozonClientId}
                  onChange={(e) => setOzonClientId(e.target.value)}
                  placeholder="Ozon Client-Id (число)"
                  className="input-field text-xs"
                />
              )}
              <input
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={apiMp === 'ozon' ? 'Ozon Read-Only Api-Key' : 'WB Read-Only API токен (Контент/Тарифы)'}
                className={`input-field text-xs ${apiMp === 'wb' ? 'sm:col-span-2' : ''}`}
              />
              <button
                type="button"
                disabled={apiLoading || !apiKey.trim()}
                onClick={handleFetchLiveSkus}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-blue-600 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50 cursor-pointer"
              >
                {apiLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <KeyRound className="h-3.5 w-3.5" />}
                Загрузить SKU
              </button>
            </div>

            {apiError && <div className="text-xs font-medium text-rose-600 dark:text-rose-400">{apiError}</div>}

            {liveSkus.length > 0 && (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {liveSkus.map((sku) => (
                  <button
                    key={`${sku.marketplace}-${sku.sku_id}`}
                    type="button"
                    onClick={() => applyLiveSku(sku)}
                    className="rounded-xl border border-slate-200 bg-white p-2.5 text-left text-[11px] hover:border-blue-500 dark:border-slate-700 dark:bg-slate-900 cursor-pointer"
                  >
                    <div className="font-bold text-slate-900 dark:text-white truncate">{sku.title}</div>
                    <div className="text-slate-500 dark:text-slate-400">
                      Арт: {sku.vendor_code || sku.sku_id} · Комис: {sku.commission_fbo_pct ?? '—'}%
                      {sku.retail_price_rub > 0 ? ` · ${fmtRub(sku.retail_price_rub)}` : ''}
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Form */}
        <div className="card-surface rounded-2xl p-5 lg:col-span-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-base font-bold text-slate-900 dark:text-white">
              <ShoppingBag className="h-4.5 w-4.5 text-purple-600 dark:text-purple-400" />
              Параметры SKU (WB / Ozon 2026)
            </h2>
            {loading && <Loader2 className="h-4 w-4 animate-spin text-purple-600" />}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Розничная цена (₽)
              </label>
              <input
                type="number"
                min={10}
                value={retailPrice}
                onChange={(e) => setRetailPrice(Math.max(10, Number(e.target.value) || 0))}
                className="input-field tabular-nums font-bold"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Партия (шт.)
              </label>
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
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Белая себест. (₽/шт.)
              </label>
              <input
                type="number"
                min={1}
                step="0.5"
                value={netCost}
                onChange={(e) => {
                  const v = Math.max(1, Number(e.target.value) || 1)
                  setNetCost(v)
                  if (cashCost < v) setCashCost(v)
                }}
                className="input-field tabular-nums"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Cash Out (₽/шт. для ROI)
              </label>
              <input
                type="number"
                min={1}
                step="0.5"
                value={cashCost}
                onChange={(e) => setCashCost(Math.max(1, Number(e.target.value) || 1))}
                className="input-field tabular-nums"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
              Налоговый режим селлера РФ (2026)
            </label>
            <select
              value={taxMode}
              onChange={(e) => setTaxMode(e.target.value as TaxMode)}
              className="input-field text-xs"
            >
              <option value="osno22">ОСНО: НДС 22% (с вычетом МП + импорта) + прибыль 25%</option>
              <option value="usn5">УСН 6% + НДС 5% (без вычета, выручка 20–272,5 млн)</option>
              <option value="usn7">УСН 6% + НДС 7% (без вычета, 272,5–490,5 млн)</option>
              <option value="usn_exempt">УСН 6% без НДС (≤ 20 млн ₽ в 2026)</option>
            </select>
          </div>

          <div className="grid grid-cols-3 gap-2.5">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Выкуп (%)
              </label>
              <input
                type="number"
                min={15}
                max={100}
                value={buyoutPct}
                onChange={(e) => setBuyoutPct(Math.min(100, Math.max(15, Number(e.target.value) || 85)))}
                className="input-field tabular-nums"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Реклама ДРР (%)
              </label>
              <input
                type="number"
                min={0}
                max={60}
                value={drrPct}
                onChange={(e) => setDrrPct(Math.min(60, Math.max(0, Number(e.target.value) || 0)))}
                className="input-field tabular-nums"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Комис. МП (%)
              </label>
              <input
                type="number"
                min={1}
                max={60}
                step="0.5"
                placeholder="авто"
                value={commOverride}
                onChange={(e) => setCommOverride(e.target.value)}
                className="input-field tabular-nums"
              />
            </div>
          </div>

          {best && (
            <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-3 text-[11px] space-y-1.5 dark:border-slate-800 dark:bg-slate-900/60">
              <div className="font-bold text-slate-800 dark:text-slate-200">
                Ценовые ориентиры ({best.short}):
              </div>
              <div className="flex justify-between tabular-nums">
                <span className="text-slate-500 dark:text-slate-400">Точка безубыточности (0%):</span>
                <b className="text-slate-900 dark:text-white">{fmtRub(best.breakeven_price_rub)}</b>
              </div>
              <div className="flex justify-between tabular-nums">
                <span className="text-slate-500 dark:text-slate-400">Целевая цена (маржа 25%):</span>
                <button
                  type="button"
                  onClick={() => setRetailPrice(Math.ceil(best.target_price_25pct_rub / 10) * 10)}
                  className="font-bold text-emerald-700 underline decoration-dotted hover:text-emerald-600 dark:text-emerald-400 cursor-pointer"
                >
                  {fmtRub(best.target_price_25pct_rub)} (применить)
                </button>
              </div>
            </div>
          )}

          <div className="flex flex-wrap gap-2 pt-1">
            {onOpenEsign && (
              <button
                type="button"
                onClick={() => {
                  hapticTap('medium')
                  onOpenEsign({
                    partnerId: prefill?.partnerId,
                    amount: prefill?.amount,
                    currency: prefill?.currency,
                    taxMode,
                  })
                }}
                className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-xl bg-slate-900 px-3.5 py-2.5 text-xs font-semibold text-white hover:bg-slate-800 dark:bg-emerald-600 dark:hover:bg-emerald-700 transition-colors cursor-pointer"
              >
                <FileSignature className="h-3.5 w-3.5" />
                Оформить поставку по ЭЦП
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                hapticTap('light')
                onRequestLead({
                  amount: prefill?.amount,
                  currency: prefill?.currency || 'CNY',
                  tax_mode: taxMode,
                  partner_name: prefill?.partnerName,
                  deal_amount_rub: prefill?.dealAmountRub || Math.round(cashCost * units),
                  commission_rub: prefill?.commissionRub || 0,
                  summary: `Юнит-экономика WB/Ozon: цена ${retailPrice} ₽, себест. ${netCost} ₽, ${units} шт. · лучшая модель ${best?.short || 'WB FBO'} (прибыль ${best ? fmtRub(best.net_profit_batch_rub) : '—'})`,
                })
              }}
              className="inline-flex items-center justify-center gap-1 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-xs font-semibold text-slate-700 hover:border-emerald-500 hover:text-emerald-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 transition-colors cursor-pointer"
            >
              Заявка
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Right: Results */}
        <div className="lg:col-span-7 space-y-4">
          {best && (
            <div
              className={`rounded-2xl border p-5 ${
                best.net_profit_per_unit_rub > 0
                  ? 'border-emerald-300/80 bg-gradient-to-br from-emerald-50/80 via-white to-purple-50/50 dark:border-emerald-800/70 dark:from-emerald-950/30 dark:via-slate-900 dark:to-purple-950/20'
                  : 'border-rose-300/80 bg-rose-50/60 dark:border-rose-900/70 dark:bg-rose-950/25'
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex items-center gap-1.5 rounded-full bg-white/90 px-2.5 py-1 text-[11px] font-bold text-slate-900 shadow-2xs dark:bg-slate-800 dark:text-white">
                  <Award className="h-3.5 w-3.5 text-emerald-600" />
                  Лучшая модель: {best.short}
                </div>
                <span className="text-xs font-semibold text-slate-600 dark:text-slate-300 tabular-nums">
                  Вложения (Cash): {fmtRub(best.batch_investment_cash_rub)}
                </span>
              </div>

              <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4 tabular-nums">
                <div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">Чистая прибыль / шт.</div>
                  <div
                    className={`text-xl font-extrabold ${
                      best.net_profit_per_unit_rub > 0
                        ? 'text-emerald-700 dark:text-emerald-400'
                        : 'text-rose-600 dark:text-rose-400'
                    }`}
                  >
                    {fmtRub(best.net_profit_per_unit_rub)}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">Прибыль с партии</div>
                  <div className="text-xl font-extrabold text-slate-900 dark:text-white">
                    {fmtRub(best.net_profit_batch_rub)}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">Чистая маржа</div>
                  <div className="text-xl font-extrabold text-purple-700 dark:text-purple-400">
                    {fmtPct(best.margin_pct, 1)}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">ROI на кэш</div>
                  <div className="text-xl font-extrabold text-blue-700 dark:text-blue-400">
                    {fmtPct(best.roi_pct, 0)}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Chart */}
          {results.length > 0 && (
            <div className="card-surface rounded-2xl p-4">
              <div className="mb-3 flex items-center gap-2 text-xs font-bold text-slate-700 dark:text-slate-200">
                <TrendingUp className="h-4 w-4 text-emerald-600" />
                Чистая прибыль на 1 шт. (₽): WB FBO / FBS vs Ozon FBO / FBS
              </div>
              <div className="h-48 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={results} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke={dark ? '#1e293b' : '#e2e8f0'} />
                    <XAxis dataKey="short" tick={{ fontSize: 11, fill: dark ? '#94a3b8' : '#475569' }} />
                    <YAxis tick={{ fontSize: 11, fill: dark ? '#94a3b8' : '#475569' }} />
                    <Tooltip
                      formatter={(val: number) => [fmtRub(val), 'Чистая прибыль / шт.']}
                      contentStyle={{
                        backgroundColor: dark ? '#0f172a' : '#ffffff',
                        borderColor: dark ? '#334155' : '#e2e8f0',
                        borderRadius: '12px',
                        fontSize: '12px',
                      }}
                    />
                    <Bar dataKey="net_profit_per_unit_rub" radius={[8, 8, 0, 0]} maxBarSize={52}>
                      {results.map((entry, i) => (
                        <Cell
                          key={entry.preset}
                          fill={
                            entry.net_profit_per_unit_rub <= 0
                              ? '#e11d48'
                              : i === 0
                                ? '#059669'
                                : entry.marketplace === 'Wildberries'
                                  ? '#9333ea'
                                  : '#2563eb'
                          }
                        />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          {/* 4 Detailed Cards */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {results.map((r, idx) => (
              <div
                key={r.preset}
                className={`card-surface rounded-2xl p-4 space-y-2 ${
                  idx === 0 && r.net_profit_per_unit_rub > 0 ? 'ring-2 ring-emerald-500/70' : ''
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-slate-900 dark:text-white">{r.short}</div>
                    <div className="text-[11px] text-slate-500 dark:text-slate-400">{r.scheme}</div>
                  </div>
                  <span
                    className={`rounded-lg px-2 py-0.5 text-[11px] font-bold tabular-nums ${
                      r.net_profit_per_unit_rub > 0
                        ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300'
                        : 'bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-300'
                    }`}
                  >
                    Маржа {fmtPct(r.margin_pct, 1)}
                  </span>
                </div>

                <div className="text-base font-extrabold tabular-nums text-slate-900 dark:text-white">
                  {fmtRub(r.net_profit_per_unit_rub)} / шт.{' '}
                  <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                    ({fmtRub(r.net_profit_batch_rub)} партия)
                  </span>
                </div>

                <div className="space-y-1 text-[11px] text-slate-600 dark:text-slate-400 tabular-nums">
                  <div className="flex justify-between">
                    <span>Комиссия МП ({r.commission_pct}%)</span>
                    <b>{fmtRub(r.commission_rub)}</b>
                  </div>
                  <div className="flex justify-between">
                    <span>Логистика + возвраты (выкуп {r.buyout_pct}%)</span>
                    <b>{fmtRub(r.effective_logistics_rub)}</b>
                  </div>
                  <div className="flex justify-between">
                    <span>Реклама ДРР + экв. + ФФ/хранение</span>
                    <b>{fmtRub(r.ads_drr_rub + r.acquiring_rub + r.storage_rub + r.fulfillment_rub)}</b>
                  </div>
                  <div className="flex justify-between">
                    <span>Налоги РФ 2026 (НДС + приб./УСН)</span>
                    <b>{fmtRub(r.total_taxes_rub)}</b>
                  </div>
                  <div className="flex justify-between border-t border-slate-100 pt-1 dark:border-slate-800">
                    <span>ROI на кэш / Безубыточность</span>
                    <b>
                      {fmtPct(r.roi_pct, 0)} / {fmtRub(r.breakeven_price_rub)}
                    </b>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Wave 2: FBO Packing List & China Warehouse Specification (.xlsx) */}
      <div className="card-surface rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
              <Box className="h-4.5 w-4.5 text-emerald-600 dark:text-emerald-400" />
              Упаковочный лист FBO и ТЗ для склада партнёра в КНР (короба / паллеты / ЧЗ / .xlsx)
            </h3>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              Считает мастер-короба, европаллеты 120×80 см, стоимость стикеровки баркодов в Иу/Гуанчжоу и доставку до склада FBO.
            </p>
          </div>
          <button
            type="button"
            disabled={downloadingXlsx}
            onClick={handleDownloadFboXlsx}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
          >
            {downloadingXlsx ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
            Скачать FBO Packing List (.xlsx)
          </button>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">Склад FBO</label>
            <select
              value={warehouseId}
              onChange={(e) => setWarehouseId(e.target.value)}
              className="input-field text-xs"
            >
              {(fboWarehouses.length
                ? fboWarehouses
                : [
                    { id: 'wb_koledino', name: 'WB Коледино (МО)' },
                    { id: 'wb_elektrostal', name: 'WB Электросталь (МО)' },
                    { id: 'wb_kazan', name: 'WB Казань' },
                    { id: 'ozon_khorugvino', name: 'Ozon Хоругвино (МО)' },
                    { id: 'ozon_pushkino', name: 'Ozon Пушкино (МО)' },
                    { id: 'ozon_krasnodar', name: 'Ozon Краснодар' },
                  ]
              ).map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">Артикул / Баркод МП</label>
            <input
              value={barcode}
              onChange={(e) => setBarcode(e.target.value)}
              placeholder="EAN-13 баркод"
              className="input-field text-xs tabular-nums"
            />
          </div>
          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">Шт. в коробе / Вес короба (кг)</label>
            <div className="grid grid-cols-2 gap-1.5">
              <input
                type="number"
                min={1}
                value={unitsPerBox}
                onChange={(e) => setUnitsPerBox(Math.max(1, Number(e.target.value) || 1))}
                className="input-field text-xs tabular-nums"
              />
              <input
                type="number"
                min={0.5}
                step="0.5"
                value={boxKg}
                onChange={(e) => setBoxKg(Math.max(0.5, Number(e.target.value) || 1))}
                className="input-field text-xs tabular-nums"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">Короб Д×Ш×В (см)</label>
            <div className="grid grid-cols-3 gap-1">
              <input type="number" min={5} value={boxL} onChange={(e) => setBoxL(Number(e.target.value) || 40)} className="input-field text-xs tabular-nums" />
              <input type="number" min={5} value={boxW} onChange={(e) => setBoxW(Number(e.target.value) || 40)} className="input-field text-xs tabular-nums" />
              <input type="number" min={5} value={boxH} onChange={(e) => setBoxH(Number(e.target.value) || 40)} className="input-field text-xs tabular-nums" />
            </div>
          </div>
        </div>

        <label className="inline-flex items-center gap-2 text-xs text-slate-700 dark:text-slate-300 cursor-pointer">
          <input
            type="checkbox"
            checked={requiresCz}
            onChange={(e) => setRequiresCz(e.target.checked)}
            className="rounded border-slate-300 text-emerald-600"
          />
          Товар подлежит маркировке «Честный ЗНАК» (0,61 ₽/код с НДС 22% + оклейка DataMatrix на складе в КНР)
        </label>

        {fboResult && (
          <div className="grid grid-cols-2 gap-3 rounded-xl bg-slate-50 p-3.5 text-xs sm:grid-cols-5 tabular-nums dark:bg-slate-900/70">
            <div>
              <div className="text-[10px] text-slate-500">Коробов / Объём</div>
              <div className="font-bold text-slate-900 dark:text-white">
                {fboResult.total_boxes} кор. · {fboResult.total_volume_m3} м³
              </div>
            </div>
            <div>
              <div className="text-[10px] text-slate-500">Брутто / Паллеты</div>
              <div className="font-bold text-slate-900 dark:text-white">
                {fboResult.total_gross_kg} кг · {fboResult.pallets_required} пал.
              </div>
            </div>
            <div>
              <div className="text-[10px] text-slate-500">Отгрузка FBO</div>
              <div className="font-bold text-slate-900 dark:text-white">{fboResult.shipment_type}</div>
            </div>
            <div>
              <div className="text-[10px] text-slate-500">Стикеровка КНР + ЧЗ</div>
              <div className="font-bold text-slate-900 dark:text-white">
                {fmtRub(fboResult.cn_labeling_rub + fboResult.cz_codes_rub)}
              </div>
            </div>
            <div>
              <div className="text-[10px] text-slate-500">Итого FBO + КНР</div>
              <div className="font-extrabold text-emerald-700 dark:text-emerald-400">
                {fmtRub(fboResult.fbo_total_cost_rub)} ({fmtRub(fboResult.fbo_cost_per_unit_rub)}/шт.)
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Wave 4: Поиск лучшей цены РФ (WB + Ozon + ЯМ) и фабрик 1688 (КНР) */}
      <PriceIntelligencePanel
        defaultQuery={skuTitle === 'Товар из КНР (1688)' ? 'вешалки пластиковые 10 шт' : skuTitle}
        units={units}
        onApplyRetailPrice={(price) => setRetailPrice(price)}
      />

      {/* Wave 3: True API «Честный ЗНАК» (УКЭП в браузере) + Dry-Run черновики карточек WB / Ozon */}
      <Wave3CzAndCards
        czGroups={czGroups}
        skuTitle={skuTitle}
        vendorCode={vendorCode}
        barcode={barcode}
        units={units}
        retailPrice={retailPrice}
        taxMode={taxMode}
        requiresCz={requiresCz}
        partnerName={prefill?.partnerName || 'WhiteRoute (ООО «ВАЙТРОАД»)'}
      />
    </div>
  )
}
