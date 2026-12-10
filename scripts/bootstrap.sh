#!/usr/bin/env bash
# Sunucuda çalışır (GitHub Actions "Deploy" iş akışı çağırır). Tekrar tekrar çalıştırmak güvenlidir.
#  1) Docker yoksa kurar  2) 80/443 portlarını açar  3) Gizli anahtarları bir kez üretir
#  4) .env dosyasını hazırlar  5) Sistemi başlatır/günceller
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v docker >/dev/null 2>&1; then
  echo ">> Docker kuruluyor"
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER" || true
fi

# Oracle Ubuntu imajları 80/443'ü iptables ile kapalı getirir.
if command -v iptables >/dev/null 2>&1; then
  for p in 80 443; do
    sudo iptables -C INPUT -p tcp --dport "$p" -j ACCEPT 2>/dev/null || \
      sudo iptables -I INPUT 1 -p tcp --dport "$p" -j ACCEPT
  done
  command -v netfilter-persistent >/dev/null 2>&1 && sudo netfilter-persistent save || true
fi

# Bir kez üretilen, asla değişmeyen anahtarlar (değişirse veritabanı/n8n açılmaz).
if [ ! -f .env.generated ]; then
  echo ">> Gizli anahtarlar üretiliyor"
  {
    echo "POSTGRES_USER=yephiel"
    echo "POSTGRES_DB=yephiel"
    echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"
    echo "N8N_ENCRYPTION_KEY=$(openssl rand -hex 24)"
  } > .env.generated
  chmod 600 .env.generated
fi

# .env.secrets: GitHub Secrets'tan gelir (deploy iş akışı yazar).
touch .env.secrets
cat .env.generated .env.secrets > .env
chmod 600 .env .env.secrets

grep -q '^ADMIN_TOKEN=.\+' .env || { echo "HATA: ADMIN_TOKEN GitHub Secrets'ta yok"; exit 1; }
grep -q '^DOMAIN=.\+' .env || { echo "HATA: DOMAIN GitHub Secrets'ta yok"; exit 1; }

echo ">> Sistem başlatılıyor"
sudo docker compose up -d --build --remove-orphans
sudo docker image prune -f >/dev/null
sleep 5
sudo docker compose ps

# n8n iş akışları (oto pilot: günlük fotoğraf 09:00, günlük video 10:00, haftalık öğrenme döngüsü pazar 19:30).
# n8n çalışmazsa sunucudaki bekçi aynı adımları 11:00/12:00 ve pazar 21:00'de kendisi yapar.
# her kurulumda aynı kimlikle içe aktarılır (kopya oluşmaz) ve açılır.
echo ">> n8n iş akışları yükleniyor"
for i in 1 2 3 4 5 6; do sudo docker compose exec -T n8n n8n --version >/dev/null 2>&1 && break; sleep 10; done
sudo docker compose exec -T n8n n8n import:workflow --separate --input=/workflows || echo "UYARI: n8n içe aktarma olmadı"
for id in yephielGunluk001 yephielVideo0002 yephielHafta0003; do
  sudo docker compose exec -T n8n n8n publish:workflow --id="$id" >/dev/null 2>&1 \
    || sudo docker compose exec -T n8n n8n update:workflow --id="$id" --active=true >/dev/null 2>&1 \
    || echo "UYARI: $id açılamadı (n8n panelinden açılabilir)"
done
# Faz 5: eski "04 - Haftalık analiz" artık haftalık döngünün içinde; varsa kapatılır (iki kez çalışmasın)
sudo docker compose exec -T n8n n8n unpublish:workflow --id=yephielAnaliz004 >/dev/null 2>&1 \
  || sudo docker compose exec -T n8n n8n update:workflow --id=yephielAnaliz004 --active=false >/dev/null 2>&1 || true
sudo docker compose restart n8n >/dev/null
