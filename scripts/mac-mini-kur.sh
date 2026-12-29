#!/usr/bin/env bash
# Yephiel'i Apple Silicon Mac'e (Mac mini) Docker'sız kurar ya da günceller. Tekrar çalıştırmak güvenlidir:
# hazır olan adımlar atlanır, var olan ayarlar ve veriler korunur.
#
#   bash scripts/mac-mini-kur.sh             her şeyi kurar (modeller ~150 GB; ilk indirme saatler sürebilir)
#   bash scripts/mac-mini-kur.sh --modelsiz  modelleri indirmeden kurar (ilk kullanımda inerler)
#
# Anahtarlar yalnızca bu Mac'teki .env dosyasında durur, hiçbir yere gönderilmez.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="$PWD"
DATA="${YEPHIEL_DATA:-$HOME/YephielData}"
TOOLS="$DATA/tools"
LOGS="$DATA/logs"
AGENTS="$HOME/Library/LaunchAgents"
# Kodun birlikte denetlendiği sürümler; yükseltirken mac/*.py ile birlikte bakılmalı.
MFLUX="mflux==0.25.0"
MLX_AUDIO="mlx-audio[all]==0.6.13"
LTX_COMMIT="09df30a36c42d67145067b93da53b24e5faf270c"
LTX_MODEL="dgrauet/ltx-2.5-mlx-q8"
TEXT_MODEL="qwen4:35b-a3b"
MODELS=1
[ "${1:-}" = "--modelsiz" ] && MODELS=0

step() { printf '\n\033[1m>> %s\033[0m\n' "$*"; }
die() { echo "HATA: $*" >&2; exit 1; }

[ "$(uname -s)" = Darwin ] || die "Bu betik yalnızca macOS içindir"
[ "$(uname -m)" = arm64 ] || die "Apple Silicon (M serisi) Mac gerekli"
FREE_GB=$(df -g "$HOME" | awk 'NR==2 {print $4}')
if [ "$MODELS" = 1 ] && [ ! -d "$DATA/hf" ] && [ "$FREE_GB" -lt 250 ]; then
  die "Boş alan $FREE_GB GB; modeller ve çalışma alanı için en az 250 GB gerekli"
fi

step "Programlar (Homebrew)"
if ! [ -x /opt/homebrew/bin/brew ]; then
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
fi
eval "$(/opt/homebrew/bin/brew shellenv)"
# ffmpeg-full: Homebrew'un sade "ffmpeg" paketinde altyazı yazan libass yok.
for p in uv git ffmpeg-full ollama tailscale; do
  brew list --formula "$p" >/dev/null 2>&1 || brew install "$p"
done
export PATH="/opt/homebrew/opt/ffmpeg-full/bin:$PATH"
FILTERS="$(ffmpeg -hide_banner -filters 2>/dev/null)"
case "$FILTERS" in *" ass "*) ;; *) die "ffmpeg altyazı (ass) desteği olmadan kurulmuş" ;; esac

step "Yephiel"
mkdir -p "$TOOLS" "$LOGS" "$DATA/hf" "$AGENTS"
chmod 700 "$DATA"
[ -x .venv/bin/python ] || uv venv -q --python 3.12 .venv
uv pip install -q --python .venv/bin/python -r api/requirements.txt -r bot/requirements.txt
bash scripts/get_face_models.sh models

step "Eğitim seti"
SET_ZIP="$HOME/Downloads/yephiel-egitim-seti.zip"
REFS="$DATA/private/yephiel/references"
if [ -f "$SET_ZIP" ] && [ ! -d "$REFS" ]; then
  mkdir -p "$DATA/private/yephiel"
  unzip -q "$SET_ZIP" 'references/*' -d "$DATA/private/yephiel"
fi
[ -d "$REFS" ] || echo "UYARI: Eğitim seti yok. yephiel-egitim-seti.zip dosyasını İndirilenler'e koyup yeniden çalıştır."

