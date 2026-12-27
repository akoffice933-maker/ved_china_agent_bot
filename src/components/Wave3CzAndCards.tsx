import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  Check,
  Copy,
  Download,
  FileCode2,
  KeyRound,
  Loader2,
  QrCode,
  ShieldCheck,
  Tag,
} from 'lucide-react'
import {
  buildCardDraftsApi,
  checkCzCisesInfo,
  exchangeCzSignedChallenge,
  fetchCzAuthKey,
  fetchCzOrderSpec,
} from '../lib/api'
import {
  listCryptoProCertificates,
  signTextAttachedCades,
  type CryptoProCert,
} from '../lib/cryptopro'
import { fmtRub } from '../lib/format'
import { hapticTap } from '../lib/telegram'
import type { CardDraftResult, CzCisInfo, CzOrderSpec, CzProductGroup, TaxMode } from '../types'

interface Props {
  czGroups: CzProductGroup[]
  skuTitle: string
  vendorCode: string
  barcode: string
  units: number
  retailPrice: number
  taxMode: TaxMode
  requiresCz: boolean
  partnerName: string
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 4000)
}

function downloadBase64Xlsx(b64: string, filename: string) {
  const binary = window.atob(b64)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)
  downloadBlob(
    new Blob([bytes], {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    }),
    filename,
  )
}

