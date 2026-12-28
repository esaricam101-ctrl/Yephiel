"""Reklam güvenliği: sponsorlu içerik (ContentJob.sponsor dolu) hem yazılırken hem yayından önce denetlenir.

Kurallar:
- Türkiye'de sponsorlu paylaşım açıkça etiketlenir. "Reklam · Marka" ibaresi açıklamanın en başına ve videonun
  üzerine sistem tarafından yazılır; yazarın unutması mümkün değildir.
- Yephiel bir yapay zekâ karakteridir: ürünü denediğini, kullandığını, tattığını söyleyemez.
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


def lower(text: str) -> str:
    return (text or "").replace("I", "ı").replace("İ", "i").lower()


def _hits(words: list[str], text: str) -> list[str]:
    t = lower(text)
    return [m.group(0) for w in words if (m := re.search(rf"\b{w}", t))]


def label(sponsor: str) -> str:
    return f"{LABEL} · {sponsor}" if sponsor else ""


def issues(sponsor: str, text: str) -> list[str]:
    """Sponsorlu içerikteki sorunlar; sponsor yoksa boş liste."""
    if not sponsor:
        return []
    out = []
    claims = _hits(EXPERIENCE, text)
    if claims:
        out.append("Reklamda kişisel deneyim iddiası var (Yephiel ürün deneyemez): " + ", ".join(claims[:3]))
    banned = _hits(BANNED, f"{sponsor}\n{text}")
    if banned:
        out.append("Reklamı yapılamayacak ürün: " + ", ".join(banned[:3]))
    return out


def prompt_rules(sponsor: str) -> str:
    """Yazar modele eklenecek kurallar."""
    if not sponsor:
        return ""
    return (f"\n\nBu içerik {sponsor} markasının reklamıdır. Ürünü tanıt ama denediğini, kullandığını, tattığını "
            "veya memnun kaldığını ASLA söyleme; sen bir yapay zekâ karakterisin. Ürünün özelliklerinden, kime "
            "uyabileceğinden söz et; kanıtsız iddia, sağlık vaadi ve abartı kullanma. Reklam ibaresini sistem "
            "ekliyor, sen yazma.")


def with_label(sponsor: str, caption: str) -> str:
    """Açıklamanın ilk satırı reklam ibaresi olur (katlanan "devamı" bölümünün altında kalmaz)."""
    if not sponsor or caption.startswith(label(sponsor)):
        return caption
    return f"{label(sponsor)}\n\n{caption}".strip()
