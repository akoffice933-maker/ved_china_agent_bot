import { useEffect, useState } from 'react'
import {
  CheckCircle2,
  Download,
  FileText,
  Github,
  Loader2,
  PhoneCall,
  ShieldCheck,
} from 'lucide-react'
import { generateContract } from '../lib/api'
import { hapticTap } from '../lib/telegram'
import type { ContractMeta, Currency, LeadContext, TaxMode } from '../types'

interface Props {
  contracts: ContractMeta[]
  onRequestLead: (ctx: LeadContext) => void
}

function downloadBase64Docx(b64: string, filename: string) {
  const binary = window.atob(b64)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i)
  }
  const blob = new Blob([bytes], {
    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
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

export function ContractGenerator({ contracts, onRequestLead }: Props) {
  const [selectedId, setSelectedId] = useState<string>(contracts[0]?.id || 'payment_agent')
  const selected = contracts.find((c) => c.id === selectedId) || contracts[0]

  const [clientName, setClientName] = useState('ООО «Альфа-Импорт»')
  const [clientInn, setClientInn] = useState('')
  const [clientDirector, setClientDirector] = useState('Генеральный директор Иванов И.И.')
  const [counterpartyName, setCounterpartyName] = useState('')
  const [counterpartyInn, setCounterpartyInn] = useState('')
  const [city, setCity] = useState('Москва')
  const [contractNumber, setContractNumber] = useState('01/2026-ВД')
  const [currency, setCurrency] = useState<Currency>('CNY')
  const [amount, setAmount] = useState<number>(500000)
  const [taxMode, setTaxMode] = useState<TaxMode>('osno22')
  const [agentFeePct, setAgentFeePct] = useState<number>(selected?.default_fee_pct ?? 2.5)
  const [chinaBank, setChinaBank] = useState('ICBC / Bank of China (КНР)')
  const [goodsDescription, setGoodsDescription] = useState('товары гражданского назначения согласно Инвойсу')
  const [clauseFlags, setClauseFlags] = useState<Record<string, boolean>>({})

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lastResult, setLastResult] = useState<{
    filename: string
    sizeBytes: number
    appliedClauses: string[]
    ratesDate: string
  } | null>(null)

  useEffect(() => {
    if (!selected) return
    setAgentFeePct(selected.default_fee_pct)
    const defaults: Record<string, boolean> = {}
    for (const cl of selected.clauses) {
      defaults[cl.key] = cl.default
    }
    setClauseFlags(defaults)
    setLastResult(null)
    setError(null)
  }, [selected?.id])

  if (!selected) return null

  const handleGenerate = async () => {
    hapticTap('medium')
    setLoading(true)
    setError(null)
    try {
      const res = await generateContract({
        contract_id: selected.id,
        client_name: clientName,
        client_inn: clientInn,
        client_director: clientDirector,
        counterparty_name: counterpartyName,
        counterparty_inn: counterpartyInn,
        city,
        contract_number: contractNumber,
        currency,
        amount,
        tax_mode: taxMode,
        agent_fee_pct: agentFeePct,
        china_bank: chinaBank,
        goods_description: goodsDescription,
        ...clauseFlags,
      })
      downloadBase64Docx(res.docx_base64, res.filename)
      setLastResult({
        filename: res.filename,
        sizeBytes: res.size_bytes,
        appliedClauses: res.applied_clauses,
        ratesDate: res.rates_date,
      })
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Ошибка генерации договора')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-5">
      {/* Open-source Legal Doc Automation banner */}
      <div className="card-surface rounded-2xl p-4 sm:p-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <div className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300">
            <Github className="h-3.5 w-3.5" />
            GitHub OSS Engine: python-docx-template (docxtpl) · Jinja2 Sandbox · Accord Clauses
          </div>
          <h2 className="text-base sm:text-lg font-bold text-slate-900 dark:text-white">
            Конструктор ВЭД-договоров 2026 (.docx)
          </h2>
          <p className="text-xs text-slate-600 dark:text-slate-400">
            Выберите тип договора, заполните реквизиты и включите защитные оговорки 2026 года — готовый Word-файл
            с живым курсом ЦБ и расчётом НДС 22% скачается мгновенно.
          </p>
        </div>
      </div>

      {/* Contract selector grid */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {contracts.map((c) => {
          const active = c.id === selected.id
          return (
            <button
              key={c.id}
              type="button"
              onClick={() => {
                hapticTap('light')
                setSelectedId(c.id)
              }}
              className={`text-left rounded-2xl border p-4 transition-all cursor-pointer ${
                active
                  ? 'border-emerald-500 bg-emerald-50/70 shadow-sm dark:border-emerald-500 dark:bg-emerald-950/30'
                  : 'border-slate-200 bg-white hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-slate-700'
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <span className="text-sm font-bold text-slate-900 dark:text-white">{c.short}</span>
                <FileText
                  className={`h-4 w-4 shrink-0 ${
                    active ? 'text-emerald-600 dark:text-emerald-400' : 'text-slate-400'
                  }`}
                />
              </div>
              <div className="mt-1.5 inline-block rounded-md bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                {c.badge}
              </div>
              <p className="mt-2 text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                {c.description}
              </p>
            </button>
          )
        })}
      </div>

      {/* Builder form */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-7 card-surface rounded-2xl p-5 space-y-4">
          <div className="flex items-center justify-between border-b border-slate-100 pb-3 dark:border-slate-800">
            <div>
              <div className="text-xs font-semibold text-emerald-600 dark:text-emerald-400">
                Настройка реквизитов и сделки
              </div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-white">{selected.title}</h3>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Ваша компания (Принципал / Клиент)
              </label>
              <input
                type="text"
                value={clientName}
                onChange={(e) => setClientName(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                ИНН вашей компании (10 / 12 цифр)
              </label>
              <input
                type="text"
                inputMode="numeric"
                maxLength={12}
                placeholder="7701234567"
                value={clientInn}
                onChange={(e) => setClientInn(e.target.value.replace(/\D+/g, ''))}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Подписант / Руководитель
              </label>
              <input
                type="text"
                value={clientDirector}
                onChange={(e) => setClientDirector(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                {selected.counterparty_label}
              </label>
              <input
                type="text"
                placeholder={`[${selected.counterparty_label}]`}
                value={counterpartyName}
                onChange={(e) => setCounterpartyName(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                ИНН контрагента (опционально)
              </label>
              <input
                type="text"
                inputMode="numeric"
                maxLength={12}
                placeholder="Оставьте пустым для [____]"
                value={counterpartyInn}
                onChange={(e) => setCounterpartyInn(e.target.value.replace(/\D+/g, ''))}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                  Город
                </label>
                <input
                  type="text"
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                  № договора
                </label>
                <input
                  type="text"
                  value={contractNumber}
                  onChange={(e) => setContractNumber(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 border-t border-slate-100 pt-3 sm:grid-cols-3 dark:border-slate-800">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Сумма сделки
              </label>
              <input
                type="number"
                min={100}
                step={10000}
                value={amount}
                onChange={(e) => setAmount(Number(e.target.value) || 0)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Валюта
              </label>
              <select
                value={currency}
                onChange={(e) => setCurrency(e.target.value as Currency)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              >
                <option value="CNY">🇨🇳 CNY (юань)</option>
                <option value="USD">🇺🇸 USD (доллар)</option>
                <option value="EUR">🇪🇺 EUR (евро)</option>
                <option value="RUB">🇷🇺 RUB (рубль)</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Налоговый режим
              </label>
              <select
                value={taxMode}
                onChange={(e) => setTaxMode(e.target.value as TaxMode)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              >
                <option value="osno22">ОСНО · НДС 22%</option>
                <option value="osno10">ОСНО · НДС 10%</option>
                <option value="usn_exempt">УСН (без НДС)</option>
                <option value="usn5">УСН 5%</option>
                <option value="usn7">УСН 7%</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Вознаграждение / RevShare (%)
              </label>
              <input
                type="number"
                min={0}
                max={30}
                step={0.1}
                value={agentFeePct}
                onChange={(e) => setAgentFeePct(Number(e.target.value) || 0)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Банк КНР / Описание товара
              </label>
              <input
                type="text"
                value={selected.id === 'payment_agent' ? chinaBank : goodsDescription}
                onChange={(e) =>
                  selected.id === 'payment_agent'
                    ? setChinaBank(e.target.value)
                    : setGoodsDescription(e.target.value)
                }
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
          </div>
        </div>

        {/* Clauses + Download panel */}
        <div className="lg:col-span-5 space-y-4">
          <div className="card-surface rounded-2xl p-5 space-y-3.5">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
              <ShieldCheck className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
              Защитные оговорки 2026 (Accord-модель)
            </div>
            {selected.clauses.length > 0 ? (
              <div className="space-y-2.5">
                {selected.clauses.map((cl) => (
                  <label
                    key={cl.key}
                    className="flex items-start gap-2.5 rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 text-xs cursor-pointer dark:border-slate-800 dark:bg-slate-900/60"
                  >
                    <input
                      type="checkbox"
                      checked={Boolean(clauseFlags[cl.key])}
                      onChange={(e) =>
                        setClauseFlags((prev) => ({ ...prev, [cl.key]: e.target.checked }))
                      }
                      className="mt-0.5 h-4 w-4 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
                    />
                    <span className="leading-snug text-slate-700 dark:text-slate-200">
                      {cl.label}
                    </span>
                  </label>
                ))}
              </div>
            ) : (
              <div className="rounded-xl border border-emerald-200/70 bg-emerald-50/60 p-3 text-xs text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-200">
                В договор автоматически включены: закрепление ИНН за 24 часа, RevShare на 24 месяца,
                Survival Clause (выплаты после расторжения), штраф 100% за сокрытие и разделение
                контуров по 115-ФЗ / 181-И.
              </div>
            )}

            {error && (
              <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">
                {error}
              </div>
            )}

            <button
              type="button"
              disabled={loading}
              onClick={handleGenerate}
              className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-3 text-sm font-semibold text-white shadow-sm shadow-emerald-600/25 hover:bg-emerald-700 disabled:opacity-60 transition-colors cursor-pointer"
            >
              {loading ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Собираю .docx через docxtpl...
                </>
              ) : (
                <>
                  <Download className="h-4 w-4" />
                  Сформировать и скачать .docx
                </>
              )}
            </button>

            <button
              type="button"
              onClick={() =>
                onRequestLead({
                  amount,
                  currency,
                  tax_mode: taxMode,
                  summary: `Согласование договора: ${selected.short} (ИНН: ${clientInn || 'не указан'})`,
                })
              }
              className="w-full inline-flex items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer"
            >
              <PhoneCall className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
              Согласовать договор с ВЭД-партнёром (ЭДО)
            </button>
          </div>

          {lastResult && (
            <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-4 text-xs space-y-1.5 dark:border-emerald-900 dark:bg-emerald-950/30">
              <div className="flex items-center gap-2 font-bold text-emerald-800 dark:text-emerald-300">
                <CheckCircle2 className="h-4 w-4" />
                Договор сформирован и скачан
              </div>
              <div className="text-slate-700 dark:text-slate-300">
                Файл: <code className="font-semibold">{lastResult.filename}</code> (
                {Math.round(lastResult.sizeBytes / 1024)} КБ · курс ЦБ от {lastResult.ratesDate})
              </div>
              {lastResult.appliedClauses.length > 0 && (
                <ul className="list-disc pl-4 text-[11px] text-slate-600 dark:text-slate-400">
                  {lastResult.appliedClauses.map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
