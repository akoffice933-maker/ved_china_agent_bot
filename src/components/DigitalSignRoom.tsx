import { useEffect, useState } from 'react'
import {
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  FileSignature,
  Github,
  KeyRound,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Users,
} from 'lucide-react'
import {
  createSignEnvelope,
  downloadSignArtifact,
  executeSignEnvelope,
  getSignEnvelope,
  listSignEnvelopes,
} from '../lib/api'
import {
  detectCryptoPro,
  listCryptoProCertificates,
  signBase64DetachedCades,
} from '../lib/cryptopro'
import type { CryptoProCert } from '../lib/cryptopro'
import { hapticTap } from '../lib/telegram'
import type {
  AgentProfile,
  ContractMeta,
  Currency,
  ExportPartner,
  SignEnvelope,
  SignPrefill,
  SignRole,
  TaxMode,
} from '../types'

interface Props {
  contracts: ContractMeta[]
  agentProfile?: AgentProfile
  exportPartners?: ExportPartner[]
  prefill?: SignPrefill
  initialEnvelopeId?: string
  initialRole?: SignRole
}

const ROLE_META: Record<SignRole, { title: string; subtitle: string; badge: string }> = {
  agent: {
    title: 'Мы · Агент (VedBoten)',
    subtitle: 'Наш Партнёрский агентский договор (ИНН 24 ч. + RevShare)',
    badge: 'Агент',
  },
  partner: {
    title: 'Партнёр (ВЭД-оператор)',
    subtitle: 'Подписывает агентский договор с нами + ВЭД-договор с клиентом',
    badge: 'Партнёр',
  },
  payer: {
    title: 'Плательщик (Клиент РФ)',
    subtitle: 'Подписывает клиентский ВЭД-договор и акцептует схему 2026',
    badge: 'Плательщик',
  },
}

function triggerBase64Download(b64: string, filename: string, mime: string) {
  const binary = window.atob(b64)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i)
  }
  const blob = new Blob([bytes], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 4000)
}

