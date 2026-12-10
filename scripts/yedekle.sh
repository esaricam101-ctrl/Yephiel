#!/usr/bin/env bash
# Tüm sunucunun yedeği (Faz 6): veritabanının tamamı (hesap anahtarları dahil) + tüm görseller/videolar/LoRA.
# Sunucuda çalışır:  bash ~/yephiel/scripts/yedekle.sh
# Çıktı: ~/yephiel-yedek/<tarih>/ içinde db.sql.gz + data.tgz. Bu klasörü bilgisayarına/başka sunucuya kopyala.
# Para gerektirmez. Not: yedek gizli anahtar içerir; kimseyle paylaşma.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env.generated; set +a
OUT="${1:-$HOME/yephiel-yedek/$(date +%Y%m%d-%H%M)}"
mkdir -p "$OUT"
chmod 700 "$OUT"
echo ">> Veritabanı yedekleniyor"
sudo docker compose exec -T db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --clean --if-exists \
  | gzip > "$OUT/db.sql.gz"
echo ">> Dosyalar yedekleniyor (görseller, videolar, LoRA, ses)"
sudo docker compose exec -T api tar czf - -C /srv data > "$OUT/data.tgz"
ls -lh "$OUT"
echo "Tamam: $OUT"
# Eski yedeklerden son 4'ü kalır
ls -1dt "$HOME"/yephiel-yedek/*/ 2>/dev/null | tail -n +5 | xargs -r rm -rf
