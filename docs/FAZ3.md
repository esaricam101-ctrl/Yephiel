# Faz 3: Yephiel'in sesi, 60 saniyelik videoları ve içerik motoru (0 $)

Bu fazla Yephiel konuşur ve her gün kendi videosunu hazırlar. Sen sadece Telegram'dan seçer ve onaylarsın.
**Hiçbir adım para istemez.** Ücretli ses, video veya yapay zekâ servisi kullanılmaz.

## Ücretsiz parçalar

| Ne | Model / araç | Nerede çalışır | Lisans |
|---|---|---|---|
| Yephiel'in sesi | VoxCPM2 (Türkçe dahil 30 dil, ses tasarımı + aynı sesi tekrar üretme) | Kaggle ücretsiz GPU | Apache 2.0 |
| Ses tutarlılığı kontrolü | SpeechBrain ECAPA | Kaggle ücretsiz GPU | Apache 2.0 |
| Sahne görselleri | FLUX.2 Klein 4B + Yephiel LoRA (Faz 2) | Kaggle ücretsiz GPU | Apache 2.0 |
| Hareketli klipler (hızlı yol) | Wan 2.2 14B, Hugging Face'in herkese açık ZeroGPU alanı | Hugging Face, ücretsiz hesap | Apache 2.0 |
| Hareketli klipler (yedek yol) | Wan 2.2 TI2V-5B | Kaggle ücretsiz GPU | Apache 2.0 |
| Montaj, altyazı | FFmpeg | Senin sunucun | LGPL/GPL, ücretsiz |
| Senaryo, açıklama, haftalık plan | Kör testte seçtiğin ücretsiz model (Gemini / Groq / OpenRouter) | Ücretsiz API katmanları | 0 $ |

Neden bunlar: Türkçe konuşabilen ve ticari kullanıma açık lisanslı açık ses modelleri az. XTTS-v2
(ticari kullanıma kapalı), F5-TTS (ağırlıkları ticari kullanıma kapalı) ve Kokoro (Türkçe yok) elendi.
VoxCPM2 hem Türkçe konuşuyor, hem yazılı tariften yeni bir ses tasarlayabiliyor (gerçek bir kişinin sesini
kopyalamaya gerek kalmıyor), hem de seçtiğin sesi her seferinde tekrar üretebiliyor. Yedek olarak Chatterbox
Multilingual (MIT, Türkçe var) da uygun; gerekirse ona geçilir.

## Bir videonun yolculuğu (ortalama 60 sn, dikey)

1. **Senaryo** (anında): Ücretsiz metin modeli 6–8 sahne yazar. Her sahnede Yephiel'in söyleyeceği
   1–2 cümle ve görüntü tarifi var; 3 sahne "hareketli" işaretlenir.
2. **Sahne görselleri + ses** (Kaggle, ~30–60 dk): Her sahne için 2 görsel üretilir, **yüz kapısından**
   geçenin en iyisi seçilir. Cümleler Yephiel'in sesiyle okunur; her cümlenin sesi seçtiğin sesle
   karşılaştırılır, benzemiyorsa 3 kereye kadar yeniden okunur.
3. **Hareketli klipler** (Hugging Face, klip başına 1–3 dk): Hareketli sahnelerin görseli 5 sn'lik videoya
   çevrilir. Klibin karelerinde yüz yeniden kontrol edilir; yüz kayarsa klip atılır, o sahne hafif kayan
   fotoğraf olarak kalır.
4. **Montaj** (sunucu, birkaç dk): Sahneler, ses, büyük altyazı ve köşede "Yapay zekâ ile üretildi"
   etiketi birleşir. 1080×1920, 30 fps.
5. **Onay**: Video Telegram'a gelir: ✅ Onayla / ❌ Reddet / 🔄 Videoyu yeniden yap.

Yüzü tutmayan hiçbir kare videoya girmez. Klip üretilemezse video yine biter (hareketsiz sahnelerle).

## Telefondan adımlar (Telegram)

