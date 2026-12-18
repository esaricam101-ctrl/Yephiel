#!/usr/bin/env bash
# Yephiel'i bu Mac'te kurar/günceller. Tekrar çalıştırmak güvenlidir.
#  Gerekenler: Docker Desktop (macOS 12 için 4.41.2) ya da macOS 13+ ise Colima; iç diskte en az 10 GB boş yer;
#  Tailscale (herkese açık adres için). Adım adım: docs/MAC-KURULUM.md
#  Gizli anahtarlar: .env.secrets (ADMIN_TOKEN yoksa üretilir). Bu dosya git'e girmez.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

# Docker'ın disk imajı Mac'in iç diskinde durur (Docker Desktop > Settings > Resources > Advanced > disk sınırı ~20 GB).
# Yedekler: harici disk takılı ve yazılabilirse oraya (YEPHIEL_DISK, varsayılan /Volumes/TOSHIBA), değilse ~/yephiel-yedek.
BOS_GB="$(df -g / | awk 'NR==2{print $4}')"
if [ "${BOS_GB:-0}" -lt 10 ]; then
  echo "HATA: Mac'in iç diskinde ${BOS_GB} GB boş yer var; en az 10 GB gerekir. Yer açıp tekrar çalıştır."; exit 1
fi

# Tailscale App Store uygulamasıyla kurulduysa komut satırı aracı uygulamanın içindedir.
if ! command -v tailscale >/dev/null && [ -x /Applications/Tailscale.app/Contents/MacOS/Tailscale ]; then
  tailscale() { /Applications/Tailscale.app/Contents/MacOS/Tailscale "$@"; }
fi

if [ -d /Applications/Docker.app ]; then
  # 1. yol: Docker Desktop (macOS 12'de qemu derlemeye gerek yok). Colima/brew docker kurulmaz.
  export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
  DD_VER="$(defaults read /Applications/Docker.app/Contents/Info.plist CFBundleShortVersionString 2>/dev/null || echo 0)"
  if [ "$(sw_vers -productVersion | cut -d. -f1)" -lt 13 ] && [ "$(echo "$DD_VER" | cut -d. -f2)" -gt 41 ]; then
    echo "HATA: Docker Desktop $DD_VER bu macOS'ta çalışmaz. Docker.app'i silip 4.41.2'yi kur (docs/MAC-KURULUM.md)."; exit 1
  fi
  # Eski Colima kurulumundan kalan kırık kısayol docker compose'u bozmasın.
  L=~/.docker/cli-plugins/docker-compose; [ -L "$L" ] && [ ! -e "$L" ] && rm -f "$L"
  docker context inspect desktop-linux >/dev/null 2>&1 && export DOCKER_CONTEXT=desktop-linux
  if ! docker info >/dev/null 2>&1; then
    echo ">> Docker Desktop açılıyor..."
    open -a Docker
    for _ in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 5; done
    docker info >/dev/null 2>&1 || { echo "HATA: Docker Desktop 5 dakikada açılmadı. Uygulamayı elle açıp tekrar dene."; exit 1; }
  fi
else
  # 2. yol: Colima. macOS 12 ve öncesinde qemu kaynaktan derlenir (saatler sürer, diski doldurur): orada Docker Desktop kullan.
  if [ "$(sw_vers -productVersion | cut -d. -f1)" -lt 13 ]; then
    echo "HATA: Bu macOS sürümünde Colima yerine Docker Desktop 4.41.2 (Intel) kurulmalı. Talimat: docs/MAC-KURULUM.md"
    exit 1
  fi
  command -v brew >/dev/null || { echo "HATA: Homebrew yok (https://brew.sh)"; exit 1; }
  for p in colima docker docker-compose; do command -v "$p" >/dev/null || brew install "$p"; done
  mkdir -p ~/.docker/cli-plugins
  [ -e ~/.docker/cli-plugins/docker-compose ] || ln -sf "$(brew --prefix)/opt/docker-compose/bin/docker-compose" ~/.docker/cli-plugins/docker-compose
  # Ayrı bir profil (yephiel), BNOS veya diğer işlerden bağımsız.
  MEM="${YEPHIEL_MEM_GB:-4}"; CPU="${YEPHIEL_CPU:-2}"
  if ! colima status -p yephiel >/dev/null 2>&1; then
    colima start -p yephiel --cpu "$CPU" --memory "$MEM" --disk 40
  fi
  export DOCKER_CONTEXT=colima-yephiel
fi
docker compose version >/dev/null || { echo "HATA: docker compose bulunamadı"; exit 1; }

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
