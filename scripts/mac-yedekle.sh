#!/usr/bin/env bash
# Mac mini yedeği: veritabanı, görseller, videolar, LoRA, ses kimliği ve .env. Her pazar 22:30'da kendiliğinden.
#  Yer: ~/YephielYedek (ya da .env içindeki YEDEK_DIR). Son 3 yedek kalır. Modeller yedeklenmez, yeniden iner.
#  Yedek gizli anahtar içerir; kimseyle paylaşma. Geri yükleme: docs/MAC-MINI.md
set -euo pipefail
cd "$(dirname "$0")/.."
DATA="${YEPHIEL_DATA:-$HOME/YephielData}"
DEST="${YEDEK_DIR:-$HOME/YephielYedek}"
NAME="yephiel-$(date +%Y%m%d-%H%M)"
umask 077
mkdir -p "$DEST"
TMP="$DEST/.$NAME.yarim"
trap 'rm -rf "$TMP"' EXIT
mkdir "$TMP"
sqlite3 "$DATA/yephiel.db" ".backup '$TMP/yephiel.db'"   # servis çalışırken de tutarlı kopya alır
[ -f .env ] && cp .env "$TMP/env"
for d in media private; do
  if [ -d "$DATA/$d" ]; then tar -cf "$TMP/$d.tar" -C "$DATA" "$d"; fi
done
mv "$TMP" "$DEST/$NAME"
# yalnızca bu betiğin adlandırdığı klasörlerden eskileri silinir
find "$DEST" -maxdepth 1 -type d -name 'yephiel-????????-????' | sort -r | tail -n +4 | while IFS= read -r old; do
  rm -rf "$old"
done
echo "Yedek hazır: $DEST/$NAME"
