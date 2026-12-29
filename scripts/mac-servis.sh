#!/usr/bin/env bash
# launchd'nin çalıştırdığı servisler (scripts/mac-mini-kur.sh kurar): mac-servis.sh api | bot | yedek
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="/opt/homebrew/opt/ffmpeg-full/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
# .env satırları olduğu gibi okunur; anahtarların içindeki $ gibi işaretler yorumlanmaz.
while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in ''|\#*) ;; *=*) export "${line?}" ;; esac
done < .env
case "${1:-}" in
  api) cd api && exec ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 ;;
  bot) exec .venv/bin/python -u bot/bot.py ;;
  yedek) exec bash scripts/mac-yedekle.sh ;;
  *) echo "Kullanım: $0 api|bot|yedek"; exit 2 ;;
esac
