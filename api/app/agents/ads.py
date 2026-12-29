"""Reklam güvenliği: sponsorlu içerik (ContentJob.sponsor dolu) hem yazılırken hem yayından önce denetlenir.

Kurallar:
- Türkiye'de sponsorlu paylaşım açıkça etiketlenir. "Reklam · Marka" ibaresi açıklamanın en başına ve videonun
  üzerine sistem tarafından yazılır; yazarın unutması mümkün değildir.
- Yephiel bir yapay zekâ karakteridir: ürünü denediğini, kullandığını, tattığını söyleyemez.
- Kanıtsız kozmetik/sağlık etkisi iddiası ve önce/sonra karşılaştırması yayınlanmaz (claims).
- Bahis, tütün, elektronik sigara, alkol, ilaç gibi ürünlerin reklamı yapılmaz.
Bu dosya hukuki danışmanlık değildir; kelime listeleri ilk süzgeçtir, son karar onay ekranında senindir.
"""
from __future__ import annotations

import re

LABEL = "Reklam"
# Kelimenin başından eşleşir, sonuna ek gelebilir. Düzenli ifadedir: (?!...) benzer masum kelimeleri ayırır
# ("bira" / "biraz", "kumar" / "kumaral", "rakı" / "rakım").
EXPERIENCE = ["denedim", "deniyorum", "kullandım", "kullanıyorum", "kullandığım", "tattım", "tadına bayıl",
              "tadına baktım", "cildim", "saçlarım", "favorim", "vazgeçilmezim", "memnun kaldım", "satın aldım",
              "her gün içiyorum", "her gün sürüyorum", "bizzat"]
BANNED = ["bahis", "iddaa", "kumar(?!al)", "casino", "slot oyun", "sigara", "tütün", "nargile", "elektronik sigara",
          "vape", "puro", "alkol", r"bira(?!z|der)", "şarap", "viski", "votka", "rakı(?!m)", "ilaç", "ilac", "reçetesiz",
          "takviye edici", "zayıflama hapı"]

# ---------- kozmetik ve sağlık iddiaları ----------
# Etki iddiası yeterli ve doğrulanabilir kanıt ister. Kanıtını gördüğün ifade sponsor kartındaki "kanıtlı iddialar"
# listesine yazılır; o ifade geçer, gerisi durdurulur.
_TR = (r"(?:kırışı[kğ]|ince çizgi|leke|akne|sivilce|siyah nokta|selülit|sarkma|gözenek|çatla[kğ]|egzama|kepe[kğ]|"
       r"göz alt|saç dökülme|dökülme)\w*")
_EN = (r"(?:wrinkle|fine line|acne|pimple|blemish|dark spot|age spot|dark circle|cellulite|sagging|pore|scar|eczema|"
       r"stretch mark|hair loss|dandruff)s?\b")
_GAP = r"(?:[\s,]+\w+){0,3}?[\s,]+"
CLAIMS = [
    rf"{_TR}{_GAP}(?:gider|azal|yok (?:et|ed)|sil(?:er|en|ip|iyor|in)|önle|düzelt|engelle|geçir|iyileş|sıkılaş|kapat|"
    r"savaş|son\b|elveda|veda|karşıtı|karşı\b|açar|açıcı|kurtul|durdur|küçült|hafiflet|çözüm|birebir|tedavi)",
    rf"(?:daha az|elveda|son){_GAP}?{_TR}", "gençleştir", "yaşlanma karşıtı",
    r"yaşlanmayı (?:\w+ )?(?:durdur|yavaşlat|geciktir)",
    r"\d+ yaş (?:\w+ )?genç", "hücre(?:leri)? yenile", r"kolajen\w* (?:\w+ )?(?:artır|üret|uyar|destek)",
    r"cil(?:t|di)\w* (?:\w+ )?(?:onar|iyileştir|beyazlat|sıkılaştır)",
    r"saç\w* (?:\w+ )?(?:uzatır|çıkar(?:ır|tır))",
    r"(?:klinik|bilimsel|dermatolojik) olarak", r"(?:dermatolog|doktor|uzman)\w* (?:tarafından |onay|tavsiye|öneri)",
    r"(?:etkisi|etkinliği|faydası) (?:\w+ )?kanıtlan", r"tedavi (?:ed|et)", "şifa",
    r"bağışıklı[kğ]\w* (?:\w+ )?(?:güçlen|destek|artır)", "zayıflat", r"yağ\w* yak", r"kilo ver(?:dir|me)",
    rf"(?:remov|eras|reduc|eliminat|smooth|fad|prevent|fight|combat|cur|heal|clear|minimi[sz]|banish|repair|treat|"
    rf"shrink|tighten|diminish)\w*{_GAP}{_EN}",
    rf"(?:get rid of|goodbye to|bye bye|no more|fewer|less|against){_GAP}?{_EN}",
    rf"{_EN}{_GAP}(?:disappear|vanish|fade|gone)", "anti[- ]?(?:ag(?:e?ing|e)|wrinkle|acne|cellulite)", "rejuvenat",
    r"(?:look|looks|looking) (?:\w+ ){0,2}younger", r"(?:boost|stimulat|increas)\w* (?:\w+ )?collagen",
    r"(?:clinically|scientifically|dermatologically|medically) (?:proven|tested|approved|shown)",
    r"(?:dermatologist|doctor)s?[- ](?:recommended|approved|tested)",
    r"(?:regrow|regenerat)\w* (?:\w+ )?(?:hair|skin|cells?)"]
