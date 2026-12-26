# Деплой на Supabase + Vercel (Serverless Webhook + Cloud MCP)

Проект полностью подготовлен для развёртывания **без VPS**: база данных **Supabase (Postgres + RLS)** + serverless-эндпоинты **Vercel** (`/webhook`, `/mcp`, `/health`, `/set-webhook`).

## 1. Настройка Supabase

1. Создайте новый проект в Supabase.
2. Откройте **SQL Editor** и выполните миграцию **`supabase/migrations/001_init.sql`**.
   Создаются таблицы: `leads`, `calc_logs`, `bot_sessions` *(персистентное FSM-состояние aiogram между холодными стартами Vercel)*, `cbr_rates_cache`, `tnved_codes` *(с полнотекстовым индексом)* + представление `v_bot_stats` + **Row Level Security (RLS)**.
3. Скопируйте в **Settings → API**:
   - `SUPABASE_URL`
   - `SUPABASE_SERVICE_ROLE_KEY` *(хранить СТРОГО на сервере Vercel — НИКОГДА не отдавать в браузер!)*

## 2. Переменные окружения в Vercel (Project → Settings → Environment Variables)

Обязательные:
```env
BOT_TOKEN=1234567890:...
ADMIN_USER_IDS=123456789
SUPABASE_URL=https://xxxx.supabase.co
SUPABASE_SERVICE_ROLE_KEY=eyJhbG...
TELEGRAM_WEBHOOK_SECRET=<случайная строка 32+ символа>
MCP_AUTH_TOKEN=<случайная строка 32+ символа>
ADMIN_SETUP_TOKEN=<случайная строка 32+ символа>
```

Опциональные (рекомендуются):
```env
LLM_PROVIDER=openai_compat
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini
VISION_MODEL=gpt-4o-mini       # распознавание скриншотов 1688/Taobao прямо на Vercel!
APIFY_TOKEN=apify_api_...      # 1688 без логина/куки (buxian-trade/1688-product-scraper-pro)
SCRAPER_API_URL=https://...    # внешний scraper_service (на Railway/Render/VPS)
SCRAPER_API_KEY=...
```

## 3. Деплой на Vercel

```bash
cd ved_china_agent_bot
npx vercel --prod
```
*(Либо загрузите папку в GitHub-репозиторий и импортируйте в Vercel — `vercel.json` и облегчённый `requirements.txt` подхватятся автоматически, а `.vercelignore` отбросит тяжёлый `scraper_service/`, тесты и локальные БД.)*

## 4. Привязка Telegram Webhook (один раз после деплоя)

```bash
curl -X POST https://ВАШ-ПРОЕКТ.vercel.app/set-webhook \
  -H "Authorization: Bearer <ADMIN_SETUP_TOKEN>"
```

Проверка:
```bash
curl https://ВАШ-ПРОЕКТ.vercel.app/health
```
Ожидаемый ответ: `"storage_backend": "supabase"`, `"supabase_connected": true`, `"mcp_tools": 16`.

## 5. Важное архитектурное ограничение Vercel Serverless

- **Браузерный скрапер (`scraper_service/` с Chromium / `Patchright` / `Crawl4AI`) нельзя запустить внутри функции Vercel** (лимит бандла `250 МБ`, нет долгоживущего Chrome).
- На Vercel **100% нативно работают**: прямой парсер `httpx`, **MIT-актор 1688 через `APIFY_TOKEN`**, **распознавание скриншотов 1688/Taobao через Vision LLM**, все расчёты **2026 г.**, генерация **Word `.docx`**, **Supabase Postgres** и **облачный MCP `/mcp`**.
- Для обхода капчи через `Patchright` вынесите `scraper_service/` на отдельный дешёвый Railway / Render / VPS и укажите его URL в `SCRAPER_API_URL`.
