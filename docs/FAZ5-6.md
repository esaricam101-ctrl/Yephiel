# Faz 5 ve Faz 6: tam otomasyon, öğrenme ve ölçekleme (0 $)

Faz 0 planındaki son iki adım: **8. Tam otomasyon** ve **9. Ölçeklendirme**. Hiçbir adım para
istemez; metin işleri ücretsiz modellerle (Gemini/Groq/OpenRouter ücretsiz katmanı) yapılır, model
yoksa sistem basit kurallarla devam eder. Yayından önce **senin onayın** her zaman şarttır.

## Faz 5: sistem kendi kendine çalışır ve öğrenir

### Beş ajan

| Ajan | Ne yapar | Ne zaman |
|---|---|---|
| **Strateji + Öğrenme** | Haftanın hedefi, odak/kaçınılacak konular, 1-2 deneme ve içerik karışımı (kaç video, kaç fotoğraf) | Her pazar |
| **Trend** | Gündemi toplar, karaktere uymayanları (siyaset, felaket, dedikodu...) eler, uygun olanlara Yephiel'e yakışan bir açı yazar | Her pazar + `/trend yenile` |
| **İçerik** | Haftalık plan, günlük senaryo ve açıklama (stratejiyi, trendleri ve öğrenilen saatleri kullanır) | Her gün / pazar |
| **Kalite kontrol** | Metni GPU'ya ve sana gitmeden önce denetler; kötüyse sorunları söyleyip yeniden yazdırır (en fazla 2 kez) | Her içerikte |
| **Analitik öğrenme** | Hangi format, saat, gün ve konu iyi gidiyor; yayın saatlerini en iyi saate kaydırır | Her pazar + `/ogren` |

**Kalite kontrol** iki katmanlıdır: kurallar (boş/uzun açıklama, hashtag sayısı, karakterin "asla"
listesine giren kelimeler, "ben gerçek insanım" gibi yapay zekâ olduğunu inkâr eden ifadeler) ve
ücretsiz bir "editör" modelinin 0-10 puanı (6 altı = yeniden yaz). Üç denemede de geçemeyen içerik
yine sana gelir ama üstünde **⚠️ Kalite: ...** notu olur; son karar senin.

**Öğrenme nasıl çalışır:** Her içeriğe, o platformdaki ortalama gönderiye göre bir puan verilir
(1,0 = ortalama, 2,0 = iki kat). En az 8 puanlı içerik ve bir saatte en az 3 içerik birikince o
formatın yayın saati en iyi saate kayar. Öğrenme durmasın diye içeriklerin ~%20'si farklı bir saatte
denenir (plan notunda "Keşif" yazar). İlk haftalarda veri az olduğu için saatler varsayılanda kalır
(fotoğraf 09:00, video 18:00); bu normal.

**Trend kaynakları** (hepsi ücretsiz, şifre/kazıma yok):
1. Senin girdiklerin: `/trend ilk kar yağdı` (7 gün geçerli). En güvenilir kaynak.
2. Google Trends'in herkese açık "Şu anda trend olanlar" akışı (Türkiye).
3. YouTube'un resmi "Türkiye'de popüler" listesi: YouTube hesabı bağlıysa kendiliğinden, değilse
   isteğe bağlı ücretsiz `YOUTUBE_API_KEY` ile.
Metin modeli yoksa sadece senin girdiklerin kullanılır (otomatik kaynaklar denetimsiz plana girmez).

### Oto pilot takvimi

| Ne | Ne zaman | n8n çalışmazsa |
|---|---|---|
| Günlük fotoğraf: plan/yeni içerik → yaz → kalite → görsel sırası → onayına | Her gün 09:00 | Sunucu 11:00'de kendisi yapar |
| Günlük video: plan/trendden konu → senaryo → kalite → video sırası → onayına | Her gün 10:00 | Sunucu 12:00'de kendisi yapar |
| Haftalık döngü: istatistik → rapor → öğrenme → trend → strateji → yeni hafta planı | Pazar 19:30 | Sunucu 21:00'de kendisi yapar |

Bir adım düşerse diğerleri devam eder; sonuç Telegram'a "🔁 Haftalık döngü bitti" olarak gelir.

**Bekçi** (sunucunun içinde, 10 dakikada bir):
- 1 günden uzun onay bekleyen içerik varsa günde bir kez hatırlatır.
- 36 saattir görseli üretilemeyen içeriği kapatır ve haber verir; uzun süren videoyu bildirir.
- Yazılmış ama görsel adımına geçmemiş içeriği ileri iter.
- Onaylanmış ama yayın planına girememiş içeriği tekrar dener.
- Kaçan günlük/haftalık adımları telafi eder (yukarıdaki tablo).

### Telefondan komutlar (Faz 5)

| Komut | Ne yapar |
|---|---|
| `/otopilot` | Durum; `/otopilot kapat` tatile çıkarken her şeyi durdurur, `/otopilot ac` açar |
| `/strateji` | Bu haftanın strateji notu; `/strateji yenile` şimdi yeniden yazar |
| `/trend konu` | Gündem konusu ekler; `/trend` seçilmişleri gösterir; `/trend yenile`, `/trend temizle` |
| `/ogren` | Sistemin öğrendikleri: iyi format, saat, gün, güçlü/zayıf konular |
| `/kalite 12` | 12 numaralı içeriğin metnini kalite kontrolden geçirir |
| `/dongu` | Haftalık döngüyü beklemeden şimdi çalıştırır |

Panelde yeni **Pilot** sekmesi: oto pilot aç/kapat, strateji, öğrenilenler, trendler, gelir,
karakterler, yedek.

