# ИИ-агент ВЭД (ООО РФ → Китай, 2026) — Telegram-бот

Клиентский Telegram-бот (`aiogram 3.x`) для сервиса платёжного агента и ВЭД-консалтинга.
Работает **сразу из коробки в офлайн-режиме** (точные детерминированные расчёты и база правил РФ/КНР 2026 без внешних API-ключей) и поддерживает **опциональное подключение любой LLM** (OpenAI / DeepSeek / OpenRouter / Ollama / YandexGPT / GigaChat) через `.env` с function/tool-calling.

## Возможности

- **🧮 Пошаговый калькулятор партии** (`CNY / USD / EUR / RUB`, режимы `ОСНО 22% / 10%`, `УСН ≤20 млн`, `УСН 5% / 7%`, `ст. 150 НК РФ`): считает спред FX, вознаграждение, НДС 22% на агента, пошлину, ввозной НДС, риск ст. 40 ТК ЕАЭС, обязанность УНК (181-И / № 7489-У) и сравнивает 4 официальных канала (Банк А, Агент ОСНО, Агент УСН, ФЗ № 282-ФЗ).
- **📄 Автогенерация документов Word (`.docx`)**:
  - Брендированное **Коммерческое предложение (КП)** со сравнением каналов;
  - Проект **Отчёта агента по ст. 1008 ГК РФ** с защитным разделением транзита, спреда и вознаграждения.
- **🔗 Расчёт полной цены по ссылке ИЛИ скриншоту товара (`/link`, URL или фото прямо в чат)**: парсит карточки с **Alibaba, 1688, Made-in-China, Taobao, Tmall, AliExpress** (каскад `httpx → curl_cffi → Crawl4AI → Apify 1688 → scraper_service`) либо **фото/скриншот карточки 1688/Taobao** через Vision LLM (`gpt-4o-mini` / `qwen2.5-vl` / `ollama qwen2.5vl:7b`) + локальный OCR-фолбэк! Автоматически обогащается 10-значными кодами из локальной базы **ТН ВЭД ЕАЭС** (`data/tnved_eec.json`), считает **все 5 официальных маршрутов**, **7 шагов действий**, пересчёт `ОСНО ↔ УСН`, ручное уточнение и выгрузку **КП + схемы в Word (`.docx`)**.
- **🚢 Доставка и таможня 2026 (`/logistics`)**: полный Landed Cost по **5 официальным маршрутам** (`Море+ЖД`, `Прямое ЖД`, `Авто РФ`, `Авто ЕАЭС+СПОТ`, `Авиа`) и **3 профилям груза** (`500 кг электроника`, `LCL 500k CNY`, `FCL 40'HQ 18 т`) с разделением фрахта ДО/ПОСЛЕ границы ЕАЭС (ст. 40 ТК ЕАЭС), шкалой сборов **ПП РФ № 1638** (`1 231–73 860 ₽`), «Честным ЗНАКом» **0,61 ₽** и обеспечительным платежом СПОТ (ФЗ № 101-ФЗ).
- **🧭 Подбор маршрута (Контуры А / Б / В)**: учитывает ТН ВЭД, банк КНР (ВТБ Шанхай / региональный / Big 4), налоговый режим и блокирует подсанкционные маршруты (ручная эскалация, нулевая толерантность к A7A5).
- **⚖️ Калькулятор «УСН 5% / 7% vs НДС 22%»**: учитывает правило «12 кварталов» (ФЗ № 425-ФЗ) и рассчитывает точные точки безубыточности для B2B и B2C.
- **⚠️ Проверка риска агента-нерезидента**: расчёт потенциального доначисления **НДС 22/122** (ст. 148/161 НК РФ — даже на УСН) и налога у источника (ст. 309/310 НК РФ).
- **📑 Шаблоны 3 договорных оговорок и чеклист из 10 пунктов** перед отправкой денег.
- **💱 Живые курсы ЦБ РФ** (`cbr.ru/scripts/XML_daily.asp` с кэшем 4 часа и резервной базой от 23.12.2026).
- **💼 Админ-панель** (`ADMIN_USER_IDS`): калькулятор чистой маржи агента (ОСНО vs УСН 6%), статистика заявок, уведомления о лидах и экспорт базы в CSV (UTF-8 BOM для Excel).
- **💬 Свободный чат с ИИ**: понимает быстрые запросы вида `500000 юаней осн`, `100k usd без ндс`, вопросы по A7A5, УНК 7489-У, ФЗ № 282-ФЗ, ЕАЭС и ст. 40 ТК ЕАЭС. При подключённой LLM модель **обязана** вызывать функции расчёта (`calculate_import_quote`, `calculate_usn_breakeven`, `recommend_payment_contour`, `get_cbr_rates`) — цифры не галлюцинируются.

