# Faz 2: Yephiel'in yüzü her görselde aynı (0 $)

Bu fazın amacı: Yephiel'in yüzü, senin 5 referans görselindeki yüzle her seferinde aynı olsun;
tutmayan hiçbir görsel sana bile gelmesin. Her şey telefondan, Telegram botu ve panelle yönetilir.
**Hiçbir adım para istemez.** Kredi kartı gerekmez.

## Ücretsiz parçalar

| Ne | Nerede çalışır | Lisans / ücret |
|---|---|---|
| Görsel modeli: FLUX.2 Klein 4B | Kaggle'ın ücretsiz GPU'su | Apache 2.0, ticari kullanım serbest, 0 $ |
| LoRA eğitimi: ai-toolkit | Kaggle'ın ücretsiz GPU'su | MIT, 0 $ |
| Yüz kontrolü: OpenCV YuNet + SFace | Senin sunucun (GPU istemez) | MIT + Apache 2.0, 0 $ |
| Sıra ve onay | Sunucu + Telegram + panel | 0 $ |

Kaggle, Google'ın veri bilimi sitesi. Telefonla doğrulanmış her ücretsiz hesaba haftada yaklaşık
30 saat GPU (NVIDIA T4, 16 GB) veriyor. Sunucu GPU işini Kaggle'a kendisi gönderir, bitince sonucu
kendisi alır; senin Kaggle'a girmen gerekmez.

## Dört katman

1. **Referans setini büyüt.** 5 görsel model eğitmek için az. Sistem referanslarından farklı açı ve
   ışıkta aday görseller üretir. Yüz kontrolünden geçenler Telegram'a gelir; sen sadece
   "✅ Bu o" dediklerini sete alırsın. Hedef 25–30 görsel (en az 15).
2. **Yephiel'e özel model (LoRA) eğit.** Seçtiğin setle bir kez eğitilir.
3. **Her görsel bu modelle üretilir.** Her içerik için 4 farklı görsel üretilir.
4. **Otomatik yüz kapısı.** 4 görselin her biri referans yüzlerle karşılaştırılır. Eşiği geçenlerin
   en iyisi **senin onayına** gelir. Hiçbiri geçmezse görsel gelmez, bot haber verir.

## Yüz kontrol modeli

InsightFace'in hazır modelleri ticari kullanıma kapalı olduğu için kullanılmadı. Senin
görsellerinle ölçüm (9 Aralık 2026):

| Karşılaştırma | Benzerlik |
|---|---|
| Yephiel referansları kendi aralarında (ref-02…05) | %70–86 |
| ref-01 (selfie) diğerleriyle | ~%49 — yüzü biraz farklı, bu yüzden LoRA eğitimine alınmadı |
| Daha önce yazıyla üretilen "Yephiel benzeri" 2 görsel | %28–40 — doğru şekilde "başkası" dedi |

Başlangıç eşiği **%62**. Sen adaylara "bu o / değil" dedikçe `/esik` komutu eşiği senin gözüne göre
ayarlar (öncelik: yanlış kişiyi asla geçirmemek).

## Bir kez yapılacak: Kaggle hesabı (10 dk, telefondan)

1. https://www.kaggle.com → **Register** (Google hesabınla olur). Ücretsiz.
2. Sağ üst profil → **Settings** → **Phone verification**: telefonunu doğrula (GPU için şart).
3. Aynı sayfada **API** → **Create New Token**. `kaggle.json` adlı küçük bir dosya iner;
   içinde `"username"` ve `"key"` yazar.
4. GitHub → depo → Settings → Secrets → Actions: `KAGGLE_USERNAME` ve `KAGGLE_KEY` olarak ekle.

## Telefondan adım adım (Telegram)

| Adım | Komut | Ne olur | Süre (tahmini) |
|---|---|---|---|
| 1 | `/aday 20` | 20 aday üretilir, yüz kontrolünden geçenler sana gelir | 20–40 dk |
| 2 | Her adaya ✅ / ❌ | ✅ dediklerin eğitim setine girer | sen |
| 3 | 1–2'yi set 25'e çıkana dek tekrarla; `/yuz` ile sayıya bak | | |
| 4 | `/esik` | Yüz eşiği senin seçimlerine göre ayarlanır | anında |
| 5 | `/lora egit` | Model eğitilir, bitince bot haber verir | birkaç saat |
| 6 | `/test` | 20 farklı sahnede görsel üretilir, hepsi onayına gelir | 30–60 dk |
| 7 | Test görsellerini onayla / reddet | Yüzü tutarlı bulursan Faz 2 tamam | sen |

Diğerleri:
- `/gorsel 12` → 12 numaralı içerik için görsel sıraya girer.
- Bota herhangi bir **fotoğraf gönder** → yüz benzerliğini hemen ölçer.
- Her sabah 09:00 akışı (n8n) metni yazar, görseli sıraya koyar; görsel gelince onayına düşer.
  LoRA henüz yoksa metni görselsiz gönderir.

## Ücretsiz olmanın bedeli (dürüst sınırlar)

- **Yavaş:** Her GPU işi Kaggle'da kurulum ve model indirme dahil 15–30 dk sürer. Anında görsel
  yok; görseller sıraya girer, hazır olunca gelir. Günlük paylaşım için sorun değil.
- **Kota:** Haftada ~30 saat GPU. Günde 2 içerik (4'er görsel) haftada yaklaşık 3–4 saat tutar.
  LoRA eğitimi bir kez birkaç saat. Kota dolarsa işler hafta yenilenene kadar bekler, bot haber verir.
- **Aynı anda tek iş:** GPU işleri sırayla çalışır.
- **İlk deneme:** Kaggle'ın T4 kartı eski bir kart. Eğitim ayarları 16 GB'a göre seçildi
  (8 bit sıkıştırma, 512–768 px) ama gerçek GPU'da ilk çalıştırma yapılmadan kesin değil. İlk
  `/lora egit` takılırsa hata mesajını bot getirir, ben ayarları düzeltirim.
- **Kalite:** Klein 4B küçük ve ücretsiz bir model; büyük ücretli modeller kadar detaylı olmayabilir.
  Yüz kapısı sayesinde yanlış yüz yine de sana gelmez.

## Değerlendirilip seçilmeyenler

- **Hugging Face ZeroGPU:** Ücretsiz hesapta günde yalnızca ~5 dk GPU; kendi LoRA'mızı çalıştıran bir
  alan açmak ücretli üyelik istiyor.
- **Google Colab ücretsiz:** Kaggle'a benzer GPU ama sunucudan otomatik çalıştırılamıyor; her seferinde
  elle açman gerekirdi.
- **PuLID / InstantID (eğitimsiz yüz kopyalama):** InsightFace modellerine dayanıyor, ticari kullanıma kapalı.

## Ses kimliği

Faz 0 planında ses kimliği de Faz 2'deydi. Ses, video ile birlikte kullanıldığı için Faz 3'e
(ses + 60 sn Shorts) taşındı. DNA dosyasına sesin tarifi eklendi (`character/yephiel.yaml` → `voice`).
