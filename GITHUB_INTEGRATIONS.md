# GitHub-проекты, подключённые в помощь боту (проверка 23.12.2026)

Бот остаётся **лёгким и рабочим из коробки** (zero extra mandatory deps), но поддерживает **каскадное подключение проверенных open-source проектов с GitHub** — по принципу `Tier 0 → Tier 1 → Tier 2 → Tier 3 → Tier 4`.

## 1. Рекомендованный стек (коммерчески безопасные лицензии)

| Уровень | Проект на GitHub | Лицензия | Зачем нужен | Как подключено в боте |
|---|---|---|---|---|
| **Tier 0** | Built-in `httpx` + SSRF-guard | BSD-3 | Быстрое чтение статических карточек (Alibaba, Made-in-China, обычные сайты) | Включено по умолчанию |
| **Tier 1** | [`lexiforest/curl_cffi`](https://github.com/lexiforest/curl_cffi) (`0.17.1`) | **Apache-2.0** | TLS/JA3 + HTTP/2/HTTP/3 имитация Chrome/Firefox — в 50–100× быстрее браузера, проходит базовый Cloudflare/DataDome | Автоподхват в `core/product_parser.py` после `pip install curl_cffi` |
| **Extractor** | [`scrapinghub/extruct`](https://github.com/scrapinghub/extruct) | **BSD-3-Clause** | Детерминированное извлечение `JSON-LD`, `Microdata`, `OpenGraph`, `RDFa` | Автоподхват в `core/product_parser.py` после `pip install extruct` |
| **Tier 2** | [`unclecode/crawl4ai`](https://github.com/unclecode/crawl4ai) (`v0.8.5`) | **Apache-2.0** | JS-рендеринг, Shadow DOM flattening и 3-уровневый антибот-эскалатор в Docker (`:11235`) | Профиль `scraper` в `docker-compose.yml` + `CRAWL4AI_URL` в `.env` |
| **Tier 2 (alt)** | [`Kaliiiiiiiiii-Vinyzu/patchright`](https://github.com/Kaliiiiiiiiii-Vinyzu/patchright) (`v1.64.4`) | **Apache-2.0** | Пропатченный Playwright без утечки CDP `Runtime.enable` | Для собственного Playwright-микросервиса (`SCRAPER_API_URL`) |
| **Tier 2 (alt)** | [`D4Vinci/Scrapling`](https://github.com/D4Vinci/Scrapling) (`0.5.1`) | **BSD-3-Clause** | Фреймворк парсинга (включает Patchright + встроенный MCP-сервер) | Опционально в `requirements.txt` |
| **Tier 3 (1688)** | [`buxian-trade/1688-product-scraper-pro`](https://github.com/buxian-trade/1688-product-scraper-pro) | **MIT** | JSON-сбор с **1688.com без логина/куки**: `priceTiers`, `weight_g`, `dimension`, `MOQ`, `skuProps` | Нативная поддержка в `core/product_parser.py` (`APIFY_TOKEN`) |
| **1688 reference** | [`77hu/scapy_1688`](https://github.com/77hu/scapy_1688) | см. репо | Референс Playwright + persistent Edge session + LLM-разбор SKU (CN→RU) | Используйте как основу при локальном парсинге 1688 |
| **ТН ВЭД ЕАЭС** | [`luxtendebant-ux/TN_VED`](https://github.com/luxtendebant-ux/TN_VED) | открытая база | Официальный **ТН ВЭД ЕАЭС / ЕТТ** (`18 306` записей, `13 294` 10-значных кода, ред. 01.11.2026) | Адаптер `core/tnved_lookup.py` + `TNVED_DB_PATH=data/tnved_eec.json` |
| **ТН ВЭД AI (ref)** | [`TilebaldievSanzhar/FEAP`](https://github.com/TilebaldievSanzhar/FEAP) | см. репо | Каскадный LLM-классификатор ТН ВЭД ЕАЭС (ОПИ + 36 мер НТР) | Референс архитектуры подбора 10-значного кода |
| **Anti-detect** | [`daijro/camoufox`](https://github.com/daijro/camoufox) (`0.5.9`) | **MPL-2.0 / MIT** | C++-пропатченный Firefox для сложных антиботов (Akamai/Turnstile, ~780 МБ) | Опциональный отдельный сервис |

## 2. Важные оговорки по лицензиям (читать перед коммерческим запуском!)

- **⚠️ [`g1879/DrissionPage`](https://github.com/g1879/DrissionPage)** — отличный инструмент для 1688/Taobao, **НО** его лицензия разрешает только личное/некоммерческое использование без отдельного разрешения автора. **В коммерческий бот напрямую не встраивать!**
- **⚠️ [`ultrafunkamsterdam/nodriver`](https://github.com/ultrafunkamsterdam/nodriver)** — распространяется под **AGPL-3.0**. При запуске на своём сервере для клиентов §13 AGPL требует раскрытия исходного кода сервиса. Используйте **`curl_cffi` / `patchright` (Apache-2.0)** вместо него.

## 3. Быстрое включение усилений

```bash
# 1) Лёгкий буст без браузера (TLS Chrome + JSON-LD/Microdata):
pip install curl_cffi extruct

# 2) Полный JS/антибот-рендерер Crawl4AI в Docker:
docker compose --profile scraper up -d
# Добавьте в .env: CRAWL4AI_URL=http://crawl4ai:11235

# 3) Готовый 1688 без логина/куки (через MIT-актор 1688-product-scraper-pro):
# Добавьте в .env: APIFY_TOKEN=apify_api_xxx

# 4) Локальная база 10-значных кодов ТН ВЭД ЕАЭС (luxtendebant-ux/TN_VED):
bash scripts/fetch_github_helpers.sh

# 5) Собственный микросервис парсинга (curl_cffi + Patchright + extruct, Apache-2.0/BSD-3):
docker compose --profile scraper-local up -d --build
# В .env: SCRAPER_SERVICE_TOKEN=secret, SCRAPER_API_URL=http://scraper-local:8089/scrape, SCRAPER_API_KEY=secret

# 6) Распознавание скриншотов 1688/Taobao (Vision LLM):
# В .env: VISION_BASE_URL=https://api.openai.com/v1 (или Ollama http://localhost:11434/v1)
#         VISION_API_KEY=sk-... (для Ollama пусто), VISION_MODEL=gpt-4o-mini (или qwen2.5vl:7b)
```
