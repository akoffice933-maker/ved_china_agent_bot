export type Currency = 'CNY' | 'USD' | 'EUR' | 'RUB'
export type TaxMode = 'osno22' | 'osno10' | 'usn_exempt' | 'usn5' | 'usn7' | 'art150'
export type ChannelCode = 'bank_a' | 'agent_osno' | 'agent_usn' | 'crypto_v'

export interface RatesData {
  cny: number
  usd: number
  eur: number
  key_rate: number
  date: string
  source: string
}

export interface FaqItem {
  id: string
  title: string
  keywords: string
  answer_html: string
}

export interface CargoProfile {
  label: string
  short: string
  amount_cny: number
  weight_kg: number
  volume_m3: number
  units: number
  duty_pct: number
  is_radioelectronics: boolean
  requires_cz: boolean
}

export interface ContractClauseMeta {
  key: string
  label: string
  default: boolean
}

export interface ContractMeta {
  id: string
  short: string
  title: string
  badge: string
  description: string
  counterparty_label: string
  default_fee_pct: number
  clauses: ContractClauseMeta[]
}

export interface ContractGenerateResponse {
  ok: boolean
  contract_id: string
  filename: string
  size_bytes: number
  applied_clauses: string[]
  rates_date: string
  fx_rate: number
  docx_base64: string
}

export interface AgentProfile {
  agent_name: string
  agent_inn: string
  agent_director: string
}

export type SignRole = 'payer' | 'agent' | 'partner'

export interface SignParty {
  name: string
  inn: string
  director: string
}

export interface SignRecord {
  role: SignRole
  method: 'cades_kep' | 'pep_63fz'
  signer_name: string
  signer_inn: string
  cert_subject: string
  thumbprint: string
  cert_valid_to: string
  signed_at: string
  sig_sha256: string
  has_cades_sig: boolean
}

export interface SignEnvelope {
  id: string
  status: 'pending' | 'partially_signed' | 'completed'
  client_contract_id: string
  payer: SignParty
  agent: SignParty
  partner: SignParty
  amount: number
  currency: Currency
  tax_mode: TaxMode
  agent_fee_pct: number
  revshare_pct: number
  documents: {
    agency: { title: string; filename: string; sha256: string }
    client: { title: string; filename: string; sha256: string }
  }
  signatures: Partial<Record<SignRole, SignRecord>>
  signed_count: number
  audit_seal_sha256: string
  signing_links: Record<SignRole, string>
  pep_codes?: Record<SignRole, string>
  role_pep_code?: string
  created_at: string
  updated_at: string
}

export interface ExportPartner {
  id: string
  rank: number
  name: string
  legal_name: string
  inn: string
  fts_license: string
  cn_hubs: string
  url: string
  telegram: string
  best_for: string
  buyout_fee_pct: number
  fx_spread_pct: number
  broker_fee_rub: number
  cn_export_doc_usd: number
  min_order_usd: number
  vedboten_revshare_pct: number
  pros: string[]
  contract_scheme: string
}

export interface PartnerQuoteItem {
  partner_id: string
  rank: number
  name: string
  legal_name: string
  inn: string
  fts_license: string
  cn_hubs: string
  url: string
  telegram: string
  best_for: string
  contract_scheme: string
  pros: string[]
  buyout_fee_pct: number
  fx_spread_pct: number
  broker_fee_rub: number
  cn_export_doc_usd: number
  min_order_usd: number
  vedboten_revshare_pct: number
  goods_rub: number
  buyout_fee_rub: number
  fx_spread_rub: number
  cn_export_doc_rub: number
  freight_total_rub: number
  duty_rub: number
  customs_fee_rub: number
  import_vat_rub: number
  cz_total_rub: number
  cash_out_rub: number
  net_landed_cost_rub: number
  overhead_pct: number
  cost_per_unit_rub: number
  cost_per_kg_rub: number
  vedboten_revshare_rub: number
  below_min_order: boolean
  is_best_net: boolean
}

export interface PartnersQuoteResponse {
  ok: boolean
  rates_date: string
  amount_cny: number
  quotes: PartnerQuoteItem[]
}

export interface MpCategoryTariff {
  id: string
  name: string
  wb_comm: number
  ozon_comm: number
  buyout_pct: number
  drr_pct: number
  cz_required: boolean
}

export interface FboWarehouse {
  id: string
  marketplace: string
  name: string
  delivery_per_pallet_rub: number
  delivery_per_box_rub: number
  pallet_wrap_rub: number
  acceptance_per_unit_rub: number
}

export interface MarketplaceSkuInfo {
  marketplace: string
  sku_id: string
  vendor_code: string
  title: string
  barcode: string
  category_name: string
  retail_price_rub: number
  commission_fbo_pct: number | null
  commission_fbs_pct: number | null
  logistics_fbo_rub: number | null
  logistics_fbs_rub: number | null
}

