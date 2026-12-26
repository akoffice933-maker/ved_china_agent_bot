-- 003_esign_envelopes.sql
-- 3-сторонние пакеты договоров (Плательщик ↔ VedBoten Агент ↔ Партнёр)
-- и журнал подписания ЭЦП (КриптоПро КЭП CAdES-BES / 63-ФЗ ПЭП + SHA-256 Audit Trail)

CREATE TABLE IF NOT EXISTS public.sign_envelopes (
  id text PRIMARY KEY,
  status text NOT NULL DEFAULT 'pending',
  client_contract_id text NOT NULL DEFAULT 'payment_agent',
  payer_name text NOT NULL DEFAULT '',
  payer_inn text NOT NULL DEFAULT '',
  payer_director text NOT NULL DEFAULT '',
  agent_name text NOT NULL DEFAULT '',
  agent_inn text NOT NULL DEFAULT '',
  agent_director text NOT NULL DEFAULT '',
  partner_name text NOT NULL DEFAULT '',
  partner_inn text NOT NULL DEFAULT '',
  partner_director text NOT NULL DEFAULT '',
  amount numeric(14, 2) NOT NULL DEFAULT 0,
  currency text NOT NULL DEFAULT 'CNY',
  tax_mode text NOT NULL DEFAULT 'osno22',
  agent_fee_pct numeric(5, 2) NOT NULL DEFAULT 2.5,
  revshare_pct numeric(5, 2) NOT NULL DEFAULT 0.4,
  agency_contract_filename text NOT NULL DEFAULT '',
  agency_contract_sha256 text NOT NULL DEFAULT '',
  client_contract_filename text NOT NULL DEFAULT '',
  client_contract_sha256 text NOT NULL DEFAULT '',
  payload_json jsonb NOT NULL DEFAULT '{}'::jsonb,
  signatures_json jsonb NOT NULL DEFAULT '{}'::jsonb,
  audit_seal_sha256 text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_sign_envelopes_status ON public.sign_envelopes (status);
CREATE INDEX IF NOT EXISTS idx_sign_envelopes_payer_inn ON public.sign_envelopes (payer_inn);
CREATE INDEX IF NOT EXISTS idx_sign_envelopes_partner_inn ON public.sign_envelopes (partner_inn);
CREATE INDEX IF NOT EXISTS idx_sign_envelopes_created_at ON public.sign_envelopes (created_at DESC);

ALTER TABLE public.sign_envelopes ENABLE ROW LEVEL SECURITY;
