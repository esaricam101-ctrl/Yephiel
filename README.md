# YEPHIEL

Bağımsız yapay zekâ influencer otomasyon sistemi. BNOS'tan tamamen ayrıdır; her kayıt `character_id` taşır.

## Faz 1'de neler var

| Parça | Ne yapar | Nerede |
|---|---|---|
| Çekirdek servis (FastAPI) | İçerik işleri, onay, maliyet takibi, geçmiş | `api/` |
| Veritabanı (PostgreSQL) | Tüm kayıtlar | `docker-compose.yml` |
| Telefon paneli (PWA) | Özet, onay/ret, yeni içerik, geçmiş. Ana ekrana eklenir | `api/app/panel/` |
| Telegram botu | `/ozet`, `/onay`, `/yeni`; onay bekleyen içeriği kendisi haber verir | `bot/` |
| n8n | Zamanlanmış iş akışları (ilki: her gün 09:00 taslak yaz, onaya gönder) | `n8n/workflows/` |
| Karakter DNA'sı | Görünüş, kişilik, kurallar, yüz benzerliği eşiği | `character/yephiel.yaml` |
| Ücretsiz metin yapay zekâsı | Gemini → Groq (Qwen) → Ollama sırasıyla, ücretli API yok | `api/app/ai/text.py` |
| Yüz benzerliği kapısı | Faz 2'de gerçek modelle dolacak; şimdilik "manuel kontrol" | `api/app/ai/face_gate.py` |
| Otomatik HTTPS | Caddy | `caddy/Caddyfile` |
| Test + kurulum | GitHub Actions sadece test eder ve kodu sunucuya kopyalar; sistem sunucuda çalışır | `.github/workflows/` |

## İçerik akışı

`idea` → `scripted` → `media_ready` → `awaiting_approval` → (`approved` | `rejected`) → `scheduled` → `published`

Hiçbir içerik senin onayın olmadan yayınlanmaz (panel veya Telegram).

## Kurulum

Telefondan adım adım: [docs/KURULUM.md](docs/KURULUM.md)

## Geliştirme

```bash
cd api && pip install -r requirements-dev.txt && python -m pytest -q
```

## Sonraki fazlar

- Faz 2: referans setini 25–30 görsele çıkarma, LoRA eğitimi, yüz benzerliği kapısı, görsel üretimi
- Faz 3: ses + 60 sn Shorts montajı (FFmpeg + Wan 2.2), metin sağlayıcı kör testi
- Faz 4: resmi API'lerle yayın (önce Instagram + Facebook), analitik