# Önce/sonra karşılaştırması kanıtla da geçmez: yapay zekâ karakterinde "sonra" hiç yaşanmadı.
BEFORE_AFTER = [r"önce(?:si)?\s*(?:ve|&|/|-|–|→|vs\.?)\s*sonra",
                r"before\s*(?:and|&|/|-|–|→|vs\.?|to)\s*after"]


def lower(text: str) -> str:
    return (text or "").replace("I", "ı").replace("İ", "i").lower()


def hits(words: list[str], text: str) -> list[str]:
    # İki küçük harf kuralı da denenir: Türkçe kural İngilizce "WRINKLE" yazısını "wrınkle" yapar.
    versions = (lower(text), (text or "").lower())
    return [m.group(0) for w in words
            if (m := next((x for v in versions if (x := re.search(rf"\b(?:{w})", v))), None))]


def claims(text: str, proven: list[str] | None = None) -> list[str]:
    """Kanıt isteyen iddialar ve önce/sonra karşılaştırmaları. proven: kanıtı görülmüş ifadeler."""
    out = []
    compare = hits(BEFORE_AFTER, text)
    if compare:
        out.append("Önce/sonra karşılaştırması yapılamaz (yapay zekâ karakterinde gerçek sonuç yok): " + compare[0])
    found: list[str] = []
    for low in (lower, lambda t: (t or "").lower()):  # iki küçük harf kuralı (bkz. hits)
        rest = low(text)
        for p in sorted((w for w in proven or [] if w.strip()), key=len, reverse=True):
            for spelling in {lower(p), p.lower()}:  # kartta büyük, metinde küçük yazılmış olabilir (ya da tersi)
                pattern = r"\s+".join(re.escape(w) for w in spelling.split())
                rest = re.sub(rf"(?<!\w){pattern}(?!\w)", " . ", rest)
        found += [h for h in hits(CLAIMS, rest) if h not in found]
    if found:
        out.append("Kanıtsız etki iddiası: " + ", ".join(found[:3]) + " (marka kanıtını gösterdiyse sponsor "
                   "kartındaki kanıtlı iddialara ekle)")
    return out


def label(sponsor: str) -> str:
    return f"{LABEL} · {sponsor}" if sponsor else ""


def issues(sponsor: str, text: str, proven: list[str] | None = None) -> list[str]:
    """Sponsorlu içerikteki sorunlar; sponsor yoksa boş liste."""
    if not sponsor:
        return []
    out = []
    personal = hits(EXPERIENCE, text)
    if personal:
        out.append("Reklamda kişisel deneyim iddiası var (Yephiel ürün deneyemez): " + ", ".join(personal[:3]))
    banned = hits(BANNED, f"{sponsor}\n{text}")
    if banned:
        out.append("Reklamı yapılamayacak ürün: " + ", ".join(banned[:3]))
    return out + claims(text, proven)


def prompt_rules(sponsor: str, proven: list[str] | None = None) -> str:
    """Yazar modele eklenecek kurallar."""
    if not sponsor:
        return ""
    return (f"\n\nBu içerik {sponsor} markasının reklamıdır. Ürünü tanıt ama denediğini, kullandığını, tattığını "
            "veya memnun kaldığını ASLA söyleme; sen bir yapay zekâ karakterisin. Ürünün özelliklerinden, kime "
            "uyabileceğinden söz et; kanıtsız iddia, sağlık vaadi ve abartı kullanma. Kırışıklık, leke, "
            "sivilce, saç dökülmesi gibi sorunları giderdiğini ya da azalttığını, klinik ya da dermatolojik onayı "
            "olduğunu yazma; önce/sonra karşılaştırması yapma. Doku, koku, içerik, kullanım ve stil anlatılabilir. "
            + (f"Yalnızca şu iddialar kanıtlıdır, kelimesi kelimesine kullanılabilir: {'; '.join(proven)}. " if proven else "")
            + "Reklam ibaresini sistem ekliyor, sen yazma.")


def with_label(sponsor: str, caption: str) -> str:
    """Açıklamanın ilk satırı reklam ibaresi olur (katlanan "devamı" bölümünün altında kalmaz)."""
    if not sponsor or caption.startswith(label(sponsor)):
        return caption
    return f"{label(sponsor)}\n\n{caption}".strip()