Önce Faz 2 bitmiş olmalı (Yephiel'in LoRA modeli hazır). Sonra:

| Adım | Komut | Ne olur | Süre |
|---|---|---|---|
| 1 | `/ses aday` | 8 farklı genç kadın sesi aynı Türkçe cümleyi okur, hepsi sana ses dosyası olarak gelir | 20–40 dk |
| 2 | Beğendiğine **✅ Yephiel'in sesi bu** | Bu ses bundan sonra her videoda kullanılır | sen |
| 3 | `/metin test` | Anahtarı olan ücretsiz modeller (en fazla 5) aynı 10 görevi yazar; sen A/B/C… diye kör oylarsın | yazım ~5 dk, oy sen |
| 4 | `/video Karaköy'de sabah kahvesi` | İlk video hazırlanır, gelince izleyip onaylarsın | 1–3 saat |
| 5 | `/hafta` | Önümüzdeki 7 günün planı (her gün 1 video + 1 fotoğraf) | 1 dk |

Beğenmediğin sesler için `/ses aday` komutunu tekrar çalıştır. Kendi tarifini de verebilirsin
(İngilizce daha iyi sonuç verir): `/ses aday soft, warm, slightly husky young female voice`.

Diğerleri:
- `/video 12` → 12 numaralı içerik için video; `/video durum` → videoların hangi aşamada olduğu.
- `/metin` → kör testin durumu veya sonucu.

## Otomatik akışlar (n8n, kurulumda kendiliğinden yüklenir)

- **Her gün 09:00**: planlı fotoğraf (yoksa yeni konu) yazılır, görseli üretilir, onayına gelir.
- **Her gün 10:00**: planlı video (yoksa yeni konu) hazırlanır, öğleden sonra onayına gelir.
- **Her pazar 20:00**: önümüzdeki haftanın planı yazılır.

## Bir kez yapılacaklar (sadece sen yapabilirsin)

1. **Hugging Face anahtarı** (hızlı klipler için): huggingface.co → giriş → Settings → **Access Tokens** →
   **Create new token** → tür **Read** → oluştur. GitHub → depo → Settings → Secrets → Actions →
   `HF_TOKEN` olarak ekle. Ücretsiz; kart istemez. (Zaten eklediysen dokunma.)
2. **İsteğe bağlı, kör test için daha fazla model**: openrouter.ai → giriş → **Keys** → Create Key →
   GitHub secret `OPENROUTER_API_KEY`. Kredi yüklemeye gerek yok, sadece ücretsiz modeller kullanılır.
   Gemini ve Groq anahtarların varsa test onlarla da çalışır.

Kaggle anahtarı (Faz 2) yeterli; ses ve sahne görselleri de aynı ücretsiz GPU'da üretilir.

## Ücretsiz olmanın bedeli (dürüst sınırlar)

- **Hızlı klip kotası:** Ücretsiz Hugging Face hesabına günde ~5 dk GPU veriliyor. Bir klip ~1–1,5 dk
  tutuyor: **günde 2–3 klip**, yani günde 1 video için yeterli. Kota dolarsa sistem 6 saat bekler, o arada
  klipler Kaggle'daki yavaş yola geçer.
- **Yavaş yol gerçekten yavaş:** Kaggle'ın eski T4 kartında 5 sn'lik klip 480p'de tahminen 20–40 dk sürer
  ve ilk denemede bellek sorunu çıkabilir. Olmazsa o sahneler hareketsiz kalır, video yine çıkar.
- **Kaggle kotası (haftada ~30 saat):** Günde 1 video (görseller + ses ~1 saat) + 1 fotoğraf haftada
  ~10–12 saat tutar. Yedek klip yolu sık kullanılırsa kota daralır; bot haber verir.
- **Herkese açık alan:** Hızlı klip alanı Hugging Face'in herkese açık bir demosu. Kapanır veya değişirse
  `HF_VIDEO_SPACE` ile başka bir alan seçilir ya da kendi hesabına kopyalanır (ücretsiz hesap 2 alan
  barındırabilir, hesabın 30 günden eski olmalı).
- **Henüz gerçek GPU'da denenmedi:** Ses (VoxCPM2) ve yedek klip (Wan 5B) kodu Kaggle'da ilk kez
  çalıştığında ayar gerektirebilir. Hata olursa bot mesajı getirir, ben düzeltirim. Montaj, altyazı, yüz
  kontrolü ve sıra mantığı burada testlerle doğrulandı.
- **Konuşan ağız (dudak senkronu) yok:** MVP'de Yephiel videoyu anlatıcı olarak seslendirir; ağız
  hareketi sesle eşleşmez. Ücretsiz ve ticari lisanslı dudak senkronu (ör. LatentSync, Apache 2.0) sonraki
  bir adımda eklenebilir.
- **Müzik:** Varsayılan olarak yok. `character/music/` klasörüne ticari kullanımı serbest müzik konursa
  her videoya kısık sesle eklenir.
