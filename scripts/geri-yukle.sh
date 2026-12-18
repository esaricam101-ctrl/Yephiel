#!/usr/bin/env bash
# Tüm sunucu yedeğini geri yükler (Faz 6). Yeni sunucuda önce normal kurulum (Deploy) yapılmış olmalı.
# Kullanım:  bash ~/yephiel/scripts/geri-yukle.sh ~/yephiel-yedek/20261209-2200
# DİKKAT: Bu sunucudaki mevcut veritabanı ve dosyalar yedektekiyle DEĞİŞTİRİLİR.
set -euo pipefail
cd "$(dirname "$0")/.."
# Mac'te (Docker Desktop) sudo gerekmez; sunucuda (Linux) gerekir.
if [ "$(uname)" = Darwin ]; then
  export PATH="/Applications/Docker.app/Contents/Resources/bin:/usr/local/bin:$PATH"
  SUDO=""; DC_FILES="-f docker-compose.yml -f docker-compose.mac.yml"
  # Harici disk takılı ve yazılabilirse yedek oraya (FAT32'de tek dosya en fazla 4 GB), değilse iç diske.
  DISK="${YEPHIEL_DISK:-/Volumes/TOSHIBA}"
  if [ -d "$DISK" ] && [ -w "$DISK" ]; then YEDEK_KOK="$DISK/yephiel-yedek"; else YEDEK_KOK="$HOME/yephiel-yedek"; fi
else
  SUDO="sudo"; DC_FILES=""; YEDEK_KOK="$HOME/yephiel-yedek"
fi
SRC="${1:?Yedek klasörünü yaz: bash scripts/geri-yukle.sh ~/yephiel-yedek/TARIH}"
[ -f "$SRC/db.sql.gz" ] && [ -f "$SRC/data.tgz" ] || { echo "HATA: $SRC içinde db.sql.gz ve data.tgz yok"; exit 1; }
set -a; . ./.env.generated; set +a
echo ">> Uygulama durduruluyor"
$SUDO docker compose $DC_FILES stop api bot
echo ">> Veritabanı geri yükleniyor"
gunzip -c "$SRC/db.sql.gz" | $SUDO docker compose $DC_FILES exec -T db psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null
echo ">> Dosyalar geri yükleniyor"
$SUDO docker compose $DC_FILES run --rm --no-deps -T --entrypoint sh api -c "rm -rf /srv/data/* && tar xzf - -C /srv" \
  < "$SRC/data.tgz"
$SUDO docker compose $DC_FILES up -d
echo "Tamam. Telegram'da /ozet ile kontrol et. Alan adı değiştiyse /baglan ile hesapları yeniden bağla."
