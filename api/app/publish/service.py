"""Yayın sırası: onaylanan içerik -> platform başına bir yayın kaydı -> zamanı gelince resmi API ile yayın.

Kurallar:
- Sadece senin onayladığın içerik yayınlanır. Onay anında yayınlar planlanır (zamanı geçmişse hemen).
- fotoğraf -> Instagram + Facebook; video (Shorts/Reels) -> Instagram, Facebook, YouTube, TikTok
  (içeriğin platform listesinde olanlar).
- Hesap bağlı değilse dosya ve açıklama Telegram'a gelir, elle yüklersin (manual).
- Geçici hatada 10/20 dk sonra tekrar denenir; 3 denemede olmazsa sana haber verilir.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..agents import ads
from ..config import settings
from ..sponsor import product
from ..sponsor import service as sponsors
from ..visual import service as vs
from . import accounts, platforms
from .http import NotConnected, PublishError, RetryLater

log = logging.getLogger("yephiel.publish")

PLATFORM_TR = {"instagram": "Instagram", "facebook": "Facebook", "youtube": "YouTube", "tiktok": "TikTok"}
FOR_IMAGE = ("instagram", "facebook")
FOR_VIDEO = ("instagram", "facebook", "youtube", "tiktok")
MAX_ATTEMPTS = 3
PER_TICK = 8
OK_STATES = ("published", "private", "inbox", "manual")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def job_media(db: Session, job: models.ContentJob) -> tuple[str, models.Asset] | None:
    """Yayınlanacak dosya: videosu varsa video, yoksa görsel (en son üretilen)."""
    for kind in ("video", "image"):
        a = db.scalar(select(models.Asset).where(models.Asset.job_id == job.id, models.Asset.kind == kind)
                      .order_by(models.Asset.id.desc()).limit(1))
        if a is not None:
            return kind, a
    return None


def targets(job: models.ContentJob, kind: str) -> list[str]:
    allowed = FOR_VIDEO if kind == "video" else FOR_IMAGE
    return [p for p in allowed if p in (job.platforms or [])]


def caption_for(db: Session, job: models.ContentJob) -> str:
    cap = (job.caption or job.topic or "").strip()
    d = vs.dna(db, job.character_id)
    if (d.get("disclosure") or {}).get("ai_label") and "yapay zek" not in cap.lower():
        cap = f"{cap}\n\n🤖 Yapay zekâ ile üretildi." if cap else "🤖 Yapay zekâ ile üretildi."
    return ads.with_label(job.sponsor, cap)


def title_for(db: Session, job: models.ContentJob) -> str:
    p = db.get(models.VideoPlan, job.id)
    return (p.title if p and p.title else job.topic or "Yephiel").strip()


def media_for(db: Session, job: models.ContentJob) -> platforms.Media:
    found = job_media(db, job)
    if found is None:
        raise PublishError("Yayınlanacak görsel/video yok")
    kind, a = found
    return platforms.Media(kind=kind, url=settings.public_url + a.url, path=vs.media_path(a.url),
                           caption=caption_for(db, job), title=title_for(db, job),
                           sponsored=bool(job.sponsor))


# ---------- planlama ----------
def schedule(db: Session, job: models.ContentJob, actor: str = "system") -> list[models.Post]:
    """Onaylanan içeriğin yayınlarını planlar. Yayınlanacak bir şey yoksa içerik 'onaylı' kalır."""
    if job.status not in ("approved", "failed", "scheduled"):
        raise PublishError(f"Önce onaylanmalı (durum: {job.status})")
    if not job.platforms:
        return []
    found = job_media(db, job)
    if found is None:
        job.note = "Yayınlanmadı: görsel/video yok"
        vs.event(db, job.character_id, "publish_skipped", job.note, job.id, actor)
        return []
    kind, asset = found
    problems = sponsors.issues(db, job)
    if kind == "image" and product.wrong_brand(job, asset):
        problems.append("Görselde başka bir markanın ürünü var, görselin yeniden üretilmesi gerekiyor")
    if kind == "video" and (asset.meta or {}).get("sponsor", "") != job.sponsor:
        problems.append("Videodaki reklam ibaresi güncel değil, videonun yeniden birleştirilmesi gerekiyor")
    if problems:  # reklam kuralları onayla aşılamaz
        job.status = "awaiting_approval"
        raise PublishError("Reklam yayınlanamaz: " + "; ".join(problems))
    want = targets(job, kind)
    if not want:
        job.note = f"Yayınlanmadı: {kind} bu platformlara gönderilemez ({', '.join(job.platforms)})"
        vs.event(db, job.character_id, "publish_skipped", job.note, job.id, actor)
        return []
    existing = {p.platform: p for p in db.scalars(select(models.Post).where(models.Post.job_id == job.id))}
    due = max(utcnow(), aware(job.scheduled_at) or utcnow())
    out = []
    for plat in want:
        p = existing.get(plat)
        if p is None:
            p = models.Post(character_id=job.character_id, job_id=job.id, platform=plat, due_at=due)
            db.add(p)
        elif p.status in ("failed", "cancelled"):
            p.status, p.attempts, p.error, p.due_at, p.state = "queued", 0, "", due, {}
        else:
            continue
        out.append(p)
    job.status = "scheduled"
    db.flush()
    when = "hemen" if due <= utcnow() + timedelta(minutes=1) else \
        due.astimezone(_tz()).strftime("%d.%m %H:%M")
    if out:
        vs.event(db, job.character_id, "publish_scheduled",
                 f"{', '.join(PLATFORM_TR[p.platform] for p in out)} · {when}", job.id, actor)
    return out


def _tz():
    from zoneinfo import ZoneInfo
    return ZoneInfo("Europe/Istanbul")


def publish_now(db: Session, job: models.ContentJob, actor: str) -> list[models.Post]:
    """Planlanmış (veya hata almış) yayınları hemen başlatır."""
    if job.status in ("approved", "failed"):
        job.scheduled_at = None
        posts = schedule(db, job, actor)
    else:
        posts = []
    for p in db.scalars(select(models.Post).where(models.Post.job_id == job.id,
                                                  models.Post.status.in_(("queued", "failed")))):
        if p.status == "failed":
            p.status, p.attempts, p.error, p.state = "queued", 0, "", {}
        p.due_at = utcnow()
        if p not in posts:
            posts.append(p)
    if posts and job.status != "scheduled":
        job.status = "scheduled"
    return posts


def cancel(db: Session, job: models.ContentJob, actor: str) -> int:
    """Henüz başlamamış yayınları iptal eder; içerik 'onaylı'ya döner."""
    n = 0
    for p in db.scalars(select(models.Post).where(models.Post.job_id == job.id, models.Post.status == "queued")):
        p.status = "cancelled"
        n += 1
    if n and job.status == "scheduled":
        busy = db.scalar(select(models.Post.id).where(models.Post.job_id == job.id,
                                                      models.Post.status == "processing").limit(1))
        if busy is None:
            job.status = "approved"
    vs.event(db, job.character_id, "publish_cancelled", f"{n} yayın iptal", job.id, actor)
    return n


# ---------- her dakika ----------
def tick(db: Session, cid: str = "yephiel") -> dict:
    now = utcnow()
    rows = db.scalars(select(models.Post).where(
        models.Post.character_id == cid, models.Post.status.in_(("queued", "processing")))
        .order_by(models.Post.due_at, models.Post.id)).all()
    due = [p for p in rows if aware(p.due_at) <= now][:PER_TICK]
    done = 0
    for p in due:
        step(db, p)
        db.commit()
        done += 1
    return {"state": "ok", "stepped": done, "waiting": len(rows) - done}


def step(db: Session, post: models.Post) -> None:
    job = db.get(models.ContentJob, post.job_id)
    plat = PLATFORM_TR.get(post.platform, post.platform)
    try:
        acc = accounts.get(db, post.character_id, accounts.PLATFORM_PROVIDER[post.platform])
        if acc is None:
            raise NotConnected(plat)
        media = media_for(db, job)
        result = platforms.STEPS[post.platform](acc, post, media)
    except NotConnected:
        post.status = "manual"
        post.error = "Hesap bağlı değil: dosya Telegram'a gönderildi, elle yükle"
    except PublishError as e:
        _fail(db, post, job, str(e))
        if "/baglan" in str(e):
            _mark_problem(db, post, str(e))
    except Exception as e:  # RetryLater ve beklenmeyen hatalar: biraz sonra tekrar
        post.attempts += 1
        post.error = str(e)[:500]
        if not isinstance(e, RetryLater):
            log.warning("yayın %s #%s: %s", post.platform, post.job_id, e)
        if post.attempts >= MAX_ATTEMPTS:
            _fail(db, post, job, f"{MAX_ATTEMPTS} denemede olmadı: {e}")
        else:
            post.due_at = utcnow() + timedelta(minutes=10 * post.attempts)
    else:
        post.status = result
        if result in ("published", "private", "inbox"):
            post.published_at = utcnow()
            post.error = ""
            vs.event(db, post.character_id, "published", _done_text(post), post.job_id)
    if post.status in models.POST_DONE:
        finalize(db, job)


def _done_text(p: models.Post) -> str:
    plat = PLATFORM_TR.get(p.platform, p.platform)
    note = {"published": "yayında", "private": "gizli yüklendi (YouTube Studio'dan herkese açabilirsin)",
            "inbox": "TikTok uygulamana taslak olarak gitti, bildirime dokunup Paylaş'a bas"}.get(p.status, p.status)
    return f"{plat}: {note}" + (f"\n{p.url}" if p.url else "")


def _fail(db: Session, post: models.Post, job: models.ContentJob | None, msg: str) -> None:
    post.status = "failed"
    post.error = msg[:500]
    vs.event(db, post.character_id, "publish_failed",
             f"{PLATFORM_TR.get(post.platform, post.platform)}: {msg[:400]}", post.job_id)


def _mark_problem(db: Session, post: models.Post, msg: str) -> None:
    acc = accounts.get(db, post.character_id, accounts.PLATFORM_PROVIDER[post.platform])
    if acc is not None:
        accounts.update_data(acc, problem=msg[:300])


def finalize(db: Session, job: models.ContentJob | None) -> None:
    if job is None:
        return
    posts = db.scalars(select(models.Post).where(models.Post.job_id == job.id)).all()
    if not posts or any(p.status not in models.POST_DONE for p in posts):
        return
    if job.status != "scheduled":
        return
    live = [p for p in posts if p.status in OK_STATES]
    if not live:
        job.status = "failed" if any(p.status == "failed" for p in posts) else "approved"
        return
    job.status = "published"
    manual = [PLATFORM_TR[p.platform] for p in posts if p.status == "manual"]
    if manual:
        vs.event(db, job.character_id, "publish_manual", ", ".join(manual), job.id)


def post_dict(p: models.Post) -> dict:
    return {"id": p.id, "job_id": p.job_id, "platform": p.platform, "status": p.status, "url": p.url,
            "external_id": p.external_id, "error": p.error, "attempts": p.attempts,
            "due_at": aware(p.due_at).isoformat() if p.due_at else None,
            "published_at": aware(p.published_at).isoformat() if p.published_at else None}


def overview(db: Session, cid: str) -> dict:
    rows = db.scalars(select(models.Post).where(models.Post.character_id == cid)
                      .order_by(models.Post.id.desc()).limit(200)).all()
    by: dict[str, int] = {}
    for p in rows:
        by[p.status] = by.get(p.status, 0) + 1
    upcoming = sorted((p for p in rows if p.status in ("queued", "processing")), key=lambda p: aware(p.due_at))
    recent = [p for p in rows if p.status not in ("queued", "processing")][:20]
    return {"counts": by, "upcoming": [post_dict(p) for p in upcoming[:20]],
            "recent": [post_dict(p) for p in recent], "accounts": accounts.status(db, cid)}