export interface FboPackingResult {
  warehouse_id: string
  warehouse_name: string
  marketplace: string
  partner_name: string
  sku_title: string
  vendor_code: string
  barcode: string
  hs_code: string
  total_units: number
  units_per_box: number
  total_boxes: number
  box_volume_m3: number
  total_volume_m3: number
  total_gross_kg: number
  pallets_required: number
  shipment_type: string
  rf_fbo_delivery_rub: number
  palletizing_rub: number
  acceptance_rub: number
  cz_codes_rub: number
  cn_labeling_rub: number
  fbo_total_cost_rub: number
  fbo_cost_per_unit_rub: number
}

export interface FboPackingResponse {
  ok: boolean
  packing: FboPackingResult
  filename?: string
  size_bytes?: number
  xlsx_base64?: string
}

export interface CzProductGroup {
  code: string
  name: string
  tnved_prefixes: string[]
  mandatory_2026: boolean
  fts_doc_type: string
  note: string
}

export interface CzCisInfo {
  cis: string
  gtin: string
  product_name: string
  status: string
  owner_inn: string
  product_group: string
  emission_type: string
}

export interface CzOrderSpec {
  product_group: string
  product_group_name: string
  mandatory_2026: boolean
  gtin: string
  tnved_code: string
  quantity: number
  code_price_rub: number
  emission_cost_rub: number
  suz_order_payload: Record<string, unknown>
  fts_introduce_payload: Record<string, unknown>
  checklist: string[]
  dry_run: boolean
}

export interface CardDraftResult {
  dry_run: boolean
  vendor_code: string
  ean13: string
  tnved_code: string
  vat_label: string
  requires_cz_detected: boolean
  warnings: string[]
  wb_title_len: number
  ozon_title_len: number
  ozon_v3_draft: Record<string, unknown>
  wb_v2_draft: Record<string, unknown>
}

export interface CardDraftResponse {
  ok: boolean
  draft: CardDraftResult
  filename?: string
  size_bytes?: number
  xlsx_base64?: string
}

export interface RfOffer {
  marketplace: 'wb' | 'ozon' | 'ym' | string
  sku_id: string
  title: string
  price_rub: number
  old_price_rub: number
  rating: number
  reviews: number
  seller: string
  url: string
  is_outlier: boolean
  outlier_reason: string
}

export interface RfPriceStats {
  count: number
  min: number
  p25: number
  median: number
  p75: number
  max: number
  trimmed_median: number
}

export interface RfCompareReport {
  query: string
  total_offers: number
  clean_offers: number
  best_deal: RfOffer | null
  stats: RfPriceStats
  by_marketplace: Record<string, RfPriceStats>
  recommended_retail_price_rub: number
  search_links: { wb: string; ozon: string; ym: string }
  offers: RfOffer[]
  diagnostics: Record<string, { status: string; count?: number; http_status?: number; message?: string }>
  cached?: boolean
}

export interface Supplier1688CandidateRow {
  offer_id: string
  title: string
  supplier_name: string
  url: string
  image_url: string
  list_price_cny: number
  verified_quote_cny: number | null
  normalized_price_cny: number
  normalized_price_rub: number
  price_source: string
  moq: number
  meets_moq: boolean
  location: string
  repurchase_rate_pct: number | null
  has_fapiao_invoice: boolean | null
  match_tier: 'exact' | 'equivalent' | 'excluded' | 'unverified'
  match_reason: string
  source: string
  is_reference_offer: boolean
}

export interface Sourcing1688Report {
  fingerprint: string
  fingerprint_cached: boolean
  title: string
  base_qty: number
  cny_rate: number
  reference_price_cny: number
  best_factory: Supplier1688CandidateRow | null
  savings_per_unit_cny: number
  savings_pct: number
  savings_batch_rub: number
  exact_count: number
  equivalent_count: number
  excluded_count: number
  exact_candidates: Supplier1688CandidateRow[]
  equivalent_candidates: Supplier1688CandidateRow[]
  excluded_candidates: Supplier1688CandidateRow[]
  warnings: string[]
  negotiation_script: { zh: string; ru: string }
  search_links_1688: { keyword_search: string; image_search_home: string }
  diagnostics?: Record<string, { status: string; provider?: string; mode?: string; cost_usd?: number; message?: string }>
}

