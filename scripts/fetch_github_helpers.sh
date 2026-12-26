#!/usr/bin/env bash
# Опциональная загрузка открытых GitHub-ресурсов для VED China Agent Bot.
# Запускать вручную из корня ved_china_agent_bot/.
set -euo pipefail

mkdir -p data

echo "[1/2] Загрузка базы ТН ВЭД ЕАЭС (GitHub: luxtendebant-ux/TN_VED)..."
if curl -fsSL "https://raw.githubusercontent.com/luxtendebant-ux/TN_VED/main/data/tnved_eec.json" -o data/tnved_eec.json; then
  echo "  -> OK: data/tnved_eec.json ($(wc -c < data/tnved_eec.json) bytes)"
else
  echo "  -> Не удалось скачать напрямую (проверьте имя ветки/файла в https://github.com/luxtendebant-ux/TN_VED/tree/main/data)"
  rm -f data/tnved_eec.json
fi

echo "[2/2] Рекомендованные Python-усилители (Apache-2.0 / BSD-3-Clause):"
echo "  pip install curl_cffi extruct"
echo "  docker compose --profile scraper up -d   # unclecode/crawl4ai:0.8.5"
