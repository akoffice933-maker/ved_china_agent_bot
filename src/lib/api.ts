import type {
  BootstrapResponse,
  BreakevenResponse,
  ContourResponse,
  LogisticsResponse,
  QuoteResponse,
  TnvedResponse,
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

export function fetchBreakeven(params: Record<string, unknown>): Promise<BreakevenResponse> {
  return postAction<BreakevenResponse>({ action: 'breakeven', ...params })
}

export function fetchContour(params: Record<string, unknown>): Promise<ContourResponse> {
  return postAction<ContourResponse>({ action: 'contour', ...params })
}

export function fetchTnved(query: string, limit = 6): Promise<TnvedResponse> {
  return postAction<TnvedResponse>({ action: 'tnved', query, limit })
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
  faq: [],
}