## Faz 6: ölçekleme

### Yeni karakter (telefondan)

```
/karakter yeni mira Mira | 24 yaşında, Kadıköy'de yaşayan, müzik ve kahve seven bir kadın; kısa siyah saç
```

Ücretsiz model tariften karakter DNA'sını doldurur (kişilik, görünüş, mekânlar, ses tarifi). Sabit
kurallar her karakterde aynıdır ve silinemez: yapay zekâ etiketi, "asla" listesi (siyaset, sağlık
tavsiyesi, sahte ürün iddiası, başka bir kişiyi taklit). Sonra Yephiel'deki yolun aynısı:

1. **Yüz referansları:** fotoğrafı Telegram'a **ref** açıklamasıyla gönder (en az 5, ideali 15-25).
   Tek kişilik, yüzü net olsun. **Gerçek bir kişinin fotoğrafı kullanılmaz.** Diğerlerine
   benzemeyen bir yüz gelirse sistem uyarır.
2. `/aday` → aday görseller, `/lora egit` → karakterin kendi LoRA'sı.
3. `/ses aday` → kendi sesi.
4. `/baglan` → **kendi** hesapları (her karakterin Instagram/TikTok/YouTube'u ayrıdır).

`/karakter` listeyi gösterir; `/karakter mira` ile o karakterle çalışırsın (komutlar onun için
geçerli olur); `/karakter durdur mira` otomatik işlerini durdurur. Panelde başlığın yanında karakter
seçici çıkar. Onay bildirimlerinde hangi karaktere ait olduğu yazar.

**Bilmen gereken sınır:** Kaggle'ın ücretsiz GPU'su (haftada ~30 saat) bütün karakterler arasında
ortaktır. Sistem GPU'yu sırayla verir (aynı anda tek karakterin işi çalışır). İki karakterle haftalık
video sayısını 7'den 3-4'e düşürmek gerekebilir; strateji notundaki karışım bunu ayarlar.

### Gelir takibi

```
/gelir 1500 TL sponsor Kahve markası
/gelir 12,5 $ youtube
/gelir
```

Kaynaklar: sponsorluk, ortaklık (affiliate), platform ödemesi, ürün satışı, diğer. Döviz
**çevrilmez** (ücretli kur servisi yok, yanlış kur riski yok); her para birimi ayrı toplanır.
Panelde Pilot > Gelir'den de eklenir. Gider tarafı maliyet defterinden gelir (sistem 0 $ çalıştığı
için çoğunlukla 0).

### Yedek ve taşıma

| Ne | Nasıl | İçinde |
|---|---|---|
| Veri yedeği | Her pazar 22:00 Telegram'a dosya olarak gelir; istediğinde `/yedek` | İçerikler, planlar, istatistikler, öğrenilenler, strateji, gelir, geçmiş |
| Karakter tam paketi | `/yedek tam` (50 MB'a kadar) veya Panel > Pilot > **Tam paketi indir** | Yukarıdakiler + görseller, videolar, LoRA, ses kimliği |
| Tüm sunucu | GitHub > Actions > **Sunucu yedeği** (her pazar 22:30 kendiliğinden) | Veritabanının tamamı (hesap anahtarları dahil) + tüm dosyalar; sunucunun kendi diskinde, son 4 |

**Başka sunucuya taşıma:**
- Karakter paketiyle (kolay): yeni sunucuyu normal kur (KURULUM.md) → Panel > Pilot > **Paketi geri
  yükle**. Paket platform anahtarlarını içermez (güvenlik); yeni sunucuda `/baglan` ile 1 dakikada
  yeniden bağlarsın. Numaralar çakışmasın diye içerikler yeniden numaralanır.
- Tüm sunucuyla: eski sunucuda `bash ~/yephiel/scripts/yedekle.sh`, `~/yephiel-yedek/TARIH`
  klasörünü yeni sunucuya kopyala, orada `bash ~/yephiel/scripts/geri-yukle.sh ~/yephiel-yedek/TARIH`.
  (Bu adım bilgisayardan/terminalden yapılır; ihtiyaç olursa ben yaparım.)

## Senin yapman gerekenler

Faz 5 ve 6 için **yeni bir hesap veya anahtar gerekmez**. Hepsi önceki fazlarda istenenlerle çalışır:

1. Sunucuyu kur (KURULUM.md) ve en az bir ücretsiz metin anahtarı gir (`GEMINI_API_KEY` veya
   `GROQ_API_KEY`). Anahtar yoksa ajanlar sadece kurallarla çalışır, metin yazılamaz.
2. İsteğe bağlı: `YOUTUBE_API_KEY` (Google Cloud'da ücretsiz API anahtarı; YouTube hesabı bağlıysa
   gerekmez).
3. Kurulumdan sonra n8n iş akışları kendiliğinden açılır. Eski "04 - Haftalık analiz" kapatılır
   (artık haftalık döngünün içinde).

## Test edilenler

Otomatik testler (49 test): kalite kontrolün kötü taslağı yeniden yazdırması, öğrenmenin yayın saatini
en iyi saate taşıması ve keşif, trendlerin elenmesi (siyaset dışarıda), strateji karışımının
sınırları, oto pilotun günlük/haftalık adımları ve tekrar çalışmaması, bekçinin hatırlatma/telafi/
kapatma işleri, yeni karakter ve sabit kuralların korunması, yüz referansı yükleme, karakter verilerinin
ayrı kalması, GPU sırasının karakterler arasında dönmesi, gelir yazımı, yedek paketinin anahtarsız
olması ve başka sunucuya taşınması. Gerçek hesaplarla deneme sunucu kurulunca yapılacak.
