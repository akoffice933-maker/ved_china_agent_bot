-- Миграция Supabase / Postgres для VED China Agent Bot (2026)
-- Применяется в Supabase SQL Editor (или через Supabase MCP/CLI при подключении).

create extension if not exists pgcrypto;

-- 1. Заявки клиентов (лиды)
create table if not exists public.leads (
    id bigserial primary key,
    created_at timestamptz not null default now(),
    tg_user_id bigint,
    tg_username text default '',
    company_name text default '',
    contact text not null,
    amount numeric(18, 2),
    currency text default '',
    tax_mode text default '',
    channel text default '',
    comment text default '',
    status text not null default 'new'
);
create index if not exists idx_leads_created_at on public.leads (created_at desc);
create index if not exists idx_leads_status on public.leads (status);

-- 2. Журнал расчётов (КП, логистика, ссылки, скриншоты)
create table if not exists public.calc_logs (
    id bigserial primary key,
    created_at timestamptz not null default now(),
    tg_user_id bigint,
    kind text not null,
    payload_json jsonb not null default '{}'::jsonb
);
create index if not exists idx_calc_logs_created_at on public.calc_logs (created_at desc);
create index if not exists idx_calc_logs_user on public.calc_logs (tg_user_id);

-- 3. Персистентное FSM-состояние для Vercel Serverless (замена in-memory MemoryStorage!)
-- Позволяет кнопкам «ОСНО ↔ УСН», «Уточнить цену», «Скачать КП .docx» переживать cold start.
create table if not exists public.bot_sessions (
    session_key text primary key,
    state_name text,
    data_json jsonb not null default '{}'::jsonb,
    updated_at timestamptz not null default now()
);

-- 4. Кэш курсов ЦБ РФ (общий между лямбдами Vercel)
create table if not exists public.cbr_rates_cache (
    id integer primary key check (id = 1),
    rate_date text not null,
    cny numeric(12, 6) not null,
    usd numeric(12, 6) not null,
    eur numeric(12, 6) not null,
    key_rate numeric(6, 3) not null default 14.000,
    updated_at timestamptz not null default now()
);

-- 5. Опциональный справочник 10-значных кодов ТН ВЭД ЕАЭС (совместимо с luxtendebant-ux/TN_VED)
create table if not exists public.tnved_codes (
    code text primary key,
    title text not null,
    duty_rate_raw text default '',
    duty_pct numeric(6, 2),
    source text not null default 'ЕЭК / tnved_eec.json',
    search_vec tsvector generated always as (to_tsvector('russian', coalesce(title, ''))) stored
);
create index if not exists idx_tnved_search on public.tnved_codes using gin (search_vec);

-- 6. Включаем Row Level Security (RLS) на ВСЕХ таблицах!
-- С ключом service_role (только на бэкенде Vercel / бота) RLS обходится;
-- публичный anon-ключ НЕ сможет читать или менять клиентские заявки и логи.
alter table public.leads enable row level security;
alter table public.calc_logs enable row level security;
alter table public.bot_sessions enable row level security;
alter table public.cbr_rates_cache enable row level security;
alter table public.tnved_codes enable row level security;

-- Разрешаем публичное чтение ТОЛЬКО неперсональных справочников (при желании фронтенда)
drop policy if exists "tnved_public_read" on public.tnved_codes;
create policy "tnved_public_read" on public.tnved_codes for select using (true);

drop policy if exists "cbr_public_read" on public.cbr_rates_cache;
create policy "cbr_public_read" on public.cbr_rates_cache for select using (true);

-- Представление для быстрой аналитики (в Supabase Studio)
-- security_invoker = on обязателен для прохождения Supabase Security Linter (иначе обходит RLS!)
create or replace view public.v_bot_stats
with (security_invoker = on) as
select
    (select count(*) from public.leads) as leads_count,
    (select count(*) from public.calc_logs) as calcs_count,
    (select count(distinct tg_user_id) from public.calc_logs where tg_user_id is not null) as unique_users;

revoke all on public.v_bot_stats from public, anon, authenticated;
grant select on public.v_bot_stats to service_role;
