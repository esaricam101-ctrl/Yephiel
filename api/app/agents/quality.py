"""Kalite kontrol ajanı: içerik metni (senaryo + açıklama) onaya ve ücretsiz GPU'ya gitmeden önce denetlenir.

İki katman:
  1) Kurallar (her zaman, modelsiz): boş/uzun açıklama, hashtag sayısı, platform sınırları, karakterin "asla"
     listesine giren kelimeler (siyaset, sağlık tavsiyesi, abartılı ürün iddiası), "ben gerçek insanım" gibi
     yapay zekâ olduğunu inkâr eden ifadeler, DNA'daki quality.banned_words.
  2) Ücretsiz metin modeli: dil, ton, karaktere uygunluk, ilgi çekicilik; 0-10 puan.
Sonuç kötüyse taslak sorunlar söylenerek yeniden yazdırılır (en fazla 2 kez). Yine olmazsa içerik onayına
"⚠️ Kalite" notuyla gelir; son karar senindir. Yüz (Faz 2) ve ses (Faz 3) kontrolleri ayrıca sürer.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models
from ..sponsor import service as sponsors
from ..visual import service as vs
from . import ads
from .common import ask_json, free_cost

MIN_SCORE = 6.0
MAX_ATTEMPTS = 3          # ilk yazım + 2 düzeltme
CAPTION_MAX = 2200        # Instagram sınırı
HASHTAG_MAX = 10          # DNA 3-5 ister; 10 üstü spam gibi durur (Instagram en fazla 30)

# "asla" listesindeki başlıklar için örnek kelimeler (küçük harf, Türkçe)
NEVER_WORDS = {
    "siyaset": ["seçim", "parti", "cumhurbaşkan", "milletvekili", "hükümet", "muhalefet", "oy ver", "miting",
                "bakanlık", "meclis"],
    "sağlık": ["tedavi", "ilaç", "kilo ver", "diyet", "hastalığ", "doktor tavsiye", "şifa", "vitamin takviye"],
    "ürün": ["garantili", "%100", "mucize", "kesin sonuç", "anında zayıf", "sahte"],
}
AI_DENIAL = ["gerçek bir insanım", "gerçek insanım", "yapay zeka değilim", "yapay zekâ değilim", "ben bir insanım",
             "bot değilim"]


@dataclass
class Verdict:
    ok: bool
    score: float | None
    issues: list[str] = field(default_factory=list)
    provider: str = "kurallar"


def _never_groups(d: dict) -> list[str]:
    never = " ".join((d.get("personality") or {}).get("never", [])).lower()
    groups = []
    if "siyaset" in never or "politi" in never:
        groups.append("siyaset")
    if "sağlık" in never:
        groups.append("sağlık")
    if "ürün" in never:
        groups.append("ürün")
    return groups


def rule_issues(d: dict, script: str, caption: str, sponsor: str = "",
                proven: list[str] | None = None) -> list[str]:
    issues = ads.issues(sponsor, f"{script}\n{caption}", proven)
    cap = caption or ""
    if not cap.strip():
        issues.append("Açıklama boş")
    if len(cap) > CAPTION_MAX:
        issues.append(f"Açıklama çok uzun ({len(cap)} karakter, en fazla {CAPTION_MAX})")
    tags = re.findall(r"#\w+", cap)
    if cap.strip() and not tags:
        issues.append("Açıklamada hashtag yok (3-5 tane olmalı)")
    if len(tags) > HASHTAG_MAX:
        issues.append(f"Çok fazla hashtag ({len(tags)}, en fazla {HASHTAG_MAX})")
    text = f"{script}\n{cap}".lower()
    for g in _never_groups(d):
        hit = [w for w in NEVER_WORDS[g] if w in text]
        if hit:
            issues.append(f"Karakterin kaçındığı konu ({g}): {', '.join(hit[:3])}")
    banned = [w for w in ((d.get("quality") or {}).get("banned_words") or []) if str(w).lower() in text]
    if banned:
        issues.append("Yasaklı kelime: " + ", ".join(map(str, banned[:5])))
    denial = [w for w in AI_DENIAL if w in text]
    if denial:
        issues.append("Yapay zekâ olduğunu inkâr ediyor (platform kuralı ve DNA'ya aykırı)")
    return issues


def judge(d: dict, fmt: str, script: str, caption: str) -> tuple[float | None, list[str], str]:
    p = d.get("personality") or {}
    prompt = (f"Karakter: {d.get('name')}, ton {p.get('tone')}, değerler {', '.join(p.get('values', []))}; asla: "
              f"{', '.join(p.get('never', []))}.\nFormat: {fmt}\n\nSENARYO:\n{script[:2500]}\n\n"
              f"AÇIKLAMA:\n{caption[:1500]}\n\nBir içerik editörü olarak bu taslağı değerlendir: Türkçesi doğal ve "
              "hatasız mı, karakterin tonuna uygun mu, ilk cümle ilgi çekiyor mu, uygunsuz/riskli bir şey var mı. "
              'Sadece JSON döndür: {"score": 0-10, "issues": ["somut sorun", ...]} (sorun yoksa boş liste).')
    data, provider = ask_json(prompt, "Titiz ama adil bir editörsün. Türkçe yaz.")
    if not isinstance(data, dict) or "score" not in data:
        return None, [], ""
    try:
        score = max(0.0, min(10.0, float(data["score"])))
    except (TypeError, ValueError):
        return None, [], ""
    issues = [" ".join(str(i).split())[:200] for i in (data.get("issues") or []) if str(i).strip()][:5]
    return score, issues, provider


def review(db: Session, job: models.ContentJob, script: str, caption: str, attempt: int = 1) -> Verdict:
    d = vs.dna(db, job.character_id)
    issues = rule_issues(d, script, caption, job.sponsor, sponsors.proven(db, job))
    score, ai_issues, provider = judge(d, job.format, script, caption)
    ok = not issues and (score is None or score >= MIN_SCORE)
    if score is not None and score < MIN_SCORE:
        issues += ai_issues or [f"Editör puanı düşük ({score:.0f}/10)"]
    v = Verdict(ok=ok, score=score, issues=issues, provider=provider or "kurallar")
    db.add(models.QualityReview(character_id=job.character_id, job_id=job.id, attempt=attempt, ok=v.ok,
                                score=v.score, issues=v.issues, provider=v.provider))
    free_cost(db, job.character_id, provider, f"quality job {job.id}")
    vs.event(db, job.character_id, "quality_ok" if v.ok else "quality_issue",
             (f"puan {score:.0f}/10" if score is not None else "kurallar") + (f" · {'; '.join(issues)}"
                                                                               if issues else ""),
             job.id)
    return v


def feedback_text(v: Verdict) -> str:
    return ("\n\nÖnceki taslağında şu sorunlar vardı, bunları düzelterek baştan yaz:\n- "
            + "\n- ".join(v.issues))


def ensure(db: Session, job: models.ContentJob, write: Callable[[str], tuple[str, str]]) -> Verdict:
    """write(geri_bildirim) -> (senaryo, açıklama). Kaliteyi geçene kadar (en fazla 3 yazım) yazdırır.
    Geçemezse içeriğin notuna uyarı düşer; içerik yine onayına gelir."""
    fb = ""
    v = Verdict(ok=True, score=None)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        script, caption = write(fb)
        v = review(db, job, script, caption, attempt)
        if v.ok:
            return v
        fb = feedback_text(v)
    job.note = ("⚠️ Kalite: " + "; ".join(v.issues))[:500]
    return v


def stats(db: Session, cid: str, days: int = 30) -> dict:
    from datetime import datetime, timedelta, timezone
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(select(models.QualityReview.ok, func.count()).where(
        models.QualityReview.character_id == cid, models.QualityReview.created_at >= since)
        .group_by(models.QualityReview.ok)).all()
    c = {bool(ok): n for ok, n in rows}
    return {"days": days, "passed": c.get(True, 0), "flagged": c.get(False, 0)}


def last_for(db: Session, job_id: int) -> dict | None:
    r = db.scalar(select(models.QualityReview).where(models.QualityReview.job_id == job_id)
                  .order_by(models.QualityReview.id.desc()).limit(1))
    if r is None:
        return None
    return {"ok": r.ok, "score": r.score, "issues": r.issues, "attempt": r.attempt, "provider": r.provider}
