"""Analitik öğrenme ajanı: yayınlanan içeriklerin sayılarından ders çıkarır.

Her içerik için bir "başarı puanı" hesaplanır: o platformdaki ortalama gönderiye göre kaç kat iyi
(1,0 = ortalama, 2,0 = iki kat). Görüntülenme %70, etkileşim (beğeni, yorum×2, paylaşım×3, kaydetme×3) %30
ağırlıklıdır. Böylece Instagram ile YouTube'un farklı ölçekleri birbirini ezmez.

Puanlardan çıkanlar (character_state "learned"):
  - format başına ortalama puan  -> strateji ajanı içerik karışımını buna göre ayarlar
  - format + saat başına puan    -> takvim saatleri en iyi saate kayar (yeterli veri varsa)
  - haftanın günü                -> raporda gösterilir
  - konu kelimeleri              -> güçlü/zayıf konular plana ipucu olarak gider
Yeterli veri yoksa varsayılan saatler kalır. Öğrenme durmasın diye içeriklerin ~%20'si farklı bir saatte
denenir (keşif).
"""
from __future__ import annotations

import random
import re
from datetime import timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..publish import analytics
from ..publish.service import aware, utcnow
from ..visual import service as vs
from .common import TZ

DEFAULT_HOURS = {"photo": 9, "short": 18, "carousel": 12, "story": 20}
ALLOWED_HOURS = range(7, 23)       # gece yayın yok
MIN_POSTS = 8                      # saat öğrenmek için en az bu kadar puanlı içerik
MIN_BUCKET = 3                     # bir saatin "iyi" sayılması için o saatte en az bu kadar içerik
EXPLORE = 0.2                      # keşif oranı
WINDOW_DAYS = 90
MATURE_HOURS = 24                  # yeni gönderinin sayıları oturmadan puanlanmaz
DAYS_TR = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
STOP = set("için ile gibi daha çok bir iki üç ve veya ama bugün sabah akşam gece yeni günü "
           "istanbul'da istanbul yephiel bence kadar olan olarak".split())


def _words(topic: str) -> set[str]:
    out = set()
    for w in re.findall(r"[0-9a-zçğıöşüâîû']+", (topic or "").lower()):
        w = w.split("'")[0]
        if len(w) >= 4 and w not in STOP:
            out.add(w)
    return out


def samples(db: Session, cid: str, days: int = WINDOW_DAYS) -> list[dict]:
    """İçerik başına puan: [{job_id, format, hour, weekday, topic, score, platforms}]."""
    since, mature = utcnow() - timedelta(days=days), utcnow() - timedelta(hours=MATURE_HOURS)
    latest = analytics.latest_per_post(db, cid)
    posts = [p for p in db.scalars(select(models.Post).where(models.Post.character_id == cid)).all()
             if p.published_at and since <= aware(p.published_at) <= mature and p.id in latest]
    by_plat: dict[str, list[tuple[models.Post, float, float]]] = {}
    for p in posts:
        m = latest[p.id]
        views = float(m.views if m.views is not None else (m.reach or 0))
        eng = float((m.likes or 0) + 2 * (m.comments or 0) + 3 * (m.shares or 0) + 3 * (m.saves or 0))
        by_plat.setdefault(p.platform, []).append((p, views, eng))
    per_job: dict[int, list[float]] = {}
    first: dict[int, models.Post] = {}
    for rows in by_plat.values():
        mv = median([v for _, v, _ in rows]) or 1.0
        me = median([e for _, _, e in rows]) or 1.0
        for p, v, e in rows:
            per_job.setdefault(p.job_id, []).append(0.7 * v / mv + 0.3 * e / me)
            if p.job_id not in first or aware(p.published_at) < aware(first[p.job_id].published_at):
                first[p.job_id] = p
    jobs = {j.id: j for j in db.scalars(select(models.ContentJob).where(
        models.ContentJob.id.in_(list(per_job) or [0])))}
    out = []
    for jid, scores in per_job.items():
        j, p = jobs.get(jid), first[jid]
        if j is None:
            continue
        local = aware(p.published_at).astimezone(TZ)
        out.append({"job_id": jid, "format": j.format, "hour": local.hour, "weekday": local.weekday(),
                    "topic": j.topic, "score": round(sum(scores) / len(scores), 3), "platforms": len(scores)})
    return out


def _avg(xs: list[float]) -> float:
    return round(sum(xs) / len(xs), 3) if xs else 0.0