## Быстрый старт (локально)

```bash
cd ved_china_agent_bot
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# Укажите BOT_TOKEN (от @BotFather) и ваш Telegram ID в ADMIN_USER_IDS
python3 bot.py
```

## Запуск в Docker (одна команда)

```bash
cd ved_china_agent_bot
cp .env.example .env
# Заполните .env
docker compose up -d --build
docker compose logs -f
```
База заявок сохраняется в `./data/ved_agent.db`.

## Подключение LLM (опционально)

Бот работает **без LLM**, если `LLM_PROVIDER=none`. Для включения ИИ-диалога измените `.env`:

| Провайдер | `LLM_PROVIDER` | Основные переменные |
|---|---|---|
| OpenAI | `openai_compat` | `LLM_BASE_URL=https://api.openai.com/v1`, `LLM_API_KEY=...`, `LLM_MODEL=gpt-4o-mini` |
| DeepSeek | `openai_compat` | `LLM_BASE_URL=https://api.deepseek.com/v1`, `LLM_API_KEY=...`, `LLM_MODEL=deepseek-chat` |
| OpenRouter | `openai_compat` | `LLM_BASE_URL=https://openrouter.ai/api/v1`, `LLM_API_KEY=...`, `LLM_MODEL=...` |
| Локальная Ollama | `openai_compat` | `LLM_BASE_URL=http://localhost:11434/v1`, `LLM_MODEL=qwen2.5:14b` (ключ не нужен) |
| YandexGPT | `yandexgpt` | `YANDEX_API_KEY=...`, `YANDEX_FOLDER_ID=...` |
| GigaChat | `gigachat` | `GIGACHAT_AUTH_KEY=...` *(при ошибке TLS добавьте корневой сертификат Минцифры РФ в системное хранилище / контейнер)* |

При любой ошибке сети или таймауте внешнего API бот автоматически переключается на офлайн-движок.

## MCP-обвязка (Model Context Protocol)

В проект встроена готовая **MCP-обвязка** (спецификация JSON-RPC 2.0 `2025-03-26` / `2024-11-05`), работающая **без установки дополнительных SDK** в двух транспортах: **stdio** и **Streamable HTTP** (плюс опциональный мост `FastMCP` для официального `mcp` SDK).

- **16 Tools:** `get_cbr_rates`, `calculate_import_quote`, `compare_payment_channels`, `calculate_usn_breakeven`, `recommend_payment_contour`, `calculate_foreign_agent_vat_risk`, `calculate_agent_margin`, `generate_quote_docx`, `generate_agent_report_docx`, `search_ved_faq`, `save_client_lead`, `calculate_customs_fee_2026`, `calculate_landed_cost_route`, `compare_delivery_routes`, `analyze_product_url`, `analyze_product_image`.
- **8 Resources:** `ved://rates/cbr`, `ved://rules/2026`, `ved://clauses/third_party`, `ved://clauses/agency_rf`, `ved://clauses/crypto_282`, `ved://compliance/checklist`, `ved://faq/all`, `ved://logistics/customs_2026`.
- **3 Prompts:** `analyze_import_deal`, `usn_vs_osno_audit`, `prepayment_compliance_check`.

