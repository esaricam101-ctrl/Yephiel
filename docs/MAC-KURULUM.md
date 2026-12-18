# Yephiel'i eski Mac'te kurma (Docker Desktop + harici disk)

Bu rehber MacBook Air 2017 (Intel, macOS 12 Monterey) içindir. Colima bu macOS'ta
qemu'yu saatlerce derler ve diski doldurur; bu yüzden **Docker Desktop** kullanıyoruz.
Ağır her şey (Docker disk imajı, veritabanı, görseller, yedekler) **TOSHIBA** harici diskte durur.

## 0. Harici diskin biçimini kontrol et

Terminal'de:

```bash
diskutil info /Volumes/TOSHIBA | grep -i "File System Personality"
```

- **APFS** ya da **Mac OS Extended (Journaled)**: sorun yok, devam et.
- **ExFAT**: çalışır ama önerilmez (Docker dosyası tam boyutta yer kaplar, kablo çıkarsa bozulabilir).
- **NTFS**: Mac yazamaz, biçimlendirmek şart.

Biçimlendirmek (Disk İzlencesi > TOSHIBA > Sil > APFS) diskteki **her şeyi siler**. Önce içindekileri yedekle.

## 1. Yarım kalan Colima/qemu kurulumunu temizle (yer açar)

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

1. Intel sürümünü indir: <https://desktop.docker.com/mac/main/amd64/191736/Docker.dmg>
2. Docker.dmg'yi aç, balinayı **Applications** klasörüne sürükle.
3. Applications'tan **Docker**'ı aç. Sözleşmeyi kabul et. Giriş yapman gerekmez ("Skip" / "Continue without signing in").
4. Güncelleme önerirse **güncelleme** (yeni sürümler bu Mac'te çalışmaz). Settings > Software updates > "Automatically check for updates" kutusunu kapat.

## 3. Docker'ın diskini TOSHIBA'ya taşı

Docker Desktop > sağ üstte ⚙️ **Settings**:

1. **Resources > Advanced**
   - CPUs: **2**
   - Memory: **4 GB**
   - **Disk image location**: "Browse" > TOSHIBA > yeni klasör **Docker** > seç.
2. **Apply & restart**. Birkaç dakika sürebilir.
3. **General**: "Start Docker Desktop when you sign in to your computer" kutusu işaretli olsun.

## 4. Kodu güncelle ve kurulumu çalıştır

```bash
cd ~/Projects/yephiel
git pull
bash scripts/mac-kur.sh
```

Betik şunları kendisi yapar: Docker Desktop'ı açar, diskin TOSHIBA'da olduğunu kontrol eder
(değilse durur ve ne yapacağını yazar), şifreleri üretir, sistemi başlatır, Tailscale açıksa herkese açık adresi kurar.
Sonunda `>> Panel: ...` satırında panel adresi yazar.

İlk çalıştırma internete göre 15-40 dakika sürebilir. Tekrar çalıştırmak güvenlidir.

## 5. Sonra

- `.env.secrets` içindeki boş anahtarları doldur, sonra `bash scripts/mac-kur.sh` komutunu tekrar çalıştır.
- Mac uyumasın: Sistem Tercihleri > Pil > Güç Adaptörü > "Ekran kapalıyken bilgisayarın otomatik uyumasını engelle".
- TOSHIBA'yı Docker açıkken **çıkarma**. Çıkarman gerekirse önce Docker menüsünden **Quit Docker Desktop**.
- Yedek: `bash scripts/yedekle.sh` komutu yedeği `/Volumes/TOSHIBA/yephiel-yedek/` içine yazar.