export function DigitalSignRoom({
  contracts,
  agentProfile,
  exportPartners = [],
  prefill,
  initialEnvelopeId,
  initialRole,
}: Props) {
  const clientContracts = contracts.filter((c) => c.id !== 'partner_revshare')
  const [selectedShortlistId, setSelectedShortlistId] = useState<string>(prefill?.partnerId || '')

  // Creation form state
  const [clientContractId, setClientContractId] = useState(clientContracts[0]?.id || 'payment_agent')
  const [payerName, setPayerName] = useState('ООО «Альфа-Импорт»')
  const [payerInn, setPayerInn] = useState('7701234567')
  const [payerDirector, setPayerDirector] = useState('Иванов И.И.')

  const [agentName, setAgentName] = useState(
    agentProfile?.agent_name || 'ИП / ООО «ВедБотен Партнёр» (Платформа VedBoten)',
  )
  const [agentInn, setAgentInn] = useState(agentProfile?.agent_inn || '7700000000')
  const [agentDirector, setAgentDirector] = useState(
    agentProfile?.agent_director || 'Генеральный директор',
  )

  const [partnerName, setPartnerName] = useState('ООО «Белый ВЭД-Партнёр»')
  const [partnerInn, setPartnerInn] = useState('7812345678')
  const [partnerDirector, setPartnerDirector] = useState('Петров П.П.')

  const [amount, setAmount] = useState<number>(500000)
  const [currency, setCurrency] = useState<Currency>('CNY')
  const [taxMode, setTaxMode] = useState<TaxMode>('osno22')
  const [agentFeePct, setAgentFeePct] = useState<number>(2.5)
  const [revsharePct, setRevsharePct] = useState<number>(0.4)
  const [autoSignAgent, setAutoSignAgent] = useState<boolean>(true)

  // Active envelope & recent list
  const [envelope, setEnvelope] = useState<SignEnvelope | null>(null)
  const [recent, setRecent] = useState<SignEnvelope[]>([])
  const [activeRole, setActiveRole] = useState<SignRole>(initialRole || 'partner')
  const [signMethod, setSignMethod] = useState<'cades_kep' | 'pep_63fz'>('cades_kep')
  const [pepCodeInput, setPepCodeInput] = useState('')
  const [signerNameInput, setSignerNameInput] = useState('')

  // CryptoPro state
  const [cpAvailable, setCpAvailable] = useState<boolean | null>(null)
  const [cpReason, setCpReason] = useState<string>('')
  const [certs, setCerts] = useState<CryptoProCert[]>([])
  const [selectedThumbprint, setSelectedThumbprint] = useState<string>('')

  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [copiedRole, setCopiedRole] = useState<string | null>(null)

  useEffect(() => {
    if (!prefill) return
    if (prefill.amount && prefill.amount > 0) setAmount(prefill.amount)
    if (prefill.currency) setCurrency(prefill.currency)
    if (prefill.taxMode) setTaxMode(prefill.taxMode)
    if (prefill.partnerId && exportPartners.length) {
      const found = exportPartners.find((p) => p.id === prefill.partnerId)
      if (found) {
        setSelectedShortlistId(found.id)
        setPartnerName(`${found.name} (${found.legal_name})`)
        if (/^\d{10,12}$/.test(found.inn)) setPartnerInn(found.inn)
        setAgentFeePct(found.buyout_fee_pct)
        setRevsharePct(found.vedboten_revshare_pct)
      }
    }
  }, [prefill, exportPartners])

  const refreshRecent = async () => {
    try {
      const r = await listSignEnvelopes(8)
      if (r.ok) setRecent(r.envelopes || [])
    } catch {
      // ignore offline
    }
  }

  const loadEnvelope = async (id: string, role?: SignRole) => {
    setBusy(true)
    setError(null)
    try {
      const res = await getSignEnvelope(id, role || activeRole)
      if (res.ok) {
        setEnvelope(res.envelope)
        if (role) setActiveRole(role)
        if (res.envelope.role_pep_code) {
          setPepCodeInput(res.envelope.role_pep_code)
        }
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Не удалось загрузить конверт')
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    refreshRecent()
    detectCryptoPro().then((res) => {
      setCpAvailable(res.available)
      setCpReason(res.reason || '')
      if (!res.available) {
        setSignMethod('pep_63fz')
      }
    })
    if (initialEnvelopeId) {
      loadEnvelope(initialEnvelopeId, initialRole || 'partner')
    }
  }, [])

  useEffect(() => {
    if (!envelope) return
    const party = envelope[activeRole]
    setSignerNameInput(party?.director || '')
    const code = envelope.pep_codes?.[activeRole] || envelope.role_pep_code || ''
    if (code) setPepCodeInput(code)
  }, [activeRole, envelope?.id])

  const handleLoadCerts = async () => {
    setError(null)
    try {
      const list = await listCryptoProCertificates()
      setCerts(list)
      if (list[0]) setSelectedThumbprint(list[0].thumbprint)
      if (list.length === 0) {
        setError('Действующие сертификаты УКЭП в хранилище «Личное» не найдены.')
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Ошибка чтения сертификатов КриптоПро')
    }
  }

  const handleCreateEnvelope = async () => {
    hapticTap('medium')
    setBusy(true)
    setError(null)
    try {
      const res = await createSignEnvelope({
        client_contract_id: clientContractId,
        payer_name: payerName,
        payer_inn: payerInn,
        payer_director: payerDirector,
        agent_name: agentName,
        agent_inn: agentInn,
        agent_director: agentDirector,
        partner_name: partnerName,
        partner_inn: partnerInn,
        partner_director: partnerDirector,
        amount,
        currency,
        tax_mode: taxMode,
        agent_fee_pct: agentFeePct,
        revshare_pct: revsharePct,
        auto_sign_agent: autoSignAgent,
      })
      setEnvelope(res.envelope)
      setActiveRole(autoSignAgent ? 'partner' : 'agent')
      const nextRole: SignRole = autoSignAgent ? 'partner' : 'agent'
      setPepCodeInput(res.envelope.pep_codes?.[nextRole] || '')
      await refreshRecent()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Ошибка создания пакета')
    } finally {
      setBusy(false)
    }
  }

  const handleSign = async () => {
    if (!envelope) return
    hapticTap('medium')
    setBusy(true)
    setError(null)
    try {
      if (signMethod === 'cades_kep') {
        const cert = certs.find((c) => c.thumbprint === selectedThumbprint)
        if (!cert) {
          throw new Error('Выберите сертификат КриптоПро (УКЭП) перед подписанием')
        }
        // Загружаем реальные байты обоих .docx договоров и подписываем CAdES-BES detached
        const [agDoc, clDoc] = await Promise.all([
          downloadSignArtifact(envelope.id, 'agency_docx'),
          downloadSignArtifact(envelope.id, 'client_docx'),
        ])
        const [sigAgency, sigClient] = await Promise.all([
          signBase64DetachedCades(cert.thumbprint, agDoc.content_base64),
          signBase64DetachedCades(cert.thumbprint, clDoc.content_base64),
        ])
        const res = await executeSignEnvelope({
          envelope_id: envelope.id,
          role: activeRole,
          method: 'cades_kep',
          signer_name: signerNameInput || cert.commonName,
          signer_inn: cert.inn || envelope[activeRole].inn,
          cert_subject: cert.subjectName,
          cert_issuer: cert.issuerName,
          thumbprint: cert.thumbprint,
          cert_valid_to: cert.validTo,
          signature_agency_b64: sigAgency,
          signature_client_b64: sigClient,
        })
        setEnvelope(res.envelope)
      } else {
        const res = await executeSignEnvelope({
          envelope_id: envelope.id,
          role: activeRole,
          method: 'pep_63fz',
          signer_name: signerNameInput || envelope[activeRole].director,
          signer_inn: envelope[activeRole].inn,
          verification_code: pepCodeInput,
        })
        setEnvelope(res.envelope)
      }
      await refreshRecent()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Ошибка подписания')
    } finally {
      setBusy(false)
    }
  }

  const handleDownload = async (
    artifact: 'agency_docx' | 'client_docx' | 'audit_docx' | 'cades_sig',
    role?: SignRole,
  ) => {
    if (!envelope) return
    setError(null)
    try {
      const res = await downloadSignArtifact(envelope.id, artifact, role)
      triggerBase64Download(res.content_base64, res.filename, res.mime)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Ошибка скачивания файла')
    }
  }

  const copyLink = (role: SignRole, url: string) => {
    navigator.clipboard?.writeText(url)
    setCopiedRole(role)
    window.setTimeout(() => setCopiedRole(null), 2000)
  }

  return (
    <div className="space-y-5">
      {/* Header banner with OSS stack */}
      <div className="card-surface rounded-2xl p-4 sm:p-5 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300">
            <Github className="h-3.5 w-3.5" />
            GitHub OSS: vgoma/crypto-pro (CAdES-BES) · docxtpl · Documenso Audit Trail · 63-ФЗ
          </span>
          <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2.5 py-0.5 text-[11px] font-semibold text-blue-700 dark:bg-blue-950/50 dark:text-blue-300">
            <Users className="h-3.5 w-3.5" />
            Плательщик ↔ Мы (Агентский договор встроен) ↔ Партнёр
          </span>
        </div>
        <h2 className="text-base sm:text-lg font-bold text-slate-900 dark:text-white">
          3-сторонний ЭДО и подписание цифровой подписью (УКЭП / ПЭП · 63-ФЗ)
        </h2>
        <p className="text-xs text-slate-600 dark:text-slate-400">
          В каждый пакет сделки автоматически вшивается <b>наш Партнёрский агентский договор</b> (закрепление
          ИНН Плательщика за 24 ч., RevShare 24 мес., Survival Clause) + выбранный <b>клиентский ВЭД-договор</b>.
          Все 3 стороны подписывают документы онлайн через <b>КриптоПро ЭЦП (ГОСТ / .sig)</b> или{' '}
          <b>ПЭП 63-ФЗ</b> с криптографическим Протоколом ЭП и выгрузкой под 1С-ЭДО / Диадок.
        </p>
      </div>

      {/* Main 2-column layout: Create / Recent on left, Active Signing Room on right */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* LEFT: Create 3-party envelope */}
        <div className="lg:col-span-5 space-y-4">
          <div className="card-surface rounded-2xl p-5 space-y-3.5">
            <div className="flex items-center justify-between border-b border-slate-100 pb-2.5 dark:border-slate-800">
              <div className="text-sm font-bold text-slate-900 dark:text-white">
                1. Создать 3-сторонний пакет сделки
              </div>
              <span className="rounded-md bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                2 договора в пакете
              </span>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Клиентский ВЭД-договор (в паре с нашим агентским)
              </label>
              <select
                value={clientContractId}
                onChange={(e) => setClientContractId(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              >
                {clientContracts.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.short} — {c.badge}
                  </option>
                ))}
              </select>
            </div>

            {/* Party 1: Payer */}
            <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 space-y-2 dark:border-slate-800 dark:bg-slate-900/50">
              <div className="text-[11px] font-bold text-slate-800 dark:text-slate-200">
                Сторона 1: Плательщик (Клиент РФ)
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  value={payerName}
                  onChange={(e) => setPayerName(e.target.value)}
                  placeholder="ООО «Плательщик»"
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
                <input
                  value={payerInn}
                  onChange={(e) => setPayerInn(e.target.value.replace(/\D+/g, ''))}
                  maxLength={12}
                  placeholder="ИНН Плательщика"
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <input
                value={payerDirector}
                onChange={(e) => setPayerDirector(e.target.value)}
                placeholder="Подписант Плательщика"
                className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>

            {/* Party 2: Us (Agent) */}
            <div className="rounded-xl border border-emerald-200/90 bg-emerald-50/50 p-3 space-y-2 dark:border-emerald-900/60 dark:bg-emerald-950/20">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold text-emerald-900 dark:text-emerald-300">
                  Сторона 2: Мы · Агент (наш договор уже встроен)
                </span>
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  value={agentName}
                  onChange={(e) => setAgentName(e.target.value)}
                  className="rounded-lg border border-emerald-200 bg-white px-2.5 py-1.5 text-xs dark:border-emerald-900 dark:bg-slate-950 dark:text-white"
                />
                <input
                  value={agentInn}
                  onChange={(e) => setAgentInn(e.target.value.replace(/\D+/g, ''))}
                  maxLength={12}
                  placeholder="Наш ИНН"
                  className="rounded-lg border border-emerald-200 bg-white px-2.5 py-1.5 text-xs dark:border-emerald-900 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <input
                value={agentDirector}
                onChange={(e) => setAgentDirector(e.target.value)}
                placeholder="Наш подписант"
                className="w-full rounded-lg border border-emerald-200 bg-white px-2.5 py-1.5 text-xs dark:border-emerald-900 dark:bg-slate-950 dark:text-white"
              />
            </div>

            {/* Party 3: Partner */}
            <div className="rounded-xl border border-blue-200/80 bg-blue-50/40 p-3 space-y-2 dark:border-blue-900/50 dark:bg-blue-950/20">
              <div className="flex flex-wrap items-center justify-between gap-1">
                <div className="text-[11px] font-bold text-blue-900 dark:text-blue-300">
                  Сторона 3: Партнёр (ВЭД-оператор · КНР экспортёр)
                </div>
                {exportPartners.length > 0 && (
                  <span className="text-[10px] text-blue-700 dark:text-blue-400">
                    Шорт-лист 5 партнёров:
                  </span>
                )}
              </div>
              {exportPartners.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {exportPartners.map((ep) => {
                    const active = selectedShortlistId === ep.id
                    return (
                      <button
                        key={ep.id}
                        type="button"
                        onClick={() => {
                          hapticTap('light')
                          setSelectedShortlistId(ep.id)
                          setPartnerName(`${ep.name} (${ep.legal_name})`)
                          if (/^\d{10,12}$/.test(ep.inn)) setPartnerInn(ep.inn)
                          setAgentFeePct(ep.buyout_fee_pct)
                          setRevsharePct(ep.vedboten_revshare_pct)
                        }}
                        className={`rounded-lg px-2 py-1 text-[10px] font-semibold transition-colors cursor-pointer ${
                          active
                            ? 'bg-blue-600 text-white shadow-xs'
                            : 'border border-blue-200 bg-white text-blue-800 hover:bg-blue-100 dark:border-blue-800 dark:bg-slate-900 dark:text-blue-300 dark:hover:bg-blue-950'
                        }`}
                      >
                        {ep.rank}. {ep.name} · {ep.buyout_fee_pct}%
                      </button>
                    )
                  })}
                </div>
              )}
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  value={partnerName}
                  onChange={(e) => setPartnerName(e.target.value)}
                  placeholder="ООО «ВЭД-Партнёр»"
                  className="rounded-lg border border-blue-200 bg-white px-2.5 py-1.5 text-xs dark:border-blue-900 dark:bg-slate-950 dark:text-white"
                />
                <input
                  value={partnerInn}
                  onChange={(e) => setPartnerInn(e.target.value.replace(/\D+/g, ''))}
                  maxLength={12}
                  placeholder="ИНН Партнёра"
                  className="rounded-lg border border-blue-200 bg-white px-2.5 py-1.5 text-xs dark:border-blue-900 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <input
                value={partnerDirector}
                onChange={(e) => setPartnerDirector(e.target.value)}
                placeholder="Подписант Партнёра"
                className="w-full rounded-lg border border-blue-200 bg-white px-2.5 py-1.5 text-xs dark:border-blue-900 dark:bg-slate-950 dark:text-white"
              />
            </div>

            {/* Deal financials */}
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div>
                <label className="mb-0.5 block text-[10px] text-slate-500">Сумма</label>
                <input
                  type="number"
                  value={amount}
                  onChange={(e) => setAmount(Number(e.target.value) || 0)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-0.5 block text-[10px] text-slate-500">Валюта</label>
                <select
                  value={currency}
                  onChange={(e) => setCurrency(e.target.value as Currency)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                >
                  <option value="CNY">CNY</option>
                  <option value="USD">USD</option>
                  <option value="EUR">EUR</option>
                  <option value="RUB">RUB</option>
                </select>
              </div>
              <div>
                <label className="mb-0.5 block text-[10px] text-slate-500">Тариф %</label>
                <input
                  type="number"
                  step={0.1}
                  value={agentFeePct}
                  onChange={(e) => setAgentFeePct(Number(e.target.value) || 0)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-0.5 block text-[10px] text-slate-500">RevShare %</label>
                <input
                  type="number"
                  step={0.05}
                  value={revsharePct}
                  onChange={(e) => setRevsharePct(Number(e.target.value) || 0)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs font-semibold text-emerald-700 dark:border-slate-700 dark:bg-slate-950 dark:text-emerald-400"
                />
              </div>
            </div>

            <div className="flex items-center justify-between gap-2">
              <label className="inline-flex items-center gap-2 text-xs text-slate-700 dark:text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoSignAgent}
                  onChange={(e) => setAutoSignAgent(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-emerald-600"
                />
                Сразу подписать с нашей стороны (Агент VedBoten)
              </label>
              <select
                value={taxMode}
                onChange={(e) => setTaxMode(e.target.value as TaxMode)}
                className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              >
                <option value="osno22">НДС 22%</option>
                <option value="usn_exempt">УСН б/НДС</option>
                <option value="usn5">УСН 5%</option>
              </select>
            </div>

            <button
              type="button"
              disabled={busy}
              onClick={handleCreateEnvelope}
              className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-3 text-xs sm:text-sm font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:opacity-60 cursor-pointer"
            >
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileSignature className="h-4 w-4" />}
              Сформировать пакет (Наш договор + ВЭД) на ЭЦП
            </button>
          </div>

          {/* Recent envelopes list */}
          {recent.length > 0 && (
            <div className="card-surface rounded-2xl p-4 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-800 dark:text-slate-200">
                  Последние пакеты на подписи (Supabase)
                </span>
                <button
                  type="button"
                  onClick={refreshRecent}
                  className="text-slate-400 hover:text-slate-600 cursor-pointer"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                </button>
              </div>
              <div className="space-y-1.5">
                {recent.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => loadEnvelope(item.id, activeRole)}
                    className={`w-full text-left flex items-center justify-between rounded-xl border px-3 py-2 text-xs transition-colors cursor-pointer ${
                      envelope?.id === item.id
                        ? 'border-emerald-500 bg-emerald-50/60 dark:border-emerald-600 dark:bg-emerald-950/30'
                        : 'border-slate-200/80 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-900'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="font-mono text-[11px] font-bold text-slate-900 dark:text-white">
                        {item.id}
                      </div>
                      <div className="truncate text-[11px] text-slate-500">
                        {item.payer.name} ↔ {item.partner.name}
                      </div>
                    </div>
                    <span
                      className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        item.status === 'completed'
                          ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                          : 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'
                      }`}
                    >
                      {item.signed_count}/3
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* RIGHT: Active Envelope Signing Room */}
        <div className="lg:col-span-7 space-y-4">
          {error && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">
              {error}
            </div>
          )}

          {!envelope ? (
            <div className="card-surface rounded-2xl p-8 text-center space-y-3">
              <FileSignature className="mx-auto h-10 w-10 text-emerald-600 dark:text-emerald-400" />
              <h3 className="text-base font-bold text-slate-900 dark:text-white">
                Создайте пакет сделки слева или выберите существующий
              </h3>
              <p className="mx-auto max-w-md text-xs text-slate-500 dark:text-slate-400">
                Система автоматически соберёт <b>наш Партнёрский агентский договор (ИНН 24 ч., RevShare)</b> и{' '}
                <b>клиентский ВЭД-договор</b>, вычислит SHA-256 хэши и выдаст ссылки на подписание ЭЦП всем 3
                сторонам.
              </p>
            </div>
          ) : (
            <>
              {/* Envelope summary & 2 bundled docs */}
              <div className="card-surface rounded-2xl p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3 dark:border-slate-800">
                  <div>
                    <div className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                      {envelope.id}
                    </div>
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                      {envelope.payer.name} ↔ {envelope.agent.name} ↔ {envelope.partner.name}
                    </h3>
                  </div>
                  <span
                    className={`rounded-full px-3 py-1 text-xs font-bold ${
                      envelope.status === 'completed'
                        ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                        : 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'
                    }`}
                  >
                    {envelope.status === 'completed'
                      ? '✅ Подписан всеми (3/3)'
                      : `⏳ Ожидает подписей (${envelope.signed_count}/3)`}
                  </span>
                </div>

                {/* Two documents inside package */}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="rounded-xl border border-emerald-200/80 bg-emerald-50/40 p-3 space-y-1.5 dark:border-emerald-900/60 dark:bg-emerald-950/20">
                    <div className="text-[11px] font-bold text-emerald-800 dark:text-emerald-300">
                      Документ 1 · Наш Агентский договор
                    </div>
                    <div className="text-xs font-semibold text-slate-800 dark:text-slate-200 truncate">
                      {envelope.documents.agency.filename}
                    </div>
                    <div className="font-mono text-[10px] text-slate-500 truncate">
                      SHA-256: {envelope.documents.agency.sha256}
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDownload('agency_docx')}
                      className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 hover:underline dark:text-emerald-400 cursor-pointer"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Скачать .docx
                    </button>
                  </div>

                  <div className="rounded-xl border border-blue-200/80 bg-blue-50/40 p-3 space-y-1.5 dark:border-blue-900/60 dark:bg-blue-950/20">
                    <div className="text-[11px] font-bold text-blue-800 dark:text-blue-300">
                      Документ 2 · Клиентский ВЭД-договор
                    </div>
                    <div className="text-xs font-semibold text-slate-800 dark:text-slate-200 truncate">
                      {envelope.documents.client.filename}
                    </div>
                    <div className="font-mono text-[10px] text-slate-500 truncate">
                      SHA-256: {envelope.documents.client.sha256}
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDownload('client_docx')}
                      className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-700 hover:underline dark:text-blue-400 cursor-pointer"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Скачать .docx
                    </button>
                  </div>
                </div>

                {/* 3 Party status cards + signing links */}
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                  {(['agent', 'partner', 'payer'] as SignRole[]).map((role) => {
                    const sig = envelope.signatures[role]
                    const party = envelope[role]
                    const selected = activeRole === role
                    return (
                      <div
                        key={role}
                        onClick={() => {
                          setActiveRole(role)
                          loadEnvelope(envelope.id, role)
                        }}
                        className={`rounded-xl border p-3 text-xs space-y-1.5 transition-all cursor-pointer ${
                          selected
                            ? 'border-emerald-500 ring-1 ring-emerald-500/40 bg-white dark:bg-slate-900'
                            : 'border-slate-200 bg-slate-50/60 dark:border-slate-800 dark:bg-slate-900/40'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="font-bold text-slate-900 dark:text-white">
                            {ROLE_META[role].badge}
                          </span>
                          {sig ? (
                            <span className="inline-flex items-center gap-0.5 text-[10px] font-bold text-emerald-600 dark:text-emerald-400">
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              {sig.method === 'cades_kep' ? 'УКЭП' : 'ПЭП'}
                            </span>
                          ) : (
                            <span className="text-[10px] font-semibold text-amber-600">Ожидает</span>
                          )}
                        </div>
                        <div className="truncate font-medium text-slate-700 dark:text-slate-300">
                          {party.name}
                        </div>
                        <div className="font-mono text-[10px] text-slate-500">ИНН {party.inn}</div>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation()
                            copyLink(role, envelope.signing_links[role])
                          }}
                          className="w-full inline-flex items-center justify-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200 cursor-pointer"
                        >
                          <Copy className="h-3 w-3" />
                          {copiedRole === role ? 'Ссылка скопирована!' : 'Ссылка на подпись'}
                        </button>
                      </div>
                    )
                  })}
                </div>
              </div>

              {/* Signing Panel for activeRole */}
              <div className="card-surface rounded-2xl p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-semibold text-emerald-600 dark:text-emerald-400">
                      Подписание стороной: {ROLE_META[activeRole].title}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {ROLE_META[activeRole].subtitle}
                    </div>
                  </div>
                  <div className="inline-flex rounded-xl border border-slate-200 p-0.5 dark:border-slate-800">
                    <button
                      type="button"
                      onClick={() => setSignMethod('cades_kep')}
                      className={`rounded-lg px-3 py-1 text-xs font-semibold cursor-pointer ${
                        signMethod === 'cades_kep'
                          ? 'bg-slate-900 text-white dark:bg-emerald-600'
                          : 'text-slate-600 dark:text-slate-300'
                      }`}
                    >
                      🔐 УКЭП (КриптоПро)
                    </button>
                    <button
                      type="button"
                      onClick={() => setSignMethod('pep_63fz')}
                      className={`rounded-lg px-3 py-1 text-xs font-semibold cursor-pointer ${
                        signMethod === 'pep_63fz'
                          ? 'bg-slate-900 text-white dark:bg-emerald-600'
                          : 'text-slate-600 dark:text-slate-300'
                      }`}
                    >
                      ✍️ ПЭП (63-ФЗ · код)
                    </button>
                  </div>
                </div>

                {signMethod === 'cades_kep' ? (
                  <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-slate-800 dark:bg-slate-900/60">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-slate-800 dark:text-slate-200">
                        КриптоПро ЭЦП Browser plug-in (ГОСТ Р 34.10-2012 · CAdES-BES)
                      </span>
                      <button
                        type="button"
                        onClick={handleLoadCerts}
                        className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-slate-800 dark:bg-emerald-600 cursor-pointer"
                      >
                        <KeyRound className="h-3.5 w-3.5" />
                        Считать сертификаты с токена
                      </button>
                    </div>
                    {cpAvailable === false && (
                      <div className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-[11px] text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
                        {cpReason}{' '}
                        <a
                          href="https://cryptopro.ru/products/cades/plugin"
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-0.5 font-semibold underline"
                        >
                          Установить КриптоПро Browser Plug-in <ExternalLink className="h-3 w-3" />
                        </a>{' '}
                        или переключитесь на <b>«ПЭП (63-ФЗ · код)»</b> для подписания без плагина.
                      </div>
                    )}
                    {certs.length > 0 && (
                      <select
                        value={selectedThumbprint}
                        onChange={(e) => setSelectedThumbprint(e.target.value)}
                        className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                      >
                        {certs.map((c) => (
                          <option key={c.thumbprint} value={c.thumbprint}>
                            {c.commonName} {c.inn ? `(ИНН ${c.inn})` : ''} · до {c.validTo}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                ) : (
                  <div className="space-y-3 rounded-xl border border-emerald-200/80 bg-emerald-50/40 p-4 text-xs dark:border-emerald-900/60 dark:bg-emerald-950/20">
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <div>
                        <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">
                          Ф.И.О. подписанта ({ROLE_META[activeRole].badge})
                        </label>
                        <input
                          value={signerNameInput}
                          onChange={(e) => setSignerNameInput(e.target.value)}
                          className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] font-medium text-slate-600 dark:text-slate-400">
                          6-значный код подтверждения ПЭП (ч. 2 ст. 6 63-ФЗ)
                        </label>
                        <input
                          value={pepCodeInput}
                          onChange={(e) => setPepCodeInput(e.target.value.replace(/\D+/g, ''))}
                          maxLength={6}
                          placeholder="000000"
                          className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-xs font-bold tracking-widest dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                        />
                      </div>
                    </div>
                    {(envelope.pep_codes?.[activeRole] || envelope.role_pep_code) && (
                      <div className="text-[11px] text-emerald-800 dark:text-emerald-300">
                        Код подтверждения для роли «{ROLE_META[activeRole].badge}»:{' '}
                        <code className="rounded bg-white px-1.5 py-0.5 font-bold dark:bg-slate-900">
                          {envelope.pep_codes?.[activeRole] || envelope.role_pep_code}
                        </code>
                      </div>
                    )}
                  </div>
                )}

                <button
                  type="button"
                  disabled={busy}
                  onClick={handleSign}
                  className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 py-3 text-sm font-semibold text-white hover:bg-slate-800 dark:bg-emerald-600 dark:hover:bg-emerald-700 disabled:opacity-60 cursor-pointer"
                >
                  {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
                  Подписать оба договора как «{ROLE_META[activeRole].badge}»
                </button>

                {/* Final Audit & SIG downloads */}
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs dark:border-slate-800">
                  <button
                    type="button"
                    onClick={() => handleDownload('audit_docx')}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2 font-semibold text-emerald-800 hover:bg-emerald-100 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300 cursor-pointer"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Скачать Протокол ЭП / Штамп 63-ФЗ (.docx)
                  </button>
                  {envelope.signatures[activeRole]?.has_cades_sig && (
                    <button
                      type="button"
                      onClick={() => handleDownload('cades_sig', activeRole)}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-blue-300 bg-blue-50 px-3.5 py-2 font-semibold text-blue-800 hover:bg-blue-100 dark:border-blue-800 dark:bg-blue-950/40 dark:text-blue-300 cursor-pointer"
                    >
                      <KeyRound className="h-3.5 w-3.5" />
                      Скачать .sig (CAdES для Диадок / 1С-ЭДО)
                    </button>
                  )}
                  <span className="font-mono text-[10px] text-slate-400">
                    Audit Seal: {envelope.audit_seal_sha256.slice(0, 18)}…
                  </span>
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
