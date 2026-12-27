import type {
  BootstrapResponse,
  BreakevenResponse,
  CardDraftResponse,
  ContourResponse,
  ContractGenerateResponse,
  CzCisInfo,
  CzOrderSpec,
  FboPackingResponse,
  LogisticsResponse,
  MarketplaceSkuInfo,
  PartnersQuoteResponse,
  QuoteResponse,
  SignEnvelope,
  TnvedResponse,
  UnitEconResponse,
} from '../types'

const API_URL = '/api/web'

async function postAction<T>(payload: Record<string, unknown>): Promise<T> {
  const res = await fetch(API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const data = await res.json()
  if (!res.ok || data?.ok === false) {
    throw new Error(data?.error || `HTTP ${res.status}`)
  }
  return data as T
}

export async function fetchBootstrap(): Promise<BootstrapResponse> {
  const res = await fetch(API_URL, { method: 'GET' })
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return (await res.json()) as BootstrapResponse
}

export function fetchQuote(params: Record<string, unknown>): Promise<QuoteResponse> {
  return postAction<QuoteResponse>({ action: 'quote', ...params })
}

export function fetchLogistics(params: Record<string, unknown>): Promise<LogisticsResponse> {
  return postAction<LogisticsResponse>({ action: 'logistics', ...params })
}

export function fetchPartnersQuote(params: Record<string, unknown>): Promise<PartnersQuoteResponse> {
  return postAction<PartnersQuoteResponse>({ action: 'partners_quote', ...params })
}

export function fetchUnitEconomics(params: Record<string, unknown>): Promise<UnitEconResponse> {
  return postAction<UnitEconResponse>({ action: 'unit_economics', ...params })
}

export function fetchMarketplaceReadOnly(params: {
  marketplace: 'ozon' | 'wb'
  api_key: string
  client_id?: string
  limit?: number
}): Promise<{ ok: boolean; marketplace: string; read_only: boolean; count: number; skus: MarketplaceSkuInfo[] }> {
  return postAction({ action: 'mp_fetch_readonly', ...params })
}

export function fetchFboPackingList(params: Record<string, unknown>): Promise<FboPackingResponse> {
  return postAction<FboPackingResponse>({ action: 'fbo_packing_list', ...params })
}

export function fetchCzAuthKey(sandbox = false): Promise<{ ok: boolean; uuid: string; data: string; sandbox: boolean }> {
  return postAction({ action: 'cz_auth_key', sandbox })
}

export function exchangeCzSignedChallenge(params: {
  uuid: string
  signed_data_b64: string
  inn?: string
  sandbox?: boolean
}): Promise<{ ok: boolean; token: string; ttl_hours: number; persisted: boolean }> {
  return postAction({ action: 'cz_auth_signin', ...params })
}

export function checkCzCisesInfo(params: {
  token: string
  cises: string[]
  product_group?: string
  sandbox?: boolean
}): Promise<{ ok: boolean; count: number; items: CzCisInfo[] }> {
  return postAction({ action: 'cz_cises_info', ...params })
}

export function fetchCzOrderSpec(params: Record<string, unknown>): Promise<{ ok: boolean; spec: CzOrderSpec }> {
  return postAction({ action: 'cz_order_spec', ...params })
}

export function buildCardDraftsApi(params: Record<string, unknown>): Promise<CardDraftResponse> {
  return postAction<CardDraftResponse>({ action: 'card_draft_build', ...params })
}

export function fetchRfPriceCompare(params: {
  query: string
  limit?: number
  client_offers?: Array<{
    marketplace: string
    sku_id?: string
    title?: string
    price_rub: number
    old_price_rub?: number
    rating?: number
    reviews?: number
    seller?: string
    url?: string
  }>
  manual_offers?: Array<{ marketplace: string; title?: string; price_rub: number; url?: string }>
}): Promise<{ ok: boolean; report: import('../types').RfCompareReport }> {
  return postAction({ action: 'rf_price_compare', ...params })
}

export function fetchSourcing1688Compare(params: {
  source_url?: string
  image_url?: string
  keyword?: string
  base_qty?: number
  dataxapi_key?: string
  extra_candidates?: Array<Record<string, unknown>>
}): Promise<{ ok: boolean; report: import('../types').Sourcing1688Report }> {
  return postAction({ action: 'sourcing_1688_compare', ...params })
}

export function fetchBreakeven(params: Record<string, unknown>): Promise<BreakevenResponse> {
  return postAction<BreakevenResponse>({ action: 'breakeven', ...params })
}

export function fetchContour(params: Record<string, unknown>): Promise<ContourResponse> {
  return postAction<ContourResponse>({ action: 'contour', ...params })
}

export function fetchTnved(query: string, limit = 6): Promise<TnvedResponse> {
  return postAction<TnvedResponse>({ action: 'tnved', query, limit })
}

export function generateContract(params: Record<string, unknown>): Promise<ContractGenerateResponse> {
  return postAction<ContractGenerateResponse>({ action: 'contract', ...params })
}

export function createSignEnvelope(params: Record<string, unknown>): Promise<{ ok: boolean; envelope: SignEnvelope; lead_id?: number }> {
  const utm = getUtmParams()
  return postAction<{ ok: boolean; envelope: SignEnvelope; lead_id?: number }>({
    action: 'sign_create',
    utm_source: utm.utm_source,
    utm_campaign: utm.utm_campaign,
    ...params,
  })
}

export function getSignEnvelope(envelopeId: string, role?: string): Promise<{ ok: boolean; envelope: SignEnvelope }> {
  return postAction<{ ok: boolean; envelope: SignEnvelope }>({
    action: 'sign_get',
    envelope_id: envelopeId,
    role: role || '',
  })
}

export function listSignEnvelopes(limit = 10): Promise<{ ok: boolean; envelopes: SignEnvelope[] }> {
  return postAction<{ ok: boolean; envelopes: SignEnvelope[] }>({ action: 'sign_list', limit })
}

export function executeSignEnvelope(params: Record<string, unknown>): Promise<{ ok: boolean; envelope: SignEnvelope }> {
  return postAction<{ ok: boolean; envelope: SignEnvelope }>({ action: 'sign_execute', ...params })
}

export function downloadSignArtifact(
  envelopeId: string,
  artifact: 'agency_docx' | 'client_docx' | 'audit_docx' | 'cades_sig',
  role?: string,
): Promise<{ ok: boolean; filename: string; mime: string; sha256: string; content_base64: string }> {
  return postAction({
    action: 'sign_download',
    envelope_id: envelopeId,
    artifact,
    role: role || '',
  })
}

export function getUtmParams(): { utm_source: string; utm_campaign: string } {
  if (typeof window === 'undefined') return { utm_source: '', utm_campaign: '' }
  try {
    const sp = new URLSearchParams(window.location.search)
    const src = (sp.get('utm_source') || '').trim().slice(0, 64)
    const cmp = (sp.get('utm_campaign') || '').trim().slice(0, 64)
    if (src) window.sessionStorage.setItem('vedboten_utm_source', src)
    if (cmp) window.sessionStorage.setItem('vedboten_utm_campaign', cmp)
    return {
      utm_source: src || window.sessionStorage.getItem('vedboten_utm_source') || '',
      utm_campaign: cmp || window.sessionStorage.getItem('vedboten_utm_campaign') || '',
    }
  } catch {
    return { utm_source: '', utm_campaign: '' }
  }
}

export function buildBotQuoteDeepLink(params: {
  botUrl?: string
  currency: string
  amount: number
  taxMode: string
  dutyPct?: number
  freightRub?: number
}): string {
  const base = (params.botUrl || 'https://t.me/Vedboten_bot').replace(/\/$/, '')
  const taxMap: Record<string, string> = {
    osno22: 'o22',
    osno10: 'o10',
    usn_exempt: 'ue',
    usn5: 'u5',
    usn7: 'u7',
    art150: 'a150',
  }
  const cur = (params.currency || 'CNY').toUpperCase()
  const amt = Math.max(100, Math.min(999_999_999, Math.round(params.amount || 500000)))
  const tax = taxMap[params.taxMode] || 'o22'
  const duty = Math.max(0, Math.min(100, Math.round(params.dutyPct ?? 10)))
  const frk = Math.max(0, Math.min(99_999, Math.round((params.freightRub ?? 400000) / 1000)))
  let payload = `q_${cur}_${amt}_${tax}_${duty}_${frk}`
  const { utm_source } = getUtmParams()
  const cleanUtm = utm_source.replace(/[^A-Za-z0-9_-]/g, '')
  if (cleanUtm && payload.length + 2 + cleanUtm.length <= 64) {
    payload = `${payload}__${cleanUtm}`
  }
  return `${base}?start=${payload}`
}

export function submitLead(params: Record<string, unknown>): Promise<{ ok: boolean; lead_id: number; source: string }> {
  const utm = getUtmParams()
  return postAction<{ ok: boolean; lead_id: number; source: string }>({
    action: 'lead',
    utm_source: utm.utm_source,
    utm_campaign: utm.utm_campaign,
    ...params,
  })
}

export const FALLBACK_BOOTSTRAP: BootstrapResponse = {
  ok: true,
  knowledge_date: '23.12.2026',
  brand: {
    name: 'VedBoten',
    subtitle: 'ВЭД-Агент КНР · 2026',
    bot_username: '@Vedboten_bot',
    bot_url: 'https://t.me/Vedboten_bot',
    contact: '@AvComp77',
    company_name: 'VedBoten / ВЭД-Агент КНР',
  },
  rates: {
    cny: 12.2364,
    usd: 81.904,
    eur: 87.5963,
    key_rate: 14.0,
    date: '26.12.2026',
    source: 'fallback',
  },
  defaults: {
    agent_fee_pct: 2.5,
    fx_spread_pct: 1.0,
    duty_pct: 10.0,
    spot_kbk: '182 1 04 03000 01 1000 110',
    cz_code_gross_rub: 0.61,
  },
  cargo_profiles: {
    small_500kg: {
      label: 'Малый / срочный (электроника, гр. 85)',
      short: 'Малый 500 кг',
      amount_cny: 200000,
      weight_kg: 500,
      volume_m3: 2.0,
      units: 2000,
      duty_pct: 5,
      is_radioelectronics: true,
      requires_cz: true,
    },
    lcl_500k: {
      label: 'Эталон LCL (приборы / запчасти, гр. 84/90)',
      short: 'Эталон LCL 1,5 т',
      amount_cny: 500000,
      weight_kg: 1500,
      volume_m3: 6.0,
      units: 1000,
      duty_pct: 10,
      is_radioelectronics: false,
      requires_cz: false,
    },
    fcl_40hq: {
      label: "Контейнер FCL 40'HQ (18 т / 2,0 млн CNY)",
      short: "FCL 40'HQ 18 т",
      amount_cny: 2000000,
      weight_kg: 18000,
      volume_m3: 65.0,
      units: 5000,
      duty_pct: 10,
      is_radioelectronics: false,
      requires_cz: false,
    },
  },
  contracts: [
    {
      id: 'payment_agent',
      short: 'Платёжный агент (РФ→КНР)',
      title: 'Агентский договор на международные расчёты (РФ → КНР)',
      badge: 'ст. 1005 ГК · НДС 22% · ст. 40 ТК ЕАЭС',
      description: 'С защитной оговоркой ст. 40 ТК ЕАЭС, разделением транзитной базы (без НДС), двуязычным RU/EN доп. о 3-м лице и Отчётом ст. 1008 ГК РФ.',
      counterparty_label: 'Платёжный агент (ООО РФ)',
      default_fee_pct: 2.5,
      clauses: [
        { key: 'include_st40', label: 'Защитная оговорка ст. 40 ТК ЕАЭС (ВС РФ № 303-ЭС26-8542)', default: true },
        { key: 'include_third_party_ru_en', label: 'Двуязычное (RU/EN) доп. соглашение о 3-м лице (ст. 313 ГК)', default: true },
      ],
    },
    {
      id: 'logistics_dte',
      short: 'Белая логистика (ДТЭ)',
      title: 'Договор международной транспортной экспедиции (КНР → РФ)',
      badge: 'ФЗ № 87-ФЗ · НДС 0% · СПОТ ЕАЭС',
      description: 'Обязательная разбивка фрахта до/после границы ЕАЭС (экономия пошлины и НДС 22%), страхование по инвойсу и условия СПОТ ЕАЭС.',
      counterparty_label: 'Логистическая компания / Экспедитор',
      default_fee_pct: 0,
      clauses: [
        { key: 'include_spot', label: 'Раздел СПОТ ЕАЭС (ФЗ № 101-ФЗ, данные ТС за 5 дн., КБК ОП НДС)', default: true },
      ],
    },
    {
      id: 'customs_broker',
      short: 'Таможенный брокер (ФТС)',
      title: 'Договор на услуги таможенного представителя (Реестр ФТС)',
      badge: 'ст. 401–405 ТК ЕАЭС · ПП № 1638 · ЕЛС',
      description: 'Подача ДТ за ЭЦП брокера с прямой уплатой пошлин, сбора 73 860 ₽ и ввозного НДС 22% с ЕЛС клиента для 100% вычета НДС.',
      counterparty_label: 'Таможенный представитель (Реестр ФТС)',
      default_fee_pct: 0,
      clauses: [
        { key: 'include_cz', label: 'Контроль маркировки «Честный ЗНАК» (0,61 ₽/код с НДС 22%)', default: true },
      ],
    },
    {
      id: 'white_buyout',
      short: 'Белый выкуп 1688 (НДС 22%)',
      title: 'Договор поставки «Белый выкуп под ключ» (1688 / Alipay → РФ)',
      badge: 'Гл. 30 ГК · УПД с НДС 22% · № ДТ · WB/Ozon',
      description: 'Для селлеров и ООО без ВЭД-отдела: оплата в рублях в РФ, УПД с НДС 22%, номер ДТ в графе 11 и передача кодов ЧЗ через ЭДО.',
      counterparty_label: 'Импортёр-Поставщик РФ (на ОСНО 22%)',
      default_fee_pct: 5,
      clauses: [
        { key: 'include_cz', label: 'Передача кодов «Честного ЗНАКа» в электронном УПД по ЭДО', default: true },
      ],
    },
    {
      id: 'certification',
      short: 'Сертификация (ФСА / ДС / СС)',
      title: 'Договор на оценку соответствия (ДС / СС ЕАЭС / СГР)',
      badge: 'Реестр ФСА · Реальные ПИ · ст. 14.44 КоАП',
      description: 'Гарантия реальных испытаний в аккредитованной лаборатории, ввоз образцов для ГТД и ответственность за отзыв сертификата.',
      counterparty_label: 'Орган / Центр сертификации',
      default_fee_pct: 0,
      clauses: [
        { key: 'include_fsa_guarantee', label: 'Гарантия анти-аннулирования ФСА (перевыпуск или возврат 100%)', default: true },
      ],
    },
    {
      id: 'partner_revshare',
      short: 'Партнёрский RevShare 24 мес.',
      title: 'Партнёрский агентский договор VedBoten (ИНН + RevShare 24 мес.)',
      badge: 'Фиксация ИНН 24 ч. · Survival Clause · ЭДО',
      description: 'Договор между платформой VedBoten и ВЭД-оператором на привлечение клиентов с закреплением ИНН и RevShare на 24 мес.',
      counterparty_label: 'ВЭД-оператор / Партнёр (Принципал)',
      default_fee_pct: 0.4,
      clauses: [],
    },
  ],
  faq: [],
}
