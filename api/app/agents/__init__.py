"""Faz 5: tam otomasyon ve öğrenme. Faz 0 planındaki 5 yapay zekâ ajanı:

  strategy  : Strateji + Öğrenme — haftalık hedef, içerik karışımı, denemeler (strateji notu)
  trend     : Trend — elle girilen + resmi/herkese açık kaynaklardan gündem, karaktere uygun olanlar
  content   : İçerik — haftalık plan, senaryo, açıklama (video/content.py, strateji notunu kullanır)
  quality   : Kalite kontrol — metni kurallara ve DNA'ya göre denetler; kötü taslak yeniden yazılır
  learning  : Analitik öğrenme — hangi format/saat/konu iyi gidiyor; takvim saatleri buna göre kayar
  autopilot : bunları her gün/her hafta sırayla çalıştırır, takılan işleri yakalar (bekçi)

Hepsi ücretsiz metin modelleriyle (Gemini/Groq/OpenRouter ücretsiz katmanı) çalışır; model yoksa kurallarla
devam eder. Para harcanmaz.
"""
