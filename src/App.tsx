import { useEffect, useState } from 'react'
import {
  ArrowUpRight,
  BookOpen,
  Calculator,
  Compass,
  FileSignature,
  FileText,
  Github,
  Scale,
  Search,
  Send,
  ShieldCheck,
  Ship,
  Sparkles,
  TrendingUp,
} from 'lucide-react'
import { BreakevenCalculator } from './components/BreakevenCalculator'
import { ContourAndTnved } from './components/ContourAndTnved'
import { ContractGenerator } from './components/ContractGenerator'
import { DigitalSignRoom } from './components/DigitalSignRoom'
import { FaqSection } from './components/FaqSection'
import { Header } from './components/Header'
import { LeadModal } from './components/LeadModal'
import { LogisticsCalculator } from './components/LogisticsCalculator'
import { PaymentCalculator } from './components/PaymentCalculator'
import { PriceIntelligencePanel } from './components/PriceIntelligencePanel'
import { UnitEconomicsCalculator } from './components/UnitEconomicsCalculator'
import { FALLBACK_BOOTSTRAP, fetchBootstrap, getUtmParams } from './lib/api'
import { hapticTap, initTelegramMiniApp, syncTelegramHeaderColor } from './lib/telegram'
import type { TelegramEnv } from './lib/telegram'
import type { BootstrapResponse, Currency, LeadContext, SignPrefill, SignRole, TaxMode, UnitEconPrefill } from './types'

type TabId = 'payment' | 'logistics' | 'compare' | 'unit_econ' | 'breakeven' | 'contour' | 'contracts' | 'esign' | 'faq'

const TABS: Array<{ id: TabId; label: string; short: string; icon: typeof Calculator }> = [
  { id: 'payment', label: 'Расчёт платежа (КП)', short: 'Платёж', icon: Calculator },
  { id: 'logistics', label: '5 маршрутов + 5 партнёров', short: 'Доставка', icon: Ship },
  { id: 'compare', label: 'Цены РФ & 1688', short: 'Цены', icon: Search },
  { id: 'unit_econ', label: 'WB / Ozon Прибыль', short: 'WB/Ozon', icon: TrendingUp },
  { id: 'breakeven', label: 'УСН 5%/7% vs 22%', short: 'УСН vs 22%', icon: Scale },
  { id: 'contour', label: 'Маршрут и ТН ВЭД', short: 'ТН ВЭД', icon: Compass },
  { id: 'contracts', label: 'Договоры 2026 (.docx)', short: 'Договоры', icon: FileText },
  { id: 'esign', label: 'Подписание ЭЦП (3 стороны)', short: 'ЭЦП 3-ст.', icon: FileSignature },
  { id: 'faq', label: 'База знаний 2026', short: 'FAQ', icon: BookOpen },
]