export function Wave3CzAndCards({
  czGroups,
  skuTitle,
  vendorCode,
  barcode,
  units,
  retailPrice,
  taxMode,
  requiresCz,
  partnerName,
}: Props) {
  const [subTab, setSubTab] = useState<'cz' | 'cards'>('cz')

  // --- Tab 1: True API Честный ЗНАК ---
  const [productGroup, setProductGroup] = useState<string>('lp')
  const [gtin, setGtin] = useState<string>('0' + (barcode.replace(/\D/g, '') || '4600000000017').slice(0, 13))
  const [tnved, setTnved] = useState<string>('6109100000')
  const [importerInn, setImporterInn] = useState<string>('7700000000')
  const [czSpec, setCzSpec] = useState<CzOrderSpec | null>(null)

  const [certs, setCerts] = useState<CryptoProCert[]>([])
  const [selectedThumb, setSelectedThumb] = useState<string>('')
  const [czToken, setCzToken] = useState<string>('')
  const [czAuthStatus, setCzAuthStatus] = useState<string>('')
  const [czAuthBusy, setCzAuthBusy] = useState<boolean>(false)
  const [sandbox, setSandbox] = useState<boolean>(false)

  const [cisesInput, setCisesInput] = useState<string>('')
  const [cisResults, setCisResults] = useState<CzCisInfo[]>([])
  const [cisBusy, setCisBusy] = useState<boolean>(false)
  const [cisError, setCisError] = useState<string>('')

  // --- Tab 2: Dry-Run Card Drafts WB v2 / Ozon v3 ---
  const [cardTitle, setCardTitle] = useState<string>(skuTitle)
  const [brand, setBrand] = useState<string>('Нет бренда')
  const [cardCategory, setCardCategory] = useState<string>('Дом, кухня и хранение')
  const [cardTnved, setCardTnved] = useState<string>('3924900009')
  const [cardL, setCardL] = useState<number>(30)
  const [cardW, setCardW] = useState<number>(20)
  const [cardH, setCardH] = useState<number>(10)
  const [cardWeightG, setCardWeightG] = useState<number>(450)
  const [cardDesc, setCardDesc] = useState<string>('')
  const [draftResult, setDraftResult] = useState<CardDraftResult | null>(null)
  const [previewMp, setPreviewMp] = useState<'ozon' | 'wb'>('ozon')
  const [copiedJson, setCopiedJson] = useState<boolean>(false)
  const [downloadingCardXlsx, setDownloadingCardXlsx] = useState<boolean>(false)

  useEffect(() => {
    setCardTitle(skuTitle)
  }, [skuTitle])

  useEffect(() => {
    const clean = barcode.replace(/\D/g, '')
    if (clean.length >= 12) setGtin(clean.padStart(14, '0').slice(0, 14))
  }, [barcode])

  // Auto-calculate ЧЗ emission spec
  useEffect(() => {
    let active = true
    const timer = setTimeout(async () => {
      try {
        const res = await fetchCzOrderSpec({
          product_group: productGroup,
          gtin,
          quantity: units,
          importer_inn: importerInn,
          tnved_code: tnved,
          sku_title: skuTitle,
          partner_warehouse: `${partnerName} (КНР)`,
        })
        if (active && res.ok) setCzSpec(res.spec)
      } catch {
        // ignore transient error
      }
    }, 260)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [productGroup, gtin, units, importerInn, tnved, skuTitle, partnerName])

  // Auto-build Dry-Run card drafts
  useEffect(() => {
    let active = true
    const timer = setTimeout(async () => {
      try {
        const res = await buildCardDraftsApi({
          title: cardTitle,
          brand,
          vendor_code: vendorCode,
          barcode,
          category_name: cardCategory,
          tnved_code: cardTnved,
          retail_price_rub: retailPrice,
          tax_mode: taxMode,
          length_cm: cardL,
          width_cm: cardW,
          height_cm: cardH,
          weight_gross_g: cardWeightG,
          description: cardDesc,
          requires_cz: requiresCz,
          include_xlsx: false,
        })
        if (active && res.ok) setDraftResult(res.draft)
      } catch {
        // ignore transient error
      }
    }, 280)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [
    cardTitle,
    brand,
    vendorCode,
    barcode,
    cardCategory,
    cardTnved,
    retailPrice,
    taxMode,
    cardL,
    cardW,
    cardH,
    cardWeightG,
    cardDesc,
    requiresCz,
  ])

  const handleLoadCerts = async () => {
    setCzAuthStatus('')
    setCzAuthBusy(true)
    try {
      const list = await listCryptoProCertificates()
      setCerts(list)
      if (list.length > 0) {
        setSelectedThumb(list[0].thumbprint)
        if (list[0].inn) setImporterInn(list[0].inn)
        setCzAuthStatus(`Найдено сертификатов УКЭП: ${list.length}. Выберите ключ и нажмите «Подписать challenge».`)
      } else {
        setCzAuthStatus('В хранилище КриптоПро не найдено действующих сертификатов УКЭП.')
      }
    } catch (e: unknown) {
      setCzAuthStatus(e instanceof Error ? e.message : 'КриптоПро Browser plug-in не обнаружен.')
    } finally {
      setCzAuthBusy(false)
    }
  }

  const handleCzSignIn = async () => {
    if (!selectedThumb) return
    hapticTap('medium')
    setCzAuthBusy(true)
    setCzAuthStatus('Шаг 1/3: Запрос challenge у True API ГИС МТ…')
    try {
      const ch = await fetchCzAuthKey(sandbox)
      setCzAuthStatus('Шаг 2/3: Подпись challenge на USB-токене УКЭП (attached CAdES-BES)…')
      const signedB64 = await signTextAttachedCades(selectedThumb, ch.data)
      setCzAuthStatus('Шаг 3/3: Обмен подписи на временный Bearer-токен (10 ч)…')
      const auth = await exchangeCzSignedChallenge({
        uuid: ch.uuid,
        signed_data_b64: signedB64,
        inn: importerInn,
        sandbox,
      })
      setCzToken(auth.token)
      setCzAuthStatus('Токен True API получен в память браузера (TTL 10 ч, в БД не сохраняется).')
    } catch (e: unknown) {
      setCzAuthStatus(e instanceof Error ? e.message : 'Ошибка авторизации True API')
    } finally {
      setCzAuthBusy(false)
    }
  }

  const handleCheckCises = async () => {
    const list = cisesInput
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean)
    if (!list.length) return
    setCisError('')
    setCisBusy(true)
    try {
      const res = await checkCzCisesInfo({
        token: czToken,
        cises: list,
        product_group: productGroup,
        sandbox,
      })
      setCisResults(res.items || [])
    } catch (e: unknown) {
      setCisError(e instanceof Error ? e.message : 'Ошибка проверки КИЗ')
    } finally {
      setCisBusy(false)
    }
  }

  const handleDownloadCzJson = () => {
    if (!czSpec) return
    hapticTap('light')
    const payload = JSON.stringify(
      {
        suz_import_order: czSpec.suz_order_payload,
        fts_introduce_draft: czSpec.fts_introduce_payload,
      },
      null,
      2,
    )
    downloadBlob(
      new Blob([payload], { type: 'application/json;charset=utf-8' }),
      `CZ_Import_Order_${czSpec.product_group}_${czSpec.quantity}pcs.json`,
    )
  }

  const handleDownloadCardXlsx = async () => {
    hapticTap('medium')
    setDownloadingCardXlsx(true)
    try {
      const res = await buildCardDraftsApi({
        title: cardTitle,
        brand,
        vendor_code: vendorCode,
        barcode,
        category_name: cardCategory,
        tnved_code: cardTnved,
        retail_price_rub: retailPrice,
        tax_mode: taxMode,
        length_cm: cardL,
        width_cm: cardW,
        height_cm: cardH,
        weight_gross_g: cardWeightG,
        description: cardDesc,
        requires_cz: requiresCz,
        include_xlsx: true,
      })
      if (res.ok && res.xlsx_base64 && res.filename) {
        downloadBase64Xlsx(res.xlsx_base64, res.filename)
      }
    } finally {
      setDownloadingCardXlsx(false)
    }
  }

  const activeJsonText = draftResult
    ? JSON.stringify(previewMp === 'ozon' ? draftResult.ozon_v3_draft : draftResult.wb_v2_draft, null, 2)
    : ''

  const handleCopyJson = async () => {
    if (!activeJsonText) return
    await navigator.clipboard.writeText(activeJsonText)
    setCopiedJson(true)
    window.setTimeout(() => setCopiedJson(false), 1800)
  }

  return (
    <div className="card-surface rounded-2xl p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
            <ShieldCheck className="h-4.5 w-4.5 text-indigo-600 dark:text-indigo-400" />
            Волна 3 · «Честный ЗНАК» (True API + УКЭП) и Dry-Run черновики карточек WB / Ozon
          </h3>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            Подпись токена ЦРПТ прямо в браузере (без серверного CryptoPro) и готовые шаблоны карточек для оплаченной поставки.
          </p>
        </div>

        <div className="flex rounded-xl border border-slate-200 bg-slate-100/70 p-1 dark:border-slate-700 dark:bg-slate-900">
          <button
            type="button"
            onClick={() => setSubTab('cz')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold cursor-pointer transition-colors ${
              subTab === 'cz'
                ? 'bg-white text-indigo-700 shadow-2xs dark:bg-slate-800 dark:text-indigo-300'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <QrCode className="h-3.5 w-3.5" />
            Честный ЗНАК (True API)
          </button>
          <button
            type="button"
            onClick={() => setSubTab('cards')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold cursor-pointer transition-colors ${
              subTab === 'cards'
                ? 'bg-white text-purple-700 shadow-2xs dark:bg-slate-800 dark:text-purple-300'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <Tag className="h-3.5 w-3.5" />
            Черновики WB / Ozon
          </button>
        </div>
      </div>

      {subTab === 'cz' ? (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">
                Товарная группа ЧЗ (2026)
              </label>
              <select
                value={productGroup}
                onChange={(e) => {
                  const code = e.target.value
                  setProductGroup(code)
                  const g = czGroups.find((x) => x.code === code)
                  if (g?.tnved_prefixes?.[0]) setTnved(g.tnved_prefixes[0].padEnd(10, '0'))
                }}
                className="input-field text-xs"
              >
                {(czGroups.length
                  ? czGroups
                  : [
                      { code: 'lp', name: 'Одежда и текстиль (Легпром)' },
                      { code: 'shoes', name: 'Обувные товары' },
                      { code: 'cosmetics', name: 'Косметика и бытовая химия' },
                      { code: 'toys', name: 'Детские игры и игрушки' },
                      { code: 'electronics', name: 'Радиоэлектроника / свет' },
                    ]
                ).map((g) => (
                  <option key={g.code} value={g.code}>
                    {g.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">
                GTIN-14 (Нацкаталог)
              </label>
              <input
                value={gtin}
                onChange={(e) => setGtin(e.target.value)}
                className="input-field text-xs tabular-nums"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">
                Код ТН ВЭД (10 цифр)
              </label>
              <input
                value={tnved}
                onChange={(e) => setTnved(e.target.value)}
                className="input-field text-xs tabular-nums"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">
                ИНН импортёра РФ
              </label>
              <input
                value={importerInn}
                onChange={(e) => setImporterInn(e.target.value)}
                className="input-field text-xs tabular-nums"
              />
            </div>
          </div>

          {czSpec && (
            <div className="rounded-xl border border-indigo-200/70 bg-indigo-50/40 p-4 space-y-3 dark:border-indigo-900/50 dark:bg-indigo-950/20">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs text-slate-800 dark:text-slate-200 tabular-nums">
                  Эмиссия СУЗ (<b>IMPORT</b>): <b>{czSpec.quantity.toLocaleString('ru-RU')} кодов</b> × 0,61 ₽ ={' '}
                  <b className="text-indigo-700 dark:text-indigo-300">{fmtRub(czSpec.emission_cost_rub)}</b> (с НДС 22%)
                </div>
                <button
                  type="button"
                  onClick={handleDownloadCzJson}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-indigo-700 cursor-pointer"
                >
                  <Download className="h-3.5 w-3.5" />
                  Скачать JSON заявки СУЗ + ГТД
                </button>
              </div>
              <ul className="space-y-1 text-[11px] text-slate-600 dark:text-slate-300">
                {czSpec.checklist.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Browser CryptoPro True API Auth & Live CIS Status Verification */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-4 space-y-3 dark:border-slate-800 dark:bg-slate-900/60">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                <KeyRound className="h-4 w-4 text-emerald-600" />
                Live-подключение к True API ГИС МТ (подпись УКЭП на вашем USB-токене)
              </div>
              <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-500 cursor-pointer">
                <input type="checkbox" checked={sandbox} onChange={(e) => setSandbox(e.target.checked)} />
                Песочница ЦРПТ (sandbox)
              </label>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={czAuthBusy}
                onClick={handleLoadCerts}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:border-indigo-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 cursor-pointer"
              >
                {czAuthBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <KeyRound className="h-3.5 w-3.5" />}
                1. Найти УКЭП (КриптоПро)
              </button>

              {certs.length > 0 && (
                <>
                  <select
                    value={selectedThumb}
                    onChange={(e) => setSelectedThumb(e.target.value)}
                    className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
                  >
                    {certs.map((c) => (
                      <option key={c.thumbprint} value={c.thumbprint}>
                        {c.commonName} {c.inn ? `(ИНН ${c.inn})` : ''}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={czAuthBusy}
                    onClick={handleCzSignIn}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 cursor-pointer"
                  >
                    2. Подписать challenge и получить токен
                  </button>
                </>
              )}
            </div>

            {czAuthStatus && (
              <div className="text-[11px] font-medium text-indigo-700 dark:text-indigo-300">{czAuthStatus}</div>
            )}

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <textarea
                rows={2}
                value={cisesInput}
                onChange={(e) => setCisesInput(e.target.value)}
                placeholder="Вставьте коды КИЗ / DataMatrix (по 1 на строку) для проверки статуса перед отправкой из КНР…"
                className="input-field text-xs sm:col-span-2 font-mono"
              />
              <button
                type="button"
                disabled={cisBusy || !czToken || !cisesInput.trim()}
                onClick={handleCheckCises}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-40 dark:bg-indigo-600 cursor-pointer"
              >
                {cisBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <QrCode className="h-3.5 w-3.5" />}
                Проверить КИЗ (True API)
              </button>
            </div>

            {cisError && <div className="text-xs text-rose-600 dark:text-rose-400">{cisError}</div>}

            {cisResults.length > 0 && (
              <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white text-[11px] dark:border-slate-700 dark:bg-slate-950">
                <table className="w-full text-left">
                  <thead className="bg-slate-100 dark:bg-slate-800">
                    <tr>
                      <th className="px-2.5 py-1.5">КИЗ</th>
                      <th className="px-2.5 py-1.5">GTIN</th>
                      <th className="px-2.5 py-1.5">Статус</th>
                      <th className="px-2.5 py-1.5">ИНН владельца</th>
                    </tr>
                  </thead>
                  <tbody>
                    {cisResults.map((row, idx) => (
                      <tr key={idx} className="border-t border-slate-100 dark:border-slate-800 font-mono">
                        <td className="px-2.5 py-1.5 truncate max-w-[180px]">{row.cis}</td>
                        <td className="px-2.5 py-1.5">{row.gtin}</td>
                        <td className="px-2.5 py-1.5 font-bold text-emerald-700 dark:text-emerald-400">{row.status}</td>
                        <td className="px-2.5 py-1.5">{row.owner_inn || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="sm:col-span-2">
              <label className="mb-1 flex justify-between text-[11px] font-medium text-slate-600 dark:text-slate-400">
                <span>Наименование карточки (WB ≤ 60 / Ozon ≤ 200)</span>
                <span className={cardTitle.length > 60 ? 'text-amber-600 font-bold' : 'text-emerald-600'}>
                  {cardTitle.length} симв.
                </span>
              </label>
              <input
                value={cardTitle}
                onChange={(e) => setCardTitle(e.target.value)}
                className="input-field text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">Бренд</label>
              <input value={brand} onChange={(e) => setBrand(e.target.value)} className="input-field text-xs" />
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">Код ТН ВЭД</label>
              <input
                value={cardTnved}
                onChange={(e) => setCardTnved(e.target.value)}
                className="input-field text-xs tabular-nums"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">Категория WB/Ozon</label>
              <input
                value={cardCategory}
                onChange={(e) => setCardCategory(e.target.value)}
                className="input-field text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">
                Упаковка шт. Д×Ш×В (см)
              </label>
              <div className="grid grid-cols-3 gap-1">
                <input type="number" min={1} value={cardL} onChange={(e) => setCardL(Number(e.target.value) || 20)} className="input-field text-xs tabular-nums" />
                <input type="number" min={1} value={cardW} onChange={(e) => setCardW(Number(e.target.value) || 15)} className="input-field text-xs tabular-nums" />
                <input type="number" min={1} value={cardH} onChange={(e) => setCardH(Number(e.target.value) || 5)} className="input-field text-xs tabular-nums" />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">
                Вес шт. брутто (г)
              </label>
              <input
                type="number"
                min={10}
                value={cardWeightG}
                onChange={(e) => setCardWeightG(Math.max(10, Number(e.target.value) || 100))}
                className="input-field text-xs tabular-nums"
              />
            </div>
            <div className="flex items-end">
              <button
                type="button"
                disabled={downloadingCardXlsx}
                onClick={handleDownloadCardXlsx}
                className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl bg-purple-600 px-3 py-2 text-xs font-semibold text-white hover:bg-purple-700 disabled:opacity-50 cursor-pointer"
              >
                {downloadingCardXlsx ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
                Скачать шаблон (.xlsx)
              </button>
            </div>
          </div>

          <textarea
            rows={2}
            value={cardDesc}
            onChange={(e) => setCardDesc(e.target.value)}
            placeholder="SEO-описание товара (если пусто — сгенерируется автоматически с белой поставкой и артикулом)…"
            className="input-field text-xs"
          />

          {draftResult && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2 text-[11px]">
                <span className="rounded-lg bg-emerald-100 px-2.5 py-1 font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300">
                  DRY-RUN · EAN-13: {draftResult.ean13}
                </span>
                <span className="rounded-lg bg-slate-100 px-2.5 py-1 font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  {draftResult.vat_label}
                </span>
                {draftResult.requires_cz_detected && (
                  <span className="rounded-lg bg-amber-100 px-2.5 py-1 font-bold text-amber-800 dark:bg-amber-500/20 dark:text-amber-300">
                    Требуется ЧЗ DataMatrix
                  </span>
                )}
              </div>

              {draftResult.warnings.length > 0 && (
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-[11px] text-amber-900 space-y-1 dark:border-amber-900/50 dark:bg-amber-950/20 dark:text-amber-300">
                  {draftResult.warnings.map((w, i) => (
                    <div key={i} className="flex items-start gap-1.5">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                      <span>{w}</span>
                    </div>
                  ))}
                </div>
              )}

              <div className="rounded-xl border border-slate-200 bg-slate-950 text-slate-100 overflow-hidden dark:border-slate-700">
                <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2 text-[11px]">
                  <div className="flex items-center gap-1.5">
                    <FileCode2 className="h-3.5 w-3.5 text-purple-400" />
                    <button
                      type="button"
                      onClick={() => setPreviewMp('ozon')}
                      className={`rounded px-2 py-0.5 font-bold cursor-pointer ${
                        previewMp === 'ozon' ? 'bg-blue-600 text-white' : 'text-slate-400 hover:text-white'
                      }`}
                    >
                      Ozon Seller v3 (/v3/product/import)
                    </button>
                    <button
                      type="button"
                      onClick={() => setPreviewMp('wb')}
                      className={`rounded px-2 py-0.5 font-bold cursor-pointer ${
                        previewMp === 'wb' ? 'bg-purple-600 text-white' : 'text-slate-400 hover:text-white'
                      }`}
                    >
                      Wildberries v2 (/content/v2/cards/upload)
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={handleCopyJson}
                    className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-700 cursor-pointer"
                  >
                    {copiedJson ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                    {copiedJson ? 'Скопировано' : 'Копировать JSON'}
                  </button>
                </div>
                <pre className="max-h-56 overflow-auto p-3 text-[11px] leading-relaxed font-mono text-emerald-200">
                  {activeJsonText}
                </pre>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
