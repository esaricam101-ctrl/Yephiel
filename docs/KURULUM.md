# Kurulum (telefondan)

Hepsi telefondan yapılabilir. Bilgisayar gerekmez. Toplam ~45 dakika, bir kez.

Sistem şöyle çalışır: kod GitHub'da durur. Sen GitHub'a anahtarları (şifreleri) girersin,
"Deploy" düğmesine basarsın, GitHub kodu sunucuna kopyalar ve başlatır. Sonra her şeyi
panelden ve Telegram'dan yönetirsin.

## 1. Sunucu (Oracle Cloud, ücretsiz)

1. https://signup.cloud.oracle.com adresinden hesap aç (kart ister ama ücretsiz katmanda para çekmez).
   Bölge olarak **Germany Central (Frankfurt)** seç; sonra değiştirilemez.
2. Menü → Compute → Instances → **Create instance**.
   - Image: **Ubuntu 24.04**
   - Shape: **Ampere (VM.Standard.A1.Flex)**, 2 OCPU, 12 GB bellek ("Always Free" yazmalı)
   - SSH keys: **Generate a key pair for me** → **Save private key** (bu dosyayı sakla, 3. adımda lazım)
   - Create. "Running" olunca **Public IP address**'i not et (ör. 152.70.1.2).
   - "Out of capacity" hatası alırsan birkaç saat sonra tekrar dene; olmazsa yedek plan Hetzner (~6 €/ay), bana söyle.
3. Instance sayfasında Subnet'e tıkla → Security List → **Add Ingress Rules**:
   Source CIDR `0.0.0.0/0`, Destination port `80,443`. Kaydet.

## 2. Telegram botu

1. Telegram'da **@BotFather**'a yaz → `/newbot` → bir ad ve `..._bot` ile biten kullanıcı adı ver.
2. Verdiği **token**'ı not et.
3. Kurulumdan sonra kendi botuna `/start` yaz; sana **sohbet numaranı** söyleyecek (5. adım).

## 3. Ücretsiz yapay zekâ anahtarları

- Gemini: https://aistudio.google.com/apikey → Create API key
- Groq: https://console.groq.com/keys → Create API Key
- Hugging Face: https://huggingface.co/settings/tokens → New token (Read)
- Kaggle (ücretsiz GPU, görsel üretimi — Faz 2): https://www.kaggle.com → ücretsiz hesap aç →
  Settings → **Phone verification** (GPU için şart) → **API** → **Create New Token**. İnen
  `kaggle.json` dosyasının içindeki `username` ve `key` değerlerini aşağıya gir. Kart istemez.

En az birini (Gemini) girmen yeterli; diğerleri yedek.

## 4. GitHub'a anahtarları gir

Depo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**. Her biri ayrı:

| Ad | Değer |
|---|---|
| `SERVER_HOST` | Oracle Public IP (ör. 152.70.1.2) |
| `SERVER_USER` | `ubuntu` |
| `SERVER_SSH_KEY` | 1. adımda indirdiğin private key dosyasının **tüm içeriği** |
| `DOMAIN` | Alan adın yoksa: `IP.nip.io` (ör. `152.70.1.2.nip.io`) |
| `ADMIN_TOKEN` | Panel şifren; uzun, tahmin edilemez bir şey yaz ve sakla |
| `TELEGRAM_BOT_TOKEN` | BotFather token'ı |
| `GEMINI_API_KEY` | Gemini anahtarı |
| `GROQ_API_KEY` | Groq anahtarı (isteğe bağlı) |
| `OPENROUTER_API_KEY` | OpenRouter anahtarı, sadece ücretsiz modeller (isteğe bağlı, Faz 3 kör test) |
| `HF_TOKEN` | Hugging Face "Read" token'ı (Faz 3: videodaki hızlı klipler) |
| `KAGGLE_USERNAME` | Kaggle kullanıcı adın (Faz 2) |
| `KAGGLE_KEY` | Kaggle API anahtarı (Faz 2) |
| `META_APP_ID`, `META_APP_SECRET` | Instagram + Facebook yayını (Faz 4, [docs/FAZ4.md](FAZ4.md)) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | YouTube yayını (Faz 4) |
| `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET` | TikTok (Faz 4) |

Aylık harcama sınırı için aynı sayfada **Variables** sekmesi → `MONTHLY_BUDGET_USD` (varsayılan 40).

## 5. Kur

1. Depo → **Actions** → **Deploy** → **Run workflow**. 5–10 dakika sürer, yeşil tik bekle.
2. Telegram'da botuna `/start` yaz, verdiği numarayı `TELEGRAM_OWNER_CHAT_ID` secret'ı olarak ekle,
   **Deploy**'u bir kez daha çalıştır. Artık bot sadece sana cevap verir.

## 6. Kullan

- Panel: `https://DOMAIN` → `ADMIN_TOKEN` ile giriş → tarayıcı menüsünden **Ana ekrana ekle**.
- n8n: iş akışları (günlük görsel, günlük video, haftalık plan) kurulumda kendiliğinden yüklenir.
  Görmek istersen `https://n8n.DOMAIN` → ilk girişte sahip hesabı oluştur.
- Telegram: `/ozet`, `/onay`, `/yeni Karaköy'de sabah kahvesi`.
- Görsel ve yüz (Faz 2): [FAZ2.md](FAZ2.md) — `/yuz`, `/aday`, `/lora`, `/gorsel`, `/test`, `/esik`.
- Ses, video, plan (Faz 3): [FAZ3.md](FAZ3.md) — `/ses`, `/video`, `/hafta`, `/metin`.

## Güncelleme

Kodda her değişiklik `main`'e girince testler geçerse sistem kendiliğinden güncellenir.
Elle güncellemek için: Actions → Deploy → Run workflow.

## Sorun olursa

Actions sayfasındaki kırmızı çarpıya dokun, ekran görüntüsünü bana at.
