#!/usr/bin/env bash
# Tüm sunucu yedeğini geri yükler (Faz 6). Yeni sunucuda önce normal kurulum (Deploy) yapılmış olmalı.
# Kullanım:  bash ~/yephiel/scripts/geri-yukle.sh ~/yephiel-yedek/20261209-2200
# DİKKAT: Bu sunucudaki mevcut veritabanı ve dosyalar yedektekiyle DEĞİŞTİRİLİR.
set -euo pipefail
cd "$(dirname "$0")/.."
SRC="${1:?Yedek klasörünü yaz: bash scripts/geri-yukle.sh ~/yephiel-yedek/TARIH}"
[ -f "$SRC/db.sql.gz" ] && [ -f "$SRC/data.tgz" ] || { echo "HATA: $SRC içinde db.sql.gz ve data.tgz yok"; exit 1; }
set -a; . ./.env.generated; set +a
echo ">> Uygulama durduruluyor"
sudo docker compose stop api bot
echo ">> Veritabanı geri yükleniyor"
gunzip -c "$SRC/db.sql.gz" | sudo docker compose exec -T db psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null
echo ">> Dosyalar geri yükleniyor"
sudo docker compose run --rm --no-deps -T --entrypoint sh api -c "rm -rf /srv/data/* && tar xzf - -C /srv" \
  < "$SRC/data.tgz"
sudo docker compose up -d
echo "Tamam. Telegram'da /ozet ile kontrol et. Alan adı değiştiyse /baglan ile hesapları yeniden bağla."