export interface BootstrapResponse {
  ok: boolean
  knowledge_date: string
  brand: {
    name: string
    subtitle: string
    bot_username: string
    bot_url: string
    contact: string
    company_name: string
  }
  rates: RatesData
  defaults: {
    agent_fee_pct: number
    fx_spread_pct: number
    duty_pct: number
    spot_kbk: string
    cz_code_gross_rub: number
  }
  cargo_profiles: Record<string, CargoProfile>
  contracts?: ContractMeta[]
  agent_profile?: AgentProfile
  export_partners?: ExportPartner[]
  mp_categories?: MpCategoryTariff[]
  fbo_warehouses?: FboWarehouse[]
  cz_groups?: CzProductGroup[]
  faq: FaqItem[]
}

export interface QuoteResponse {
  ok: boolean
  rates_date: string
  fx_rate: number
  tax_label: string
  channel_label: string
  result: {
    goods_rub: number
    spread_rub: number
    fee_net_rub: number
    agent_vat_rub: number
    freight_rub: number
    customs_value_rub: number
    duty_rub: number
    customs_fee_rub: number
    import_vat_rate_pct: number
    import_vat_rub: number
    deductible: boolean
    cash_out_rub: number
    net_cost_rub: number
    pay_infra_nonrecov_rub: number
    pay_infra_pct: number
    need_unk: boolean
    st40_delta_duty_rub: number
    st40_delta_vat_rub: number
  }
  comparison: Array<{
    label: string
    channel: ChannelCode
    net_cost_rub: number
    cash_out_rub: number
    pay_infra_nonrecov_rub: number
    pay_infra_pct: number
  }>
}

export interface RouteItem {
  route: string
  short: string
  name: string
  days_range: string
  is_eaeu_transit: boolean
  freight_total_rub: number
  freight_pre_border_rub: number
  duty_rub: number
  customs_fee_rub: number
  import_vat_rub: number
  cz_total_rub: number
  spot_security_deposit_rub: number
  cash_out_rub: number
  net_landed_cost_rub: number
  overhead_pct: number
  cost_per_kg_rub: number
  cost_per_unit_rub: number
}

export interface LogisticsResponse {
  ok: boolean
  rates_date: string
  goods_rub: number
  amount_cny: number
  recommended_route: string
  spot_kbk: string
  routes: RouteItem[]
}

export interface BreakevenResponse {
  ok: boolean
  result: {
    revenue_gross_rub: number
    vatable_costs_gross_rub: number
    cost_share_pct: number
    be_5_vs_22_pct: number
    be_7_vs_22_pct: number
    profit_on_5_rub: number
    profit_on_7_rub: number
    profit_on_22_rub: number
    recommended_rate: string
    rationale: string
  }
  curve: Array<{
    share_pct: number
    profit_5: number
    profit_7: number
    profit_22: number
  }>
}

export interface ContourResponse {
  ok: boolean
  recommendation: {
    contour_code: string
    title: string
    risk_level: 'low' | 'medium' | 'high'
    summary: string
    action_items: string[]
    warnings: string[]
  }
}

export interface TnvedHit {
  code: string
  title: string
  duty_rate_raw: string
  duty_pct: number | null
  source: string
}

export interface TnvedResponse {
  ok: boolean
  query: string
  hits: TnvedHit[]
}

export interface LeadContext {
  amount?: number
  currency?: string
  tax_mode?: string
  summary?: string
  partner_name?: string
  deal_amount_rub?: number
  commission_rub?: number
}

export interface SignPrefill {
  partnerId?: string
  amount?: number
  currency?: Currency
  taxMode?: TaxMode
}

export interface UnitEconItem {
  preset: 'wb_fbo' | 'wb_fbs' | 'ozon_fbo' | 'ozon_fbs'
  marketplace: string
  scheme: string
  short: string
  tax_mode: string
  retail_price_rub: number
  units: number
  net_landed_cost_per_unit_rub: number
  cash_out_per_unit_rub: number
  defect_rub: number
  commission_pct: number
  commission_rub: number
  buyout_pct: number
  effective_logistics_rub: number
  acquiring_rub: number
  storage_rub: number
  fulfillment_rub: number
  ads_drr_rub: number
  mp_total_costs_rub: number
  output_vat_rub: number
  mp_services_vat_credit_rub: number
  vat_payable_on_sale_rub: number
  income_tax_rub: number
  total_taxes_rub: number
  net_profit_per_unit_rub: number
  net_profit_batch_rub: number
  batch_revenue_rub: number
  batch_investment_cash_rub: number
  margin_pct: number
  roi_pct: number
  breakeven_price_rub: number
  target_price_25pct_rub: number
}

export interface UnitEconResponse {
  ok: boolean
  recommended_preset: string
  results: UnitEconItem[]
}

export interface UnitEconPrefill {
  netCostPerUnit: number
  cashPerUnit: number
  units: number
  taxMode: TaxMode
  retailPrice?: number
  partnerId?: string
  partnerName?: string
  amount?: number
  currency?: Currency
  dealAmountRub?: number
  commissionRub?: number
}