step "Ayarlar (.env)"
touch .env && chmod 600 .env
get() { sed -n "s/^$1=//p" .env | tail -n 1; }
put() {  # anahtarı değiştirir ya da ekler; değer komut satırına yazılmaz
  { grep -v "^$1=" .env || true; printf '%s=%s\n' "$1" "$2"; } > .env.yeni
  chmod 600 .env.yeni && mv .env.yeni .env
}
if [ -f .env.secrets ] && [ -z "$(get ADMIN_TOKEN)" ]; then  # eski Mac'ten taşınan anahtarlar
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in DOMAIN=*|PUBLIC_URL=*|DATABASE_URL=*|\#*|'') ;; *=?*) put "${line%%=*}" "${line#*=}" ;; esac
  done < .env.secrets
fi
[ -n "$(get ADMIN_TOKEN)" ] || put ADMIN_TOKEN "$(openssl rand -hex 24)"
put DATABASE_URL "sqlite:///$DATA/yephiel.db"
put MEDIA_DIR "$DATA/media"
put YEPHIEL_DATA "$DATA"
put FACE_MODEL_DIR "$REPO/models"
put CHARACTER_DIR "$REPO/character"
put MUSIC_DIR "$REPO/character/music"
put YEPHIEL_API "http://127.0.0.1:8000"
put GPU_BACKEND local
put LOCAL_TOOLS_DIR "$TOOLS"
put LTX_MODEL "$LTX_MODEL"
put HF_HOME "$DATA/hf"
put OLLAMA_URL "http://127.0.0.1:11434"
put OLLAMA_MODEL "$TEXT_MODEL"
[ -n "$(get TEXT_LOCAL_FIRST)" ] || put TEXT_LOCAL_FIRST 1

ask() {  # ask ANAHTAR "açıklama": boşsa sorar, yazılan ekranda görünmez, Enter atlar
  local v
  [ -z "$(get "$1")" ] || return 0
  [ -t 0 ] || return 0
  read -r -s -p "$2 (atlamak için Enter): " v || true
  echo
  [ -z "$v" ] || put "$1" "$v"
}
ask TELEGRAM_BOT_TOKEN "Telegram bot anahtarı"
ask TELEGRAM_OWNER_CHAT_ID "Telegram sohbet numaran"
ask HF_TOKEN "Hugging Face anahtarı (hareketli video modeli için)"
ask GEMINI_API_KEY "Gemini anahtarı (yedek metin modeli)"
ask GROQ_API_KEY "Groq anahtarı (yedek metin modeli)"

step "Görsel, ses ve video modellerinin programları"
[ -x "$TOOLS/image/bin/python" ] || uv venv -q --python 3.12 "$TOOLS/image"
uv pip install -q --python "$TOOLS/image/bin/python" "$MFLUX"
[ -x "$TOOLS/voice/bin/python" ] || uv venv -q --python 3.12 "$TOOLS/voice"
uv pip install -q --python "$TOOLS/voice/bin/python" "$MLX_AUDIO"
[ -d "$TOOLS/ltx/.git" ] || git clone -q https://github.com/dgrauet/ltx-2-mlx.git "$TOOLS/ltx"
if [ "$(git -C "$TOOLS/ltx" rev-parse HEAD)" != "$LTX_COMMIT" ]; then
  git -C "$TOOLS/ltx" fetch -q origin
  git -C "$TOOLS/ltx" checkout -q "$LTX_COMMIT"
fi
(cd "$TOOLS/ltx" && uv sync -q --python 3.12 --all-extras)

step "Yerel metin modeli (Ollama)"
brew services start ollama >/dev/null
if [ "$MODELS" = 1 ]; then
  for _ in $(seq 30); do curl -sf http://127.0.0.1:11434/api/version >/dev/null && break; sleep 1; done
  ollama pull "$TEXT_MODEL"
fi

