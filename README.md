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
| Yüz benzerliği kapısı | Her görseli referans yüzlerle karşılaştırır; tutmayanı çöpe atar (OpenCV SFace, ticari lisanslı) | `api/app/ai/face_gate.py` |
| Görsel hattı (Faz 2) | Referans setini büyütme, LoRA eğitimi, LoRA ile üretim; Kaggle'ın ücretsiz GPU'sunda (0 $) | `api/app/visual/`, `kaggle/runner.py` |
| Otomatik HTTPS | Caddy | `caddy/Caddyfile` |
| Test + kurulum | GitHub Actions sadece test eder ve kodu sunucuya kopyalar; sistem sunucuda çalışır | `.github/workflows/` |

## İçerik akışı

`idea` → `scripted` → `media_ready` → `awaiting_approval` → (`approved` | `rejected`) → `scheduled` → `published`

Hiçbir içerik senin onayın olmadan yayınlanmaz (panel veya Telegram).

## Kurulum

Telefondan adım adım: [docs/KURULUM.md](docs/KURULUM.md)

## Geliştirme

```bash
bash scripts/get_face_models.sh models   # yüz modelleri (bir kez)
cd api && pip install -r requirements-dev.txt && python -m pytest -q
```

## Faz 2: görsel ve yüz tutarlılığı

Nasıl kullanılır, ne kadar tutar: [docs/FAZ2.md](docs/FAZ2.md)

## Sonraki fazlar

- Faz 3: ses + 60 sn Shorts montajı (FFmpeg + Wan 2.2), metin sağlayıcı kör testi
- Faz 4: resmi API'lerle yayın (önce Instagram + Facebook), analitik
