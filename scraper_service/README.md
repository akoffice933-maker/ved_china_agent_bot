# Self-hosted Scraper Microservice (`curl_cffi` + `Patchright` + `extruct`)

Отдельный лёгкий HTTP-сервис на коммерчески безопасных лицензиях (**Apache-2.0 / BSD-3-Clause**) для обхода JS-рендеринга и базовой антибот-защиты (Alibaba, Made-in-China, 1688/Taobao с сохранённой сессией).

## Запуск через Docker Compose (из корня `ved_china_agent_bot/`)

```bash
# В .env добавьте:
# SCRAPER_SERVICE_TOKEN=your-strong-secret
# SCRAPER_API_URL=http://scraper-local:8089/scrape
# SCRAPER_API_KEY=your-strong-secret

docker compose --profile scraper-local up -d --build
curl http://127.0.0.1:8089/health
```

## Использование cookie-сессии для 1688 / Taobao (по паттерну `77hu/scapy_1688`)

1. Один раз вручную войдите в 1688 / Taobao через Chromium/Playwright и сохраните `storage_state.json`.
2. Положите файл в `./scraper_data/storage_state.json` — сервис автоматически подхватит его на каждом запросе.
3. Если сессия истекла и площадка показала капчу — сервис честно вернёт `X-Scraper-Blocked: true` (`blocked: true`), и бот предложит пользователю **скинуть скриншот карточки** (распознавание Vision LLM) либо уточнить цену/вес вручную!

## Безопасность

- Встроенная **SSRF-защита** (блокировка `localhost`, приватных/loopback/link-local/DNS-внутренних IP).
- Защита токеном `SCRAPER_SERVICE_TOKEN` (`Authorization: Bearer ...` или `?api_key=...`).
- Per-domain rate limiting (`RATE_LIMIT_PER_MIN=30`).
