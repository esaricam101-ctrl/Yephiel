#!/usr/bin/env bash
# Tüm sunucunun yedeği (Faz 6): veritabanının tamamı (hesap anahtarları dahil) + tüm görseller/videolar/LoRA.
# Sunucuda çalışır:  bash ~/yephiel/scripts/yedekle.sh
# Çıktı: ~/yephiel-yedek/<tarih>/ (Mac: TOSHIBA takılıysa /Volumes/TOSHIBA/yephiel-yedek/<tarih>/) içinde db.sql.gz + data.tgz. Bu klasörü bilgisayarına/başka sunucuya kopyala.
# Para gerektirmez. Not: yedek gizli anahtar içerir; kimseyle paylaşma.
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
set -a; . ./.env.generated; set +a
OUT="${1:-$YEDEK_KOK/$(date +%Y%m%d-%H%M)}"
mkdir -p "$OUT"
chmod 700 "$OUT"
echo ">> Veritabanı yedekleniyor"
$SUDO docker compose $DC_FILES exec -T db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --clean --if-exists \
  | gzip > "$OUT/db.sql.gz"
echo ">> Dosyalar yedekleniyor (görseller, videolar, LoRA, ses)"
$SUDO docker compose $DC_FILES exec -T api tar czf - -C /srv data > "$OUT/data.tgz"
ls -lh "$OUT"
echo "Tamam: $OUT"
# Eski yedeklerden son 4'ü kalır
ls -1dt "$YEDEK_KOK"/*/ 2>/dev/null | tail -n +5 | xargs -r rm -rf
