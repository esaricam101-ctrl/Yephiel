#!/usr/bin/env bash
# Yephiel'i bu Mac'te kurar/günceller. Tekrar çalıştırmak güvenlidir.
#  Gerekenler: Homebrew, Colima + docker CLI (yoksa kurulur), Tailscale (herkese açık adres için).
#  Gizli anahtarlar: .env.secrets (ADMIN_TOKEN yoksa üretilir). Bu dosya git'e girmez.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

command -v brew >/dev/null || { echo "HATA: Homebrew yok (https://brew.sh)"; exit 1; }
for p in colima docker docker-compose; do command -v "$p" >/dev/null || brew install "$p"; done
mkdir -p ~/.docker/cli-plugins
[ -e ~/.docker/cli-plugins/docker-compose ] || ln -sf "$(brew --prefix)/opt/docker-compose/bin/docker-compose" ~/.docker/cli-plugins/docker-compose

# Colima: ayrı bir profil (yephiel), BNOS veya diğer işlerden bağımsız.
MEM="${YEPHIEL_MEM_GB:-4}"; CPU="${YEPHIEL_CPU:-2}"
if ! colima status -p yephiel >/dev/null 2>&1; then
  colima start -p yephiel --cpu "$CPU" --memory "$MEM" --disk 40
fi
export DOCKER_CONTEXT=colima-yephiel

if [ ! -f .env.generated ]; then
  {
    echo "POSTGRES_USER=yephiel"
    echo "POSTGRES_DB=yephiel"
    echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"
    echo "N8N_ENCRYPTION_KEY=$(openssl rand -hex 24)"
  } > .env.generated
  chmod 600 .env.generated
fi
touch .env.secrets
grep -q '^ADMIN_TOKEN=.\+' .env.secrets || echo "ADMIN_TOKEN=$(openssl rand -hex 16)" >> .env.secrets

# Herkese açık adres: Tailscale Funnel (https://<mac>.<tailnet>.ts.net)
PUBLIC=""
if command -v tailscale >/dev/null && tailscale status >/dev/null 2>&1; then
  PUBLIC="https://$(tailscale status --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
fi
grep -v '^PUBLIC_URL=\|^DOMAIN=' .env.secrets > .env.secrets.tmp || true
mv .env.secrets.tmp .env.secrets
if [ -n "$PUBLIC" ]; then
  echo "PUBLIC_URL=$PUBLIC" >> .env.secrets
  echo "DOMAIN=${PUBLIC#https://}" >> .env.secrets
else
  echo "DOMAIN=localhost" >> .env.secrets
fi
chmod 600 .env.secrets
cat .env.generated .env.secrets > .env && chmod 600 .env

DC="docker compose -f docker-compose.yml -f docker-compose.mac.yml"
$DC up -d --build --remove-orphans
docker image prune -f >/dev/null

echo ">> n8n iş akışları"
for i in 1 2 3 4 5 6; do $DC exec -T n8n n8n --version >/dev/null 2>&1 && break; sleep 10; done
$DC exec -T n8n n8n import:workflow --separate --input=/workflows || echo "UYARI: n8n içe aktarma olmadı"
for id in yephielGunluk001 yephielVideo0002 yephielHafta0003; do
  $DC exec -T n8n n8n publish:workflow --id="$id" >/dev/null 2>&1 \
    || $DC exec -T n8n n8n update:workflow --id="$id" --active=true >/dev/null 2>&1 || true
done
$DC exec -T n8n n8n unpublish:workflow --id=yephielAnaliz004 >/dev/null 2>&1 || true
$DC restart n8n >/dev/null

if [ -n "$PUBLIC" ]; then
  tailscale funnel --bg 8000 >/dev/null 2>&1 || echo "UYARI: Funnel açılamadı (Tailscale yönetim panelinde Funnel'ı etkinleştir)"
fi
$DC ps
echo ">> Panel: ${PUBLIC:-http://localhost:8000}"
