# Yephiel'i Mac mini'ye kurma

Yephiel burada Docker ve n8n olmadan, doğrudan Mac'te çalışır. Fotoğraf, yüz eğitimi, ses, video ve metin
modelleri de bu Mac'te çalışır; Kaggle ve Hugging Face GPU kotası gerekmez. Bütün programlar ücretsizdir.

> Bu kurulum gerçek bir Mac mini'de henüz denenmedi. İlk kurulumda aşağıdaki "İlk gün" sırasını izle.

## Kurulumdan önce (telefondan yapılabilir)

1. **Hareketli video modeli:** <https://huggingface.co/dgrauet/ltx-2.5-mlx-q8> sayfasında Yephiel için kullanılan
   Hugging Face hesabıyla koşulları kabul et. Kabul edilmezse sistem yine çalışır ama sahneler hareketsiz kalır.
2. **Tailscale:** Yönetim panelinde Funnel iznini aç. Instagram, görselleri bu adresten indirir.
3. Anahtarları el altında tut: Telegram bot anahtarı, Telegram sohbet numaran, Hugging Face anahtarı ("read").
   Anahtarları sohbete yazma; kurulum sorduğunda yalnızca Mac'e girilir.

4. **Eğitim seti:** `yephiel-egitim-seti.zip` dosyasını Mac'te İndirilenler klasörüne indir, zip olarak bırak (Safari
   kendisi açarsa Safari > Ayarlar > Genel'de "güvenli dosyaları aç" seçeneğini kapat). Görseller herkese açık olan
   depoya konmaz; kurulum onları `~/YephielData/private/yephiel/references` klasörüne yerleştirir.

## Kurulum

Mac'te Terminal'i aç, sırayla çalıştır:

```bash
git clone https://github.com/esaricam101-ctrl/yephiel.git ~/Yephiel
cd ~/Yephiel
bash scripts/mac-mini-kur.sh
```

- Mac parolanı ve anahtarları sorar. Yazdığın anahtar ekranda görünmez.
- Modeller yaklaşık 150 GB yer tutar; ilk indirme internet hızına göre saatler sürebilir. Yarıda kalırsa aynı
  komutu yeniden çalıştır, kaldığı yerden sürer.
- Bittiğinde panel adresini yazar.
- Son iş: Sistem Ayarları > Kullanıcılar ve Gruplar > **Otomatik giriş**'i aç. Böylece elektrik kesilip gelince
  Yephiel kendi açılır. (FileVault açıksa otomatik giriş kapalı kalır; o durumda kesintiden sonra Mac'e bir kez
  giriş yapman gerekir.)

Güncelleme: `cd ~/Yephiel && git pull && bash scripts/mac-mini-kur.sh`

## Ne nerede durur

| Yer | İçerik |
|---|---|
| `~/Yephiel` | Kod ve `.env` (anahtarlar, yalnızca bu Mac'te) |
| `~/YephielData` | Veritabanı, görseller, videolar, eğitilmiş model, ses, indirilen modeller, günlükler |
| `~/YephielYedek` | Her pazar 22:30'da alınan son 3 yedek |

Yedekler aynı diskte durur; diskin bozulmasına karşı korumaz. Yephiel'e ayrılmış bir harici disk takarsan `.env`
dosyasına `YEDEK_DIR=/Volumes/DİSK_ADI/YephielYedek` satırını ekle. Betikler hiçbir diski biçimlendirmez.

**Geri yükleme:** servisleri durdur (`launchctl bootout gui/$UID/com.yephiel.api`, sonra `...bot`), yedekteki
`yephiel.db` dosyasını `~/YephielData/` içine kopyala (oradaki `yephiel.db-wal` ve `yephiel.db-shm` dosyalarını
sil), `media.tar` ve `private.tar` dosyalarını `tar -xf media.tar -C ~/YephielData` ile aç, kurulum komutunu yeniden
çalıştır.

## İlk gün: neyi ölçeceğiz

Aşağıdakiler bu Mac'te ilk kez denenecek. Sırayla yap, her adımın sonucuna bak:

1. `/yuz` → "GPU: Bu Mac · hazır" yazmalı.
2. `/lora egit` → set hazırsa aday toplamak gerekmez; eğitimin süresi. (Mac'te 36 saat sınırı var; Kaggle'da 12.)
3. `/ses aday` → sekiz ses. Türkçesi doğal olanı seç.
4. `/video Karaköy'de sabah` → bitmiş video. Bakılacaklar: ilk ve son sahnede **dudaklar Türkçe sözlerle uyumlu
   mu**, yüz video boyunca aynı mı, sesler anlaşılır mı.

Dudak eşlemesi kötü çıkarsa `.env` dosyasına `VIDEO_TALK_SCENES=0` yaz ve kurulum komutunu yeniden çalıştır;
Yephiel konuşmadan, dış ses olarak anlatır.

## Nasıl çalışır (teknik)

- `GPU_BACKEND=local` işleri `api/app/visual/local.py` üzerinden `mac/runner.py`'ye verir. Görev ve sonuç biçimi
  Kaggle ile aynıdır; `GPU_BACKEND=kaggle` yazılırsa eski yola döner.
- Modeller ayrı Python ortamlarında sırayla çalışır, aynı anda tek GPU işi olur. GPU işi başlarken metin modeli
  (~37 GB) bellekten çıkarılır; iş sürerken metin için varsa Gemini/Groq kullanılır.
- Servisler: `com.yephiel.api`, `com.yephiel.bot`, `com.yephiel.yedek` (launchd). Günlükler `~/YephielData/logs`,
  GPU işinin günlüğü `~/YephielData/gpu/yephiel/runner.log`.

| İş | Model | Lisans |
|---|---|---|
| Fotoğraf ve yüz eğitimi | FLUX.2 Klein 4B (mflux) | Apache 2.0 |
| Ses | VoxCPM2 (mlx-audio) | Apache 2.0 |
| Konuşan ve hareketli sahne | LTX-2.5 (ltx-2-mlx) | LTX lisansı: yıllık geliri 10 milyon doların altındakilere ücretsiz, yapay zekâ olduğu belirtilmeli |
| Altyazı zamanı | Whisper large-v3-turbo | MIT |
| Metin | Qwen4 35B-A3B (Ollama) | Apache 2.0 |
