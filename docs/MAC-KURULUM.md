# Yephiel'i eski Mac'te kurma (Docker Desktop + Yephiel flash diski)

Bu rehber MacBook Air 2017 (Intel, macOS 12 Monterey) içindir. Colima bu macOS'ta
qemu'yu saatlerce derler ve diski doldurur; bu yüzden **Docker Desktop** kullanıyoruz.
Docker'ın verisi (veritabanı, görseller, videolar) **sadece Yephiel'e ayrılmış bir flash diskte** durur.
Başka projelerin diski (ör. TOSHIBA) kullanılmaz ve ona dokunulmaz.

## 0. Yephiel için flash diski hazırla

- En az **32 GB**, tercihen **64 GB** ve **USB 3** bir flash disk (ya da harici SSD; daha hızlı ve dayanıklıdır).
- Disk boş olmalı: biçimlendirmek içindekileri **siler**.
- Diski tak > **Disk İzlencesi** > soldan diski seç (en üst satırı) > **Sil**:
  - Ad: **YEPHIEL**
  - Biçim: **APFS**
  - Şema: **GUID Bölüntü Haritası**
- Bu disk Mac'e hep takılı kalmalı. Docker açıkken çıkarma.

Disk takılı değilse betik Docker verisini iç diskte tutar (en az 10 GB boş yer ister).
Diske başka bir ad verdiysen: `YEPHIEL_DISK=/Volumes/ADI bash scripts/mac-kur.sh`

## 1. Yarım kalan Colima/qemu kurulumunu temizle

```bash
brew uninstall --ignore-dependencies qemu colima lima docker docker-compose 2>/dev/null
brew autoremove
brew cleanup -s --prune=all
rm -f ~/.docker/cli-plugins/docker-compose
```

Hata yazarsa önemli değil, devam et.

## 2. Docker Desktop 4.41.2 kur (ücretsiz)

macOS 12'yi destekleyen son sürüm **4.41.2**'dir (4.42 ve sonrası macOS 13.3 ister).
Kişisel kullanım ve küçük işletmeler için ücretsizdir.

1. Docker açıksa üst menüdeki balinadan **Quit Docker Desktop**.
2. Daha yeni bir Docker.app varsa (ör. 4.85) sil: Applications'ta Docker'ı Çöp Sepeti'ne at.
   (Terminal: `rm -rf /Applications/Docker.app`)
3. Intel sürümünü indir: <https://desktop.docker.com/mac/main/amd64/191736/Docker.dmg>
4. Docker.dmg'yi aç, balinayı **Applications** klasörüne sürükle.
5. Docker'ı aç. Sözleşmeyi kabul et. Giriş yapman gerekmez ("Skip" / "Continue without signing in").
6. Güncelleme önerirse **güncelleme**. Settings > Software updates > "Automatically check for updates" kutusunu kapat.

## 3. Docker ayarları

Docker Desktop > sağ üstte ⚙️ **Settings**:

1. **Resources > Advanced**:
   - CPUs **2**, Memory **4 GB**
   - **Disk image location**: Browse > YEPHIEL > yeni klasör **Docker** > seç.
   - Disk sınırı (Virtual disk limit): flash diskin boyutundan ~4 GB az (32 GB disk için 28 GB).
2. **Apply & restart**.
3. **General**: "Start Docker Desktop when you sign in to your computer" işaretli olsun.

## 4. Kodu güncelle ve kurulumu çalıştır

```bash
cd ~/Projects/yephiel
git pull
bash scripts/mac-kur.sh
```

Betik Docker Desktop'ı açar; sürümü, YEPHIEL diskinin APFS olduğunu ve Docker verisinin orada olduğunu kontrol eder
(değilse durur ve ne yapacağını yazar), şifreleri üretir, sistemi başlatır,
Tailscale açıksa herkese açık adresi kurar. Sonunda `>> Panel: ...` satırında panel adresi yazar.
İlk çalıştırma 15-40 dakika sürebilir. Tekrar çalıştırmak güvenlidir.

## 5. Sonra

- `.env.secrets` içindeki boş anahtarları (ör. `TELEGRAM_BOT_TOKEN`) doldur, sonra `bash scripts/mac-kur.sh` komutunu tekrar çalıştır.
- Mac uyumasın: Sistem Tercihleri > Pil > Güç Adaptörü > "Ekran kapalıyken bilgisayarın otomatik uyumasını engelle".
- Yedek: `bash scripts/yedekle.sh`. YEPHIEL takılıysa `/Volumes/YEPHIEL/yephiel-yedek/` içine, değilse `~/yephiel-yedek/` içine yazar.
  Son 4 yedek tutulur. Yedek aynı flash diskte durduğu için ara sıra başka bir yere (ör. Google Drive) de kopyala.