LTX_OK=1
if [ "$MODELS" = 1 ]; then
  step "Modeller indiriliyor (yarıda kalırsa betiği yeniden çalıştır, kaldığı yerden sürer)"
  HF="$TOOLS/voice/bin/hf"
  export HF_HOME="$DATA/hf"
  TOKEN="$(get HF_TOKEN)"
  [ -z "$TOKEN" ] || export HF_TOKEN="$TOKEN"
  for m in black-forest-labs/FLUX.2-klein-4B black-forest-labs/FLUX.2-klein-base-4B \
           mlx-community/VoxCPM2-bf16 mlx-community/whisper-large-v3-turbo \
           aufklarer/SpeechBrain-ECAPA-VoxCeleb-20M-MLX; do
    caffeinate -i "$HF" download "$m" >/dev/null || die "$m indirilemedi (internet bağlantısına bak)"
  done
  caffeinate -i "$HF" download "$LTX_MODEL" >/dev/null || LTX_OK=0
fi

step "Kendiliğinden başlayan servisler"
agent() {  # agent AD "ek plist satırları"
  local label="com.yephiel.$1" plist="$AGENTS/com.yephiel.$1.plist"
  cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$REPO/scripts/mac-servis.sh</string><string>$1</string></array>
  <key>StandardOutPath</key><string>$LOGS/$1.log</string>
  <key>StandardErrorPath</key><string>$LOGS/$1.log</string>
  <key>AbandonProcessGroup</key><true/>
  $2
</dict></plist>
PLIST
  plutil -lint -s "$plist" || die "$plist bozuk"
  launchctl bootout "gui/$UID/$label" 2>/dev/null || true
  for _ in 1 2 3 4 5; do  # önceki kopyanın kapanması birkaç saniye sürebilir
    launchctl bootstrap "gui/$UID" "$plist" 2>/dev/null && return 0
    sleep 2
  done
  die "$label başlatılamadı"
}
KEEP='<key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>ThrottleInterval</key><integer>15</integer>'

step "Dışarıdan erişim (Tailscale) ve hiç uyumama. Mac parolan sorulabilir."
sudo brew services start tailscale >/dev/null 2>&1 || true
sleep 3
PUBLIC=""
if sudo tailscale up; then
  if sudo tailscale funnel --bg 8000; then
    PUBLIC="https://$(tailscale status --json | .venv/bin/python -c \
      'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
    put PUBLIC_URL "$PUBLIC"
  fi
fi
sudo pmset -a sleep 0 disksleep 0 displaysleep 10 autorestart 1

agent api "$KEEP"
if [ -n "$(get TELEGRAM_BOT_TOKEN)" ]; then agent bot "$KEEP"; fi
agent yedek '<key>StartCalendarInterval</key><dict><key>Weekday</key><integer>0</integer>
  <key>Hour</key><integer>22</integer><key>Minute</key><integer>30</integer></dict>'

step "Kontrol"
OK=0
for _ in $(seq 40); do curl -sf http://127.0.0.1:8000/health && OK=1 && break; sleep 1; done
echo
[ "$OK" = 1 ] || die "Servis açılmadı; günlük: $LOGS/api.log"
echo "Panel: ${PUBLIC:-http://127.0.0.1:8000}"
echo "Panel anahtarını görmek için: grep ADMIN_TOKEN .env"
[ -n "$PUBLIC" ] || echo "UYARI: Dış adres açılamadı. Tailscale'de Funnel iznini verip betiği yeniden çalıştır."
[ -n "$(get TELEGRAM_BOT_TOKEN)" ] || echo "UYARI: Telegram anahtarı girilmedi, bot çalışmıyor."
if [ "$LTX_OK" = 0 ]; then
  echo "UYARI: Hareketli video modeli inmedi. https://huggingface.co/$LTX_MODEL sayfasında koşulları kabul et,"
  echo "       HF_TOKEN girildiğinden emin ol ve betiği yeniden çalıştır. O zamana dek klipler hareketsiz sahne olur."
fi
echo "Son iş: Sistem Ayarları > Kullanıcılar ve Gruplar > Otomatik giriş'i aç (elektrik kesilirse kendi açılsın)."
