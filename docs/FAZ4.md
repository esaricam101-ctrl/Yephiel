# Faz 4: yayın ve analitik (0 $)

Bu fazla, Telegram'da **✅ Onayla** dediğin içerik zamanı gelince kendiliğinden yayınlanır ve
istatistikleri panele gelir. **Hiçbir adım para istemez.** Sadece platformların kendi resmi API'leri
kullanılır (şifre paylaşımı, bot hesabı, kazıma yok).

> Faz 0 planındaki sırayla bu, **6. Yayın otomasyonu** ve **7. Analitik** adımlarıdır. Plandaki
> 2–5. adımlar (karakter, içerik motoru, görsel, video ve ses) Faz 2 ve Faz 3'te yapıldı.

## Ne nereye gider

| İçerik | Instagram | Facebook sayfası | YouTube Shorts | TikTok |
|---|---|---|---|---|
| Fotoğraf | ✅ otomatik yayın | ✅ otomatik yayın | – | – |
| 60 sn video | ✅ Reels | ✅ Reels | 🔒 gizli yüklenir* | 📥 uygulamana taslak gelir** |

\* **YouTube:** Google, denetimden (audit) geçmemiş uygulamaların API ile yüklediği videoları zorunlu
olarak "gizli" tutar. Video kanalına yüklenir; YouTube Studio uygulamasında tek dokunuşla
**Herkese açık** yaparsın. Denetim ücretsizdir; sistem birkaç hafta düzgün çalışınca başvururuz.

\** **TikTok:** Denetimsiz uygulamaların doğrudan yayınladığı video sadece "yalnızca ben" görünür. Bu
yüzden video TikTok uygulamana **taslak bildirimi** olarak gelir; bildirime dokunup **Paylaş**'a basarsın
(müzik/efekt de ekleyebilirsin). TikTok denetimi geçince `TIKTOK_MODE=direct` ile tam otomatik olur.

Hesap bağlı değilse: dosya ve açıklama Telegram'a gelir, uygulamadan elle paylaşırsın. Yani
hesapları bağlamadan da sistem çalışır.

Her gönderiye "🤖 Yapay zekâ ile üretildi" notu eklenir; YouTube'da "yapay içerik", TikTok'ta "AIGC"
işareti de açılır (platform kuralları).

## Ne zaman yayınlanır

- Haftalık plandaki içerik planlı saatinde (fotoğraf 09:00, video 18:00). Saat geçtiyse onaylar
  onaylamaz.
- Onaydan sonra bot planı gösterir: **🚀 Hemen yayınla** veya **⏸ Yayını iptal et**.
- Geçici hata olursa 10 ve 20 dk sonra tekrar dener. 3 denemede olmazsa haber verir; `/yayinla 12`
  ile tekrar denersin.
- Test görselleri (`/test`) asla yayınlanmaz.

## Telefondan komutlar

| Komut | Ne yapar |
|---|---|
| `/baglan` | Hesapların durumu + bağlama düğmeleri |
| `/yayin` | Sıradaki ve son yayınlar, linkleriyle |
| `/yayinla 12` | 12 numaralı onaylı içeriği hemen yayınla (hata alanı tekrar dener) |
| `/iptal 12` | Henüz başlamamış yayınları iptal et |
| `/analiz` | Son 30 günün sayıları, takipçi değişimi, en iyi gönderiler |
| `/analiz rapor` | Ücretsiz metin modeli sayıları yorumlar, gelecek hafta için 3 öneri yazar |

Panelde iki yeni sekme var: **Yayın** (hesaplar, sıra, son yayınlar) ve **Analiz** (platform başına
görüntülenme, beğeni, yorum, paylaşım, kaydetme, takipçi; en iyi gönderiler; haftalık yorum).

Otomatik: istatistikler 6 saatte bir çekilir. Her pazar 19:30 haftalık döngü (Faz 5) önce raporu yazar
ve Telegram'a gönderir, sonra öğrenme, trend ve strateji adımlarından geçip yeni haftanın planını yapar
(ayrıntı: docs/FAZ5-6.md).

## Bir kez yapılacaklar (sadece sen yapabilirsin)

Önce sunucu kurulu olmalı (docs/KURULUM.md), çünkü platformlar seni girişten sonra sunucunun adresine
geri gönderir. Aşağıda `ALANADI` yazan yerlere GitHub'daki `DOMAIN` değerini yaz (ör. `152.70.1.2.nip.io`).