### Запуск MCP-сервера

```bash
# 1) stdio-режим (Claude Desktop / Cursor / VS Code / Cline)
python3 -m mcp_server.stdio_server

# 2) Streamable HTTP-режим (удалённые агенты / n8n / OpenWebUI / Docker)
export MCP_AUTH_TOKEN="your-secret-token"
python3 -m mcp_server.http_server --host 127.0.0.1 --port 8765

# 3) Docker (вместе с Telegram-ботом, общая папка ./data)
docker compose --profile mcp up -d --build
```

Готовые конфиги подключения лежат в `mcp_configs/`:
- `claude_desktop_config.json`
- `cursor_mcp.json`
- `vscode_mcp.json`

Для проверки в официальном инспекторе (при установленном `pip install "mcp[cli]"`):
```bash
mcp dev mcp_server/fastmcp_server.py
```

Лёгкий Python-клиент (stdio и HTTP) для вызова MCP-серверов из своих скриптов или бота: `core/mcp_client.py` (`python3 -m core.mcp_client`).

## Автотесты

```bash
pytest -v tests/
```

## Структура проекта

```text
ved_china_agent_bot/
├── bot.py                    # Точка входа (aiogram 3.x polling)
├── config.py                 # Настройки (.env парсится даже без python-dotenv)
├── core/
│   ├── knowledge_base.py     # Нормативы 23.12.2026, FAQ и системный промпт ИИ
│   ├── cbr_rates.py          # Асинхронный клиент ЦБ РФ + кэш + fallback
│   ├── calculator.py         # Финансовое ядро (КП, 5%/7% vs 22%, ст. 148/161, маржа)
│   ├── logistics.py          # Логистика/таможня 2026 (5 маршрутов, ПП № 1638, ЧЗ 0,61 ₽, СПОТ)
│   ├── product_parser.py     # SSRF-защищённый парсер карточек товаров + классификатор ВЭД 2026
│   ├── vision_extractor.py   # Vision LLM + OCR экстрактор фото/скриншотов 1688/Taobao (5-слойный JSON)
│   ├── tnved_lookup.py       # Поиск 10-значных кодов ТН ВЭД ЕАЭС (luxtendebant-ux/TN_VED)
│   ├── link_scheme.py        # Авторасчёт полной цены по ссылке/фото + схема действий (7 шагов)
│   ├── advisor.py            # Советник контуров А/Б/В и офлайн-парсер запросов
│   ├── documents.py          # Генераторы .docx (КП, Отчёт агента, КП+схема по ссылке)
│   ├── llm_agent.py          # Универсальный LLM-адаптер с Tool Calling
│   ├── mcp_client.py         # Лёгкий клиент stdio / Streamable HTTP MCP
│   └── storage.py            # SQLite хранилище лидов, логов и CSV-экспорт
├── scraper_service/          # Отдельный Docker-микросервис (curl_cffi + Patchright + extruct)
├── scripts/                  # fetch_github_helpers.sh (загрузка базы ТН ВЭД ЕАЭС)
├── mcp_server/               # Dual-mode MCP-сервер (stdio / Streamable HTTP / FastMCP)
├── mcp_configs/              # Готовые конфиги Claude Desktop / Cursor / VS Code
├── keyboards/menus.py        # Все Reply/Inline-клавиатуры
├── handlers/                 # Сценарии команд, расчёта, логистики, ссылок/фото, маршрута, документов, админки и чата
├── examples/                 # Примеры сгенерированных .docx (КП, Отчёт агента, КП+схема)
└── tests/                    # Автотесты (test_core, test_logistics, test_product_link, test_vision_and_scraper, test_mcp)
```

> **Дисклеймер:** Расчёты и шаблоны носят справочный характер и не заменяют индивидуальную налоговую/юридическую экспертизу по ВЭД. Схема принципиально исключает подсанкционный токен A7A5 и сеть A7 Network (OFAC TCO от 01.10.2026).
