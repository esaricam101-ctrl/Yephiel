"""Strateji + Öğrenme ajanı: her hafta "strateji notu" yazar; İçerik ajanı haftalık planı buna göre yapar.

Girdi: öğrenilenler (learning), geçen haftanın analitik raporu, seçilmiş trendler, karakter DNA'sı ve geçen
haftanın notu. Çıktı (character_state "strategy"):
  summary     : sana Telegram'da gelen 2-3 cümlelik özet
  goal        : haftanın tek hedefi
  focus/avoid : büyütülecek ve bırakılacak konu/format
  experiments : bu hafta denenecek 1-2 yenilik (öğrenme sürsün diye)
  mix         : haftalık içerik sayısı {"short": 3-7, "photo": 3-7, "carousel": 0-3}
Kurallar: video sayısı ücretsiz GPU kotasını aşmasın diye en fazla 7; toplam en fazla 14 içerik.
Model yoksa sayılara dayalı basit kurallarla not yazılır.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..visual import service as vs
from . import learning, trend
from .common import ask_json, clamp, free_cost

DEFAULT_MIX = {"short": 7, "photo": 7, "carousel": 0}
LIMITS = {"short": (3, 7), "photo": (3, 7), "carousel": (0, 3)}
MAX_TOTAL = 14


def clean_mix(mix: dict | None) -> dict:
    out = {}
    for f, (lo, hi) in LIMITS.items():
        out[f] = clamp((mix or {}).get(f), lo, hi, DEFAULT_MIX[f])
    for f in ("carousel", "photo"):  # toplam fazlaysa önce carousel, sonra fotoğraf azalır (video öncelikli)
        while sum(out.values()) > MAX_TOTAL and out[f] > LIMITS[f][0]:
            out[f] -= 1
    return out


def rule_based(learned: dict) -> dict:
    """Modelsiz strateji: iyi giden formatı biraz büyüt, iyi konulara odaklan."""
    fm = learned.get("formats") or {}
    mix = dict(DEFAULT_MIX)
    ph, sh = (fm.get("photo") or {}).get("avg"), (fm.get("short") or {}).get("avg")
    if ph and sh and (fm["photo"]["count"] >= 4 and fm["short"]["count"] >= 4):
        if ph < 0.7 * sh:
            mix["photo"] = 5
        elif ph > 1.3 * sh:
            mix["carousel"] = 2
    strong, weak = learned.get("strong_words") or [], learned.get("weak_words") or []
    return {"summary": "Sayılara göre basit plan (metin modeli yok).", "goal": "Düzenli paylaşım ve öğrenme",
            "focus": strong[:3], "avoid": weak[:3],
            "experiments": ["Bir videoda ilk cümleyi soru ile başlat"], "mix": clean_mix(mix)}


def weekly(db: Session, cid: str, actor: str = "system") -> dict:
    d = vs.dna(db, cid)
    learned = vs.get_state(db, cid, "learned") or learning.learn(db, cid, actor)
    report = (vs.get_state(db, cid, "analytics_report") or {}).get("text", "")
    trends = trend.current(db, cid)
    prev = vs.get_state(db, cid, "strategy") or {}
    p = d.get("personality") or {}
    prompt = (
        f"Karakter: {d.get('name')} ({d.get('location', 'İstanbul')}), ton {p.get('tone')}, değerler "
        f"{', '.join(p.get('values', []))}; asla: {', '.join(p.get('never', []))}.\n\n"
        f"Öğrenilenler:\n{learning.summary_text(learned)}\n\n"
        f"Geçen haftanın analist yorumu:\n{report[:900] or '(yok)'}\n\n"
        "Gündemden karaktere uygun konular:\n"
        + ("\n".join(f"- {t['topic']}: {t['angle']}" for t in trends) or "(yok)") + "\n\n"
        f"Geçen haftanın stratejisi: {prev.get('goal', '(yok)')}; denemeler: {prev.get('experiments', [])}\n\n"
        "Bir sosyal medya stratejisti olarak önümüzdeki hafta için strateji notu yaz. Sayı uydurma. Veri azsa "
        "bunu söyle ve keşfe ağırlık ver. Sadece JSON döndür: "
        '{"summary": "2-3 cümle Türkçe özet", "goal": "tek hedef", "focus": ["en fazla 3 madde"], '
        '"avoid": ["en fazla 3 madde"], "experiments": ["1-2 somut deneme"], '
        '"mix": {"short": 3-7, "photo": 3-7, "carousel": 0-3}}')
    data, provider = ask_json(prompt, "Kısa, somut ve dürüst yaz. Türkçe.")
    if isinstance(data, dict) and data.get("summary"):
        def lst(k):
            return [" ".join(str(x).split())[:160] for x in (data.get(k) or []) if str(x).strip()][:3]
        note = {"summary": " ".join(str(data["summary"]).split())[:600],
                "goal": " ".join(str(data.get("goal") or "").split())[:200],
                "focus": lst("focus"), "avoid": lst("avoid"), "experiments": lst("experiments")[:2],
                "mix": clean_mix(data.get("mix"))}
    else:
        note, provider = rule_based(learned), ""
    note.update({"at": vs.now_iso(), "provider": provider or "kurallar", "samples": learned.get("samples", 0),
                 "trends": [t["topic"] for t in trends]})
    vs.set_state(db, cid, "strategy", note)
    free_cost(db, cid, provider, "weekly strategy")
    mix = note["mix"]
    vs.event(db, cid, "strategy_ready",
             f"{note['summary']}\nHedef: {note['goal']}\nKarışım: {mix['short']} video, {mix['photo']} fotoğraf"
             + (f", {mix['carousel']} carousel" if mix["carousel"] else "")
             + (f"\nDenemeler: {'; '.join(note['experiments'])}" if note["experiments"] else ""), actor=actor)
    db.commit()
    return note


def plan_hint(db: Session, cid: str) -> tuple[str, dict]:
    """İçerik ajanına (haftalık plan) giden ipucu metni ve içerik karışımı."""
    note = vs.get_state(db, cid, "strategy") or {}
    learned = vs.get_state(db, cid, "learned") or {}
    lines = []
    if note:
        lines.append(f"Haftanın hedefi: {note.get('goal', '')}")
        if note.get("focus"):
            lines.append("Odak: " + "; ".join(note["focus"]))
        if note.get("avoid"):
            lines.append("Kaçın: " + "; ".join(note["avoid"]))
        if note.get("experiments"):
            lines.append("Bu hafta dene: " + "; ".join(note["experiments"]))
    if learned.get("strong_words"):
        lines.append("İyi giden konular: " + ", ".join(learned["strong_words"]))
    if learned.get("weak_words"):
        lines.append("Zayıf kalan konular: " + ", ".join(learned["weak_words"]))
    trends = trend.current(db, cid)
    if trends:
        lines.append("Gündemden en fazla 2 tanesini plana kat (açısıyla): "
                     + "; ".join(t["topic"] + (f" ({t['angle']})" if t.get("angle") else "") for t in trends[:4]))
    return "\n".join(lines), clean_mix(note.get("mix"))
