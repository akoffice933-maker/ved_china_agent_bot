-- 002_partner_crm.sql
-- Партнёрская CRM-надстройка (RevShare 24 мес., UTM-аналитика трафика, фиксация ИНН)

ALTER TABLE public.leads
  ADD COLUMN IF NOT EXISTS utm_source text DEFAULT '',
  ADD COLUMN IF NOT EXISTS utm_campaign text DEFAULT '',
  ADD COLUMN IF NOT EXISTS client_inn text DEFAULT '',
  ADD COLUMN IF NOT EXISTS partner_name text DEFAULT '',
  ADD COLUMN IF NOT EXISTS deal_amount_rub numeric(14, 2) DEFAULT 0,
  ADD COLUMN IF NOT EXISTS commission_rub numeric(14, 2) DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_leads_utm_source ON public.leads (utm_source);
CREATE INDEX IF NOT EXISTS idx_leads_client_inn ON public.leads (client_inn);
CREATE INDEX IF NOT EXISTS idx_leads_partner_name ON public.leads (partner_name);

CREATE OR REPLACE VIEW public.v_partner_summary AS
SELECT
  COALESCE(NULLIF(utm_source, ''), 'direct') AS utm_source,
  COUNT(*) AS total_leads,
  COUNT(*) FILTER (WHERE status IN ('won', 'paid')) AS closed_deals,
  COALESCE(SUM(deal_amount_rub), 0)::numeric(14, 2) AS total_deal_volume_rub,
  COALESCE(SUM(commission_rub), 0)::numeric(14, 2) AS total_commission_rub
FROM public.leads
GROUP BY COALESCE(NULLIF(utm_source, ''), 'direct')
ORDER BY total_commission_rub DESC, total_leads DESC;