def learn(db: Session, cid: str, actor: str = "system") -> dict:
    """Puanları hesaplar, öğrenilenleri kaydeder ve döner."""
    ss = samples(db, cid)
    prev = vs.get_state(db, cid, "learned") or {}
    by_fmt: dict[str, list[float]] = {}
    by_hour: dict[str, dict[int, list[float]]] = {}
    by_day: dict[int, list[float]] = {}
    by_word: dict[str, list[float]] = {}
    for s in ss:
        by_fmt.setdefault(s["format"], []).append(s["score"])
        by_hour.setdefault(s["format"], {}).setdefault(s["hour"], []).append(s["score"])
        by_day.setdefault(s["weekday"], []).append(s["score"])
        for w in _words(s["topic"]):
            by_word.setdefault(w, []).append(s["score"])
    hours = dict(DEFAULT_HOURS)
    hours.update(prev.get("hours") or {})
    hour_notes = {}
    for fmt, buckets in by_hour.items():
        total = sum(len(v) for v in buckets.values())
        good = {h: _avg(v) for h, v in buckets.items() if len(v) >= MIN_BUCKET and h in ALLOWED_HOURS}
        if total >= MIN_POSTS and good:
            best = max(good, key=good.get)
            if best != hours.get(fmt):
                hour_notes[fmt] = f"{hours.get(fmt)}:00 → {best}:00"
            hours[fmt] = best
    words = {w: _avg(v) for w, v in by_word.items() if len(v) >= 2}
    strong = sorted((w for w in words if words[w] >= 1.15), key=lambda w: -words[w])[:6]
    weak = sorted((w for w in words if words[w] <= 0.85), key=lambda w: words[w])[:6]
    learned = {
        "at": vs.now_iso(), "samples": len(ss),
        "formats": {f: {"count": len(v), "avg": _avg(v)} for f, v in by_fmt.items()},
        "hours": hours,
        "hour_scores": {f: {str(h): {"count": len(v), "avg": _avg(v)} for h, v in sorted(b.items())}
                        for f, b in by_hour.items()},
        "weekdays": {DAYS_TR[d]: {"count": len(v), "avg": _avg(v)} for d, v in sorted(by_day.items())},
        "strong_words": strong, "weak_words": weak,
        "top": sorted(ss, key=lambda s: -s["score"])[:3], "bottom": sorted(ss, key=lambda s: s["score"])[:3],
        "hour_changes": hour_notes,
    }
    vs.set_state(db, cid, "learned", learned)
    detail = f"{len(ss)} içerik puanlandı"
    if hour_notes:
        detail += " · saat değişti: " + ", ".join(f"{f} {n}" for f, n in hour_notes.items())
    vs.event(db, cid, "learned", detail, actor=actor)
    db.commit()
    return learned


def hour_for(db: Session, cid: str, fmt: str, rnd: random.Random | None = None) -> tuple[int, bool]:
    """Bu format için yayın saati: (saat, keşif_mi). Öğrenilen saat; arada bir farklı saat denenir."""
    rnd = rnd or random
    learned = vs.get_state(db, cid, "learned") or {}
    base = int((learned.get("hours") or {}).get(fmt, DEFAULT_HOURS.get(fmt, 12)))
    if rnd.random() < EXPLORE:
        options = [h for h in (base - 3, base - 2, base + 2, base + 3) if h in ALLOWED_HOURS]
        if options:
            return rnd.choice(options), True
    return base, False


def summary_text(learned: dict | None) -> str:
    """Strateji ajanına ve rapora giden kısa özet."""
    if not learned or not learned.get("samples"):
        return "Henüz puanlanacak kadar yayın yok."
    lines = [f"{learned['samples']} içerik puanlandı (1,0 = platform ortalaması)."]
    for f, v in learned.get("formats", {}).items():
        lines.append(f"- {f}: {v['count']} içerik, ortalama puan {v['avg']}")
    lines.append("- yayın saatleri: " + ", ".join(f"{f} {h}:00" for f, h in learned.get("hours", {}).items()))
    days = learned.get("weekdays") or {}
    if days:
        best = max(days, key=lambda d: days[d]["avg"])
        lines.append(f"- en iyi gün: {best} ({days[best]['avg']})")
    if learned.get("strong_words"):
        lines.append("- iyi giden konular: " + ", ".join(learned["strong_words"]))
    if learned.get("weak_words"):
        lines.append("- zayıf kalan konular: " + ", ".join(learned["weak_words"]))
    return "\n".join(lines)