export default function App() {
  const [tgEnv, setTgEnv] = useState<TelegramEnv>({
    isMiniApp: false,
    colorScheme: null,
    initData: '',
    user: null,
  })
  const [dark, setDark] = useState<boolean>(() => {
    if (typeof window === 'undefined') return false
    const saved = window.localStorage.getItem('vedboten_theme')
    if (saved === 'dark') return true
    if (saved === 'light') return false
    return window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false
  })
  const [bootstrap, setBootstrap] = useState<BootstrapResponse>(FALLBACK_BOOTSTRAP)
  const [urlParams] = useState(() => {
    if (typeof window === 'undefined') {
      return { tab: '', envelope: '', role: '', partner: '', amount: 0, currency: '', taxMode: '' }
    }
    const sp = new URLSearchParams(window.location.search)
    return {
      tab: sp.get('tab') || '',
      envelope: sp.get('envelope') || '',
      role: sp.get('role') || '',
      partner: sp.get('partner') || '',
      amount: Number(sp.get('amount') || 0) || 0,
      currency: (sp.get('currency') || '').toUpperCase(),
      taxMode: sp.get('tax_mode') || '',
    }
  })
  const [signPrefill, setSignPrefill] = useState<SignPrefill>(() => ({
    partnerId: urlParams.partner || undefined,
    amount: urlParams.amount > 0 ? urlParams.amount : undefined,
    currency: (['CNY', 'USD', 'EUR', 'RUB'].includes(urlParams.currency)
      ? urlParams.currency
      : undefined) as Currency | undefined,
    taxMode: (['osno22', 'osno10', 'usn_exempt', 'usn5', 'usn7', 'art150'].includes(urlParams.taxMode)
      ? urlParams.taxMode
      : undefined) as TaxMode | undefined,
  }))
  const [unitPrefill, setUnitPrefill] = useState<UnitEconPrefill | null>(null)
  const [activeTab, setActiveTab] = useState<TabId>(() => {
    if (urlParams.tab === 'esign' || urlParams.envelope) return 'esign'
    if (urlParams.tab === 'logistics') return 'logistics'
    if (urlParams.tab === 'compare') return 'compare'
    if (urlParams.tab === 'unit_econ') return 'unit_econ'
    if (urlParams.tab === 'contracts') return 'contracts'
    return 'payment'
  })
  const [leadOpen, setLeadOpen] = useState<boolean>(false)
  const [leadContext, setLeadContext] = useState<LeadContext | null>(null)

  useEffect(() => {
    getUtmParams()
    const env = initTelegramMiniApp()
    setTgEnv(env)
    if (env.isMiniApp && env.colorScheme) {
      setDark(env.colorScheme === 'dark')
    }
    fetchBootstrap()
      .then((res) => {
        if (res?.ok) setBootstrap(res)
      })
      .catch(() => {
        // graceful fallback already loaded
      })
  }, [])

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark)
    window.localStorage.setItem('vedboten_theme', dark ? 'dark' : 'light')
    syncTelegramHeaderColor(dark)
  }, [dark])

  const openLeadWithContext = (ctx?: LeadContext) => {
    setLeadContext(ctx || null)
    setLeadOpen(true)
  }

  return (
    <div id="top" className="min-h-screen flex flex-col">
      <Header
        rates={bootstrap.rates}
        dark={dark}
        onToggleTheme={() => setDark((d) => !d)}
        onOpenLead={() => openLeadWithContext()}
        tgEnv={tgEnv}
        botUrl={bootstrap.brand.bot_url}
      />

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 pb-16 pt-6 sm:pt-8">
        {/* Hero — compact inside Telegram Mini App, full executive fintech hero in browser */}
        {!tgEnv.isMiniApp ? (
          <section className="mb-8 rounded-3xl border border-slate-200/90 bg-gradient-to-br from-white via-emerald-50/40 to-blue-50/40 p-6 sm:p-9 dark:border-slate-800 dark:from-slate-900 dark:via-emerald-950/20 dark:to-blue-950/25">
            <div className="grid grid-cols-1 items-center gap-6 lg:grid-cols-12">
              <div className="lg:col-span-8 space-y-4">
                <div className="inline-flex items-center gap-2 rounded-full border border-emerald-200 bg-white/90 px-3 py-1 text-xs font-semibold text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300">
                  <Sparkles className="h-3.5 w-3.5" />
                  Актуальные правила ВЭД 2026 · Прямая синхронизация с @Vedboten_bot и Supabase
                </div>
                <h1 className="text-2xl font-extrabold tracking-tight text-slate-900 sm:text-4xl dark:text-white">
                  Белые платежи и доставка{' '}
                  <span className="bg-gradient-to-r from-emerald-600 to-blue-600 bg-clip-text text-transparent">
                    ООО РФ → Китай
                  </span>{' '}
                  с точным расчётом НДС 22%
                </h1>
                <p className="max-w-2xl text-sm leading-relaxed text-slate-600 sm:text-base dark:text-slate-300">
                  Сравнивайте 4 платёжных канала (ВТБ Шанхай, Агент ОСНО/УСН, ФЗ № 282-ФЗ без токсичного A7A5),
                  5 маршрутов официальной доставки (ПП РФ № 1638, «Честный ЗНАК» 0,61 ₽, СПОТ ЕАЭС) и точку
                  безубыточности УСН 5%/7% vs 22% за 30 секунд.
                </p>
                <div className="flex flex-wrap items-center gap-3 pt-1">
                  <a
                    href="#workbench"
                    className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-5 py-3 text-sm font-semibold text-white shadow-sm shadow-emerald-600/25 hover:bg-emerald-700 transition-colors"
                  >
                    <Calculator className="h-4 w-4" />
                    Перейти к калькулятору
                  </a>
                  <a
                    href={bootstrap.brand.bot_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-semibold text-slate-800 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:hover:bg-slate-800 transition-colors"
                  >
                    <Send className="h-4 w-4 text-blue-600 dark:text-blue-400" />
                    Открыть в Telegram (КП .docx + 1688)
                    <ArrowUpRight className="h-4 w-4 text-slate-400" />
                  </a>
                </div>
              </div>

              {/* Trust Badges Card */}
              <div className="lg:col-span-4">
                <div className="card-surface rounded-2xl p-4 space-y-2.5 text-xs">
                  <div className="flex items-center gap-2 font-bold text-slate-900 dark:text-white">
                    <ShieldCheck className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                    Нормативная база 2026
                  </div>
                  {[
                    ['НДС РФ (ФЗ № 425-ФЗ)', '22% / 10% · УСН ≤ 20 млн'],
                    ['Тамож. сборы (ПП № 1638)', '1 231 – 73 860 ₽ (РЭА фикс)'],
                    ['Честный ЗНАК (ПП № 577)', '0,61 ₽/код с НДС 22%'],
                    ['СПОТ ЕАЭС (ФЗ № 101-ФЗ)', 'ОП НДС за 2 дн. до границы'],
                    ['Валютный контроль (181-И)', 'УНК ≥ 3 млн ₽ · 15 раб. дн.'],
                  ].map(([k, v]) => (
                    <div key={k} className="flex items-center justify-between gap-2 border-t border-slate-100 pt-2 dark:border-slate-800">
                      <span className="text-slate-500 dark:text-slate-400">{k}</span>
                      <span className="font-semibold text-right text-slate-900 dark:text-slate-100">{v}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </section>
        ) : (
          <div className="mb-4 flex items-center justify-between rounded-2xl border border-emerald-200/80 bg-emerald-50/60 px-4 py-2.5 text-xs dark:border-emerald-900/60 dark:bg-emerald-950/30">
            <span className="font-semibold text-emerald-900 dark:text-emerald-300">
              Telegram Mini App · VedBoten 2026
            </span>
            <span className="text-[11px] text-slate-600 dark:text-slate-400">Все расчёты онлайн</span>
          </div>
        )}

        {/* Interactive Workbench Tabs */}
        <section id="workbench" className="space-y-5">
          <div className="no-scrollbar flex gap-2 overflow-x-auto pb-1">
            {TABS.map((tab) => {
              const Icon = tab.icon
              const isActive = activeTab === tab.id
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => {
                    hapticTap('light')
                    setActiveTab(tab.id)
                  }}
                  className={`inline-flex shrink-0 items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold transition-all cursor-pointer ${
                    isActive
                      ? 'bg-slate-900 text-white shadow-sm dark:bg-emerald-600'
                      : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800'
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  <span className="hidden sm:inline">{tab.label}</span>
                  <span className="sm:hidden">{tab.short}</span>
                </button>
              )
            })}
          </div>

          {/* Active Panel */}
          {activeTab === 'payment' && (
            <PaymentCalculator
              dark={dark}
              defaultFee={bootstrap.defaults.agent_fee_pct}
              defaultSpread={bootstrap.defaults.fx_spread_pct}
              onRequestLead={openLeadWithContext}
            />
          )}
          {activeTab === 'logistics' && (
            <LogisticsCalculator
              dark={dark}
              profiles={bootstrap.cargo_profiles}
              onRequestLead={openLeadWithContext}
              onPickPartnerForSign={(prefill) => {
                setSignPrefill(prefill)
                setActiveTab('esign')
                window.scrollTo({ top: 0, behavior: 'smooth' })
              }}
              onOpenUnitEcon={(prefill) => {
                setUnitPrefill(prefill)
                setActiveTab('unit_econ')
                window.scrollTo({ top: 0, behavior: 'smooth' })
              }}
            />
          )}
          {activeTab === 'compare' && (
            <PriceIntelligencePanel
              defaultQuery="вешалки пластиковые 10 шт"
              units={unitPrefill?.units || 500}
              onApplyRetailPrice={(price) => {
                setUnitPrefill((prev) => ({
                  netCostPerUnit: prev?.netCostPerUnit || 180,
                  cashPerUnit: prev?.cashPerUnit || 210,
                  units: prev?.units || 500,
                  taxMode: prev?.taxMode || 'osno22',
                  ...prev,
                  retailPrice: price,
                }))
                setActiveTab('unit_econ')
                window.scrollTo({ top: 0, behavior: 'smooth' })
              }}
            />
          )}
          {activeTab === 'unit_econ' && (
            <UnitEconomicsCalculator
              dark={dark}
              prefill={unitPrefill}
              mpCategories={bootstrap.mp_categories || []}
              fboWarehouses={bootstrap.fbo_warehouses || []}
              czGroups={bootstrap.cz_groups || []}
              onRequestLead={openLeadWithContext}
              onOpenEsign={(prefill) => {
                setSignPrefill(prefill)
                setActiveTab('esign')
                window.scrollTo({ top: 0, behavior: 'smooth' })
              }}
            />
          )}
          {activeTab === 'breakeven' && <BreakevenCalculator dark={dark} />}
          {activeTab === 'contour' && <ContourAndTnved />}
          {activeTab === 'contracts' && (
            <ContractGenerator
              contracts={bootstrap.contracts || FALLBACK_BOOTSTRAP.contracts || []}
              onRequestLead={openLeadWithContext}
            />
          )}
          {activeTab === 'esign' && (
            <DigitalSignRoom
              contracts={bootstrap.contracts || FALLBACK_BOOTSTRAP.contracts || []}
              agentProfile={bootstrap.agent_profile}
              exportPartners={bootstrap.export_partners || []}
              prefill={signPrefill}
              initialEnvelopeId={urlParams.envelope || undefined}
              initialRole={(urlParams.role as SignRole) || undefined}
            />
          )}
          {activeTab === 'faq' && (
            <FaqSection items={bootstrap.faq} knowledgeDate={bootstrap.knowledge_date} />
          )}
        </section>
      </main>

      {/* Footer */}
      <footer className="border-t border-slate-200/80 bg-white/80 py-6 text-xs text-slate-500 dark:border-slate-800/80 dark:bg-[#090d16] dark:text-slate-400">
        <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-4 px-4 sm:flex-row sm:items-center">
          <div className="space-y-1">
            <div className="font-semibold text-slate-800 dark:text-slate-200">
              VedBoten · ВЭД-Агент КНР ({bootstrap.brand.bot_username}) · Контакт: {bootstrap.brand.contact}
            </div>
            <div className="text-[11px]">
              Информационно-аналитический расчёт (нормы 2026 г.). Финальные ставки и формулировки проверяются юристом по ВЭД и главбухом.
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-[11px]">
            <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-2.5 py-1 dark:border-slate-800">
              <Github className="h-3.5 w-3.5" />
              OSS: Vite · React · Tailwind · Recharts · Lucide · @twa-dev/sdk
            </span>
          </div>
        </div>
      </footer>

      <LeadModal
        open={leadOpen}
        onClose={() => setLeadOpen(false)}
        context={leadContext}
        tgEnv={tgEnv}
        contactHandle={bootstrap.brand.contact}
      />
    </div>
  )
}
