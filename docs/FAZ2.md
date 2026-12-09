# Faz 2: Yephiel'in yüzü her görselde aynı

Bu fazın amacı: Yephiel'in yüzü, senin 5 referans görselindeki yüzle her seferinde aynı olsun;
tutmayan hiçbir görsel sana bile gelmesin. Her şey telefondan, Telegram botu ve panelle yönetilir.

## Dört katman

1. **Referans setini büyüt.** 5 görsel model eğitmek için az. Sistem referanslarından farklı açı ve
   ışıkta aday görseller üretir. Yüz kontrolünden geçenler Telegram'a gelir; sen sadece
   "✅ Bu o" dediklerini sete alırsın. Hedef 25–30 görsel (en az 15).
2. **Yephiel'e özel model (LoRA) eğit.** Seçtiğin setle fal.ai'de bir kez eğitilir (~5–20 dk).
3. **Her görsel bu modelle üretilir.**
4. **Otomatik yüz kapısı.** Üretilen her görsel referans yüzlerle sayısal karşılaştırılır.
   Eşiğin altındaysa çöpe atılır ve yeniden üretilir (en fazla 3 deneme). Yine tutmazsa sana haber
   gelir, görsel onaya gitmez. Geçen görsel yine **senin onayına** gelir.

## Yüz kontrol modeli (lisans)

OpenCV'nin ücretsiz modelleri: YuNet (yüz bulma, MIT lisansı) ve SFace (yüz tanıma, Apache 2.0).
İkisi de ticari kullanıma açık. InsightFace'in hazır modelleri ticari kullanıma kapalı olduğu için
kullanılmadı. Sunucuda çalışır, GPU istemez, para harcamaz.

Senin görsellerinle ölçüm (9 Aralık 2026):

| Karşılaştırma | Benzerlik |
|---|---|
| Yephiel referansları kendi aralarında (ref-02…05) | %70–86 |
| ref-01 (selfie) diğerleriyle | ~%49 — yüzü biraz farklı, bu yüzden LoRA eğitimine alınmadı |
| Daha önce yazıyla üretilen "Yephiel benzeri" 2 görsel | %28–40 — doğru şekilde "başkası" dedi |

Başlangıç eşiği **%62**. Sen adaylara "bu o / değil" dedikçe `/esik` komutu eşiği senin gözüne göre
ayarlar (öncelik: yanlış kişiyi asla geçirmemek).

## Telefondan adım adım

Önce: GitHub Secrets'a `FAL_KEY` eklenmiş ve sistem sunucuda kurulmuş olmalı ([KURULUM.md](KURULUM.md)).

| Adım | Telegram | Ne olur | Maliyet (tahmini) |
|---|---|---|---|
| 1 | `/aday 20` | 20 aday üretilir, yüz kontrolünden geçenler sana gelir | ~0,80 $ |
| 2 | Her adaya ✅ / ❌ | ✅ dediklerin eğitim setine girer | 0 |
| 3 | 1–2'yi set 25'e çıkana dek tekrarla, `/yuz` ile sayıya bak | | toplam ~2–3 $ |
| 4 | `/esik` | Yüz eşiği senin seçimlerine göre ayarlanır | 0 |
| 5 | `/lora egit` | Model eğitilir, bitince bot haber verir | ~4,30 $ |
| 6 | `/test` | 20 farklı sahnede görsel üretilir, hepsi onayına gelir | ~0,25–0,75 $ |
| 7 | Test görsellerini onayla / reddet | Yüzü tutarlı bulursan Faz 2 tamam | 0 |

Diğerleri:
- `/gorsel 12` → 12 numaralı içerik için görsel üretir.
- Bota herhangi bir **fotoğraf gönder** → yüz benzerliğini ölçer (ücretsiz).
- Her sabah 09:00 akışı (n8n) artık metinle birlikte görseli de üretip onaya gönderir. LoRA henüz
  yoksa veya bütçe dolduysa metni görselsiz gönderir.

## Maliyet

Kullandıkça öde, fal.ai fiyatları (Aralık 2026):

| Kalem | Fiyat |
|---|---|
| Referans adayı (Nano Banana edit) | ~0,04 $/görsel |
| LoRA eğitimi (FLUX 3 Klein, 1000 adım) | ~4,30 $ tek sefer |
| Görsel üretimi (FLUX 3 Klein + LoRA, 864×1080) | ~0,012 $/görsel; yüz tutmazsa en fazla 3 deneme |

Faz 2'nin toplamı tahminen **8–10 $** (tek sefer). Sonrasında günde 2 görsel ≈ ayda 1–2 $.
Aylık bütçe sınırı (varsayılan 40 $) her ücretli çağrıdan **önce** kontrol edilir; aşılacaksa
çağrı yapılmaz, bot haber verir.

Klein yüzü yeterince tutturamazsa: GitHub → Settings → Variables → `IMAGE_PRESET=flux2dev`
(eğitim ~6,40 $, görsel ~0,021 $) ve `/lora egit` ile yeniden eğit.

## Ses kimliği

Faz 0 planında ses kimliği de Faz 2'deydi. Ses, video ile birlikte kullanıldığı ve ücretsiz/açık
modeller denenmek istendiği için Faz 3'e (ses + 60 sn Shorts) taşındı. DNA dosyasına sesin tarifi
eklendi (`character/yephiel.yaml` → `voice`).
