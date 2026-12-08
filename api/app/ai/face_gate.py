"""Yüz benzerliği kapısı (Faz 2'de gerçek modelle doldurulacak).

Kural: üretilen her görselin yüzü referans setine yeterince benzemeli
(character.look.face_similarity_min). Benzemeyen görsel otomatik reddedilir,
insan onayına bile gitmez.

Not: InsightFace'in hazır modelleri ticari kullanıma kapalı; ticari lisanslı
bir yüz modeli seçilecek. O zamana kadar skor None döner ve görsel
"manuel kontrol gerekli" olarak işaretlenir.
"""


def face_similarity(image_url: str, character_id: str) -> float | None:
    return None


def passes(score: float | None, minimum: float) -> bool | None:
    if score is None:
        return None  # bilinmiyor: insan kontrol etsin
    return score >= minimum
