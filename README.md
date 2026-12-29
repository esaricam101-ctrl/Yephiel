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
| Ücretsiz metin yapay zekâsı | Kör testte seçtiğin sıra; yoksa Gemini → Groq → OpenRouter → Ollama, ücretli API yok | `api/app/ai/text.py` |
| Yüz benzerliği kapısı | Her görseli referans yüzlerle karşılaştırır; tutmayanı çöpe atar (OpenCV SFace, ticari lisanslı) | `api/app/ai/face_gate.py` |
| Görsel hattı (Faz 2) | Referans setini büyütme, LoRA eğitimi, LoRA ile üretim; Kaggle'ın ücretsiz GPU'sunda (0 $) | `api/app/visual/`, `kaggle/runner.py` |
| Ses ve video (Faz 3) | Yephiel'in sesi (VoxCPM2), 60 sn dikey video: sahne görselleri, Wan 2.2 klipleri, FFmpeg montaj, altyazı (0 $) | `api/app/video/` |
| Yerel GPU (Mac mini) | Kaggle'daki işlerin aynısını Mac'in kendi GPU'sunda yapar; ilk ve son sahnede dudak eşlemeli konuşma, kelime kelime altyazı | `api/app/visual/local.py`, `mac/` |
| Reklam güvenliği | `/reklam <no> <marka>`: "Reklam · Marka" ibaresi, deneyim iddiası, kanıtsız etki iddiası ve yasaklı ürün denetimi, platformların ücretli ortaklık işareti | `api/app/agents/ads.py` |
| Sponsor ürünü | Markanın gerçek ürün fotoğrafı reklamda değiştirilmeden kullanılır; kanıtlı iddialar listesi: `/sponsor` ([docs/REKLAM.md](docs/REKLAM.md)) | `api/app/sponsor/` |
| İçerik motoru (Faz 3) | Haftalık plan, günlük içerik seçimi, metin modeli kör testi | `api/app/video/content.py` |
| Yayın (Faz 4) | Onayladığın içerik zamanı gelince resmi API'lerle Instagram, Facebook, YouTube Shorts, TikTok'a gider (0 $) | `api/app/publish/` |
| Analitik (Faz 4) | Platform istatistikleri 6 saatte bir çekilir; panelde "Analiz" ekranı; her pazar yorumlu rapor | `api/app/publish/analytics.py` |
| Oto pilot + 5 ajan (Faz 5) | Strateji+Öğrenme, Trend, İçerik, Kalite kontrol, Analitik öğrenme; her gün/her hafta kendiliğinden; bekçi takılan işleri yakalar (0 $) | `api/app/agents/` |
| Ölçekleme (Faz 6) | Çoklu karakter, yedek/taşıma paketi, gelir takibi, tam sunucu yedeği | `api/app/scale/`, `scripts/yedekle.sh` |
| Otomatik HTTPS | Caddy | `caddy/Caddyfile` |
| Test + kurulum | GitHub Actions sadece test eder ve kodu sunucuya kopyalar; sistem sunucuda çalışır | `.github/workflows/` |

## İçerik akışı

`idea` → `scripted` → (`image_queued` | `video_queued`) → `media_ready` → `awaiting_approval` → (`approved` | `rejected`) → `scheduled` → `published`

Hiçbir içerik senin onayın olmadan yayınlanmaz (panel veya Telegram).

## Kurulum

- Mac mini (Apple Silicon, Docker'sız, bütün modeller yerel): [docs/MAC-MINI.md](docs/MAC-MINI.md)
- Bulut sunucu, telefondan adım adım: [docs/KURULUM.md](docs/KURULUM.md)

## Geliştirme

```bash
bash scripts/get_face_models.sh models   # yüz modelleri (bir kez)
cd api && pip install -r requirements-dev.txt && python -m pytest -q
```

## Faz 2: görsel ve yüz tutarlılığı

Nasıl kullanılır, ne kadar tutar: [docs/FAZ2.md](docs/FAZ2.md)

## Faz 3: ses, video, içerik motoru

Nasıl kullanılır, sınırlar: [docs/FAZ3.md](docs/FAZ3.md)

## Faz 4: yayın ve analitik

Hesapları bağlama, ne zaman ne yayınlanır, sınırlar: [docs/FAZ4.md](docs/FAZ4.md)

## Faz 5 ve 6: tam otomasyon, öğrenme, ölçekleme

Oto pilot, ajanlar, yeni karakter, yedek ve gelir: [docs/FAZ5-6.md](docs/FAZ5-6.md)

Faz 0 planındaki 9 adımın hepsi kodlandı. Sıradaki iş gerçek kurulum ve gerçek hesaplarla test.