Her platformun "uygulama" kaydı ücretsizdir ve kart istemez. Uygulamayı Yephiel'in hesaplarıyla aç
(BNOS'la karışmasın).

### 1. Instagram + Facebook (Meta), ~15 dk

1. Yephiel'in Instagram hesabı: **@yephi_el** (https://www.instagram.com/yephi_el). Bu hesapla giriş yap.
   **Instagram'ı profesyonel hesaba çevir:** Instagram → Profil → ☰ → **Hesap türü ve araçlar** →
   **Profesyonel hesaba geç** → İçerik üreticisi (veya İşletme).
2. **Facebook sayfası aç** (yoksa): Facebook → Menü → **Sayfalar** → **Yeni sayfa oluştur** → ad: Yephiel.
3. **Sayfayı Instagram'a bağla:** Facebook sayfası → Ayarlar → **Bağlı hesaplar** → Instagram → Bağla.
4. **Meta uygulaması aç:** developers.facebook.com → giriş → **Uygulamalarım** → **Uygulama oluştur**.
   Ad: Yephiel. Kullanım durumu sorulursa Instagram içerik yönetimi ve Sayfa yönetimi ile ilgili olanları
   seç (ör. "Instagram'da mesajları ve içeriği yönet", "Sayfadaki her şeyi yönet").
5. **Facebook Girişi** ürününü ekle → Ayarlar → **Geçerli OAuth Yönlendirme URI'leri**:
   `https://ALANADI/oauth/meta/callback` → Kaydet.
6. Uygulama → **Ayarlar → Temel**: Gizlilik politikası URL'si `https://ALANADI/gizlilik`, Veri silme
   URL'si `https://ALANADI/veri-silme`. Kaydet. Buradaki **Uygulama Kimliği** ve **Uygulama Gizli Anahtarı**'nı
   (Göster'e bas) kopyala.
7. GitHub → depo → Settings → Secrets → Actions: `META_APP_ID` ve `META_APP_SECRET`.

Uygulama **Geliştirme modunda** kalabilir: sen uygulamanın yöneticisi olduğun için kendi sayfana ve
Instagram'ına yayın izni Meta incelemesi gerekmeden çalışır.

### 2. YouTube (Google), ~10 dk

1. console.cloud.google.com → Yephiel Google hesabıyla gir → üstten **Yeni proje**: Yephiel.
2. **API'ler ve Hizmetler → Kitaplık** → "YouTube Data API v3" → **Etkinleştir**.
3. **Google Auth Platform** (veya "OAuth izin ekranı") → Başla: uygulama adı Yephiel, destek e-postası
   Yephiel e-postası, kitle **Harici (External)**.
4. **Kitle (Audience)** → **Uygulamayı yayınla (Publish app)** → "Üretimde (In production)" olsun.
   Önemli: "Test" modunda kalırsa Google bağlantıyı 7 günde bir koparır.
5. **İstemciler (Clients) → İstemci oluştur** → tür **Web uygulaması** → Yetkili yönlendirme URI'si:
   `https://ALANADI/oauth/youtube/callback` → Oluştur. **İstemci kimliği** ve **gizli anahtarı** kopyala.
6. GitHub secrets: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`.

Bağlanırken Google "Bu uygulama doğrulanmadı" der: kendi uygulaman olduğu için **Gelişmiş → Yephiel'e
git** de. (Doğrulama 100 kullanıcıya kadar gerekmez.)

### 3. TikTok, ~15 dk (+ TikTok incelemesi)

1. developers.tiktok.com → Yephiel TikTok hesabıyla gir → **Manage apps → Connect an app**.
2. Bilgiler: simge, ad Yephiel, kısa açıklama, Terms of Service URL `https://ALANADI/kosullar`, Privacy
   Policy URL `https://ALANADI/gizlilik`, platform **Web**, site `https://ALANADI`.
3. **Ürün ekle:** **Login Kit** (Redirect URI: `https://ALANADI/oauth/tiktok/callback`) ve
   **Content Posting API** (Direct Post'u açmana gerek yok).
4. İzinler: `user.info.basic`, `user.info.stats`, `video.list`, `video.upload`.
5. **Client key** ve **Client secret**'ı kopyala → GitHub secrets `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`.
6. **İncelemeye gönder (Submit for review).** İnceleme birkaç gün sürebilir. Beklerken **Sandbox** sekmesinde
   Yephiel hesabını "target user" olarak ekleyip sandbox anahtarlarıyla deneyebiliriz. O zamana kadar
   TikTok videoları Telegram'a dosya olarak gelir, elle yüklersin.

### 4. Bağla (telefondan, 1 dk)

GitHub → Actions → **Deploy** → Run workflow (yeni anahtarlar sunucuya gitsin). Sonra Telegram'da
`/baglan` yaz → her platformun düğmesine dokun → platformun kendi sayfasında giriş yap ve izin ver →
"Bağlandı ✅" sayfası açılır. Meta girişinde Yephiel'in **sayfasını ve Instagram'ını seçmeyi** unutma.

Birden çok Facebook sayfan varsa: Yephiel sayfasının numarasını `META_PAGE_ID` secret'ı olarak ekle
(boşsa Instagram'a bağlı ilk sayfa seçilir).

## Faz 4 kapanış kontrolü

Faz 0 planındaki ölçüt: **gerçek hesapta 3 gönderi hatasız yayınlandı** ve **paneldeki sayılar
platform uygulamasındakilerle örtüşüyor**. Hesaplar bağlanınca 3 içeriği onaylarız, `/yayin` ile linklere
bakarız, bir gün sonra `/analiz`'deki sayıları uygulamadakilerle karşılaştırırız.

## Ücretsiz olmanın bedeli (dürüst sınırlar)

- **YouTube gizli, TikTok taslak** başlar (yukarıda). İkisi de denetimle kalkar; denetimler ücretsiz ama
  platformun takdirinde.
- **Kotalar** (bizim günde 1–2 gönderimize fazlasıyla yeter): Instagram 24 saatte 100 gönderi, Facebook
  Reels 24 saatte 30, YouTube günlük yükleme kotası, TikTok dakikada 6 istek ve 24 saatte en fazla 5
  bekleyen taslak.
- **Herkese açık dosya adresi:** Instagram ve Facebook videoyu sunucudan kendisi indirir. Dosya adları
  tahmin edilemez, ama sunucu kapalıysa yayın da bekler (3 kez dener).
- **Henüz gerçek hesapta denenmedi:** Bütün akış burada platformların API'leri taklit edilerek test edildi
  (36 test). Gerçek hesapta ilk yayında ayar gerekebilir; hata olursa bot mesajını getirir, ben düzeltirim.
- **Facebook istatistikleri:** Meta, sayfa istatistiklerinin adlarını sık değiştiriyor. Reels oynatma
  sayısı gelmezse beğeni/yorum/paylaşım yine gelir; gerekirse güncellerim.
- **Instagram hikâyesi ve carousel** bu fazda yok (üretim hattı henüz tek görsel ve video üretiyor).
