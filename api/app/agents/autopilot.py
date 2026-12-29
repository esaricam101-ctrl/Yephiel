"""Oto pilot: ajanları her gün ve her hafta sırayla çalıştırır, takılan işleri yakalar.

Her gün (n8n 09:00 ve 10:00 çağırır; n8n çalışmazsa sunucu 11:00/12:00'de kendisi yapar):
  fotoğraf : bugünün planlı içeriği (yoksa yeni) -> İçerik ajanı yazar -> Kalite kontrol -> görsel sırası
             (LoRA hazır değilse metin görselsiz onaya gelir)
  video    : bugünün planlı videosu (yoksa trendlerden/serbest konu) -> senaryo -> Kalite kontrol -> video sırası
Her pazar 19:30 (n8n; olmazsa 21:00'de sunucu): istatistikleri çek -> analitik raporu -> öğren -> trendler ->
  strateji notu -> haftalık plan. Her adımın sonucu kaydedilir; biri düşerse diğerleri devam eder.
Bekçi (her 10 dk, sunucunun içinde): onay bekleyenleri hatırlatır, onaylanıp yayına giremeyeni tekrar dener,
  günlerce takılı kalan işleri bildirir/kapatır, kaçan günlük/haftalık adımları kendisi çalıştırır.
Oto pilot karakter başına kapatılabilir (/otopilot kapat). Hepsi ücretsiz.
"""
from __future__ import annotations

import logging
import time as _time
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..ai import text as text_ai
from ..db import SessionLocal
from ..publish import analytics
from ..publish import service as publish_service
from ..publish.http import PublishError
from ..sponsor import service as sponsors
from ..video import content, shorts
from ..visual import service as vs
from . import learning, quality, strategy, trend
from .common import TZ, free_cost

log = logging.getLogger("yephiel.autopilot")
CATCHUP_HOUR = {"photo": 11, "short": 12}  # n8n bu saate kadar çalıştırmadıysa sunucu kendisi yapar
WEEKLY_CATCHUP_HOUR = 21                    # pazar
STUCK_IMAGE_HOURS = 36
STUCK_VIDEO_HOURS = 36
STUCK_SCRIPTED_HOURS = 6
REMIND_APPROVAL_HOURS = 24
WATCH_EVERY_MIN = 10


def local_now() -> datetime:
    return datetime.now(TZ)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


# ---------- açık/kapalı ----------
def enabled(db: Session, cid: str) -> bool:
    return bool((vs.get_state(db, cid, "autopilot") or {"enabled": True}).get("enabled", True))


def set_enabled(db: Session, cid: str, on: bool, actor: str) -> dict:
    vs.set_state(db, cid, "autopilot", {"enabled": on, "at": vs.now_iso(), "by": actor})
    vs.event(db, cid, "autopilot_on" if on else "autopilot_off", "", actor=actor)
    db.commit()
    return {"enabled": on}


# ---------- İçerik ajanı: fotoğraf metni ----------
def write_photo_draft(db: Session, job: models.ContentJob) -> quality.Verdict:
    """Senaryo + açıklama yazar, Kalite kontrolden geçirir. NoProviderError fırlatabilir."""
    d = vs.dna(db, job.character_id)
    system = (f"Sen {d.get('name')} adlı yapay zekâ influencer karakterisin. "
              f"Kişilik: {d.get('personality')}. Türkçe yaz. Yapay zekâ olduğunu gizleme.")
    prompt = (f"Konu: {job.topic or 'günlük İstanbul anı'}\nFormat: {job.format}\n"
              "Önce 'SENARYO:' başlığıyla kısa bir çekim/sahne senaryosu, sonra 'AÇIKLAMA:' "
              "başlığıyla paylaşım açıklaması ve 3-5 hashtag yaz." + sponsors.prompt_rules(db, job))

    def write(feedback: str) -> tuple[str, str]:
        out, provider = text_ai.generate(prompt + feedback, system)
        script, _, caption = out.partition("AÇIKLAMA:")
        job.script = script.replace("SENARYO:", "").strip()
        job.caption = caption.strip()
        free_cost(db, job.character_id, provider, f"draft job {job.id}")
        vs.event(db, job.character_id, "drafted", provider, job.id)
        return job.script, job.caption

    if job.note.startswith("⚠️ Kalite"):
        job.note = ""
    v = quality.ensure(db, job, write)
    job.status = "scripted"
    return v


def _prepare_image(db: Session, job: models.ContentJob, actor: str) -> dict:
    """Görseli sıraya koyar; olmazsa metni görselsiz onaya gönderir (n8n'deki 'prepare' adımı)."""
    try:
        return vs.queue_image(db, job, actor)
    except vs.KNOWN_ERRORS as e:
        db.rollback()
        job = db.get(models.ContentJob, job.id)
        job.status = "awaiting_approval"
        job.note = (f"{job.note} · " if job.note else "") + f"Görselsiz: {e}"[:400]
        vs.event(db, job.character_id, "sent_without_image", str(e), job.id, actor)
        db.commit()
        return {"queued": False, "note": job.note}


def _schedule_today(db: Session, cid: str, job: models.ContentJob) -> None:
    """Plansız günlük içeriğe öğrenilen saati verir (geçtiyse boş kalır: onaylanınca hemen yayınlanır)."""
    if job.scheduled_at is not None:
        return
    hour, _ = learning.hour_for(db, cid, job.format)
    when = datetime.combine(local_now().date(), time(hour, 0), TZ)
    if when > local_now() + timedelta(hours=1):
        job.scheduled_at = when


def _mark_daily(db: Session, cid: str, fmt: str, result: dict) -> None:
    st = vs.get_state(db, cid, "daily_runs") or {}
    st[fmt] = {"date": local_now().date().isoformat(), "at": vs.now_iso(), "result": result}
    vs.set_state(db, cid, "daily_runs", st)


def ran_today(db: Session, cid: str, fmt: str) -> bool:
    st = (vs.get_state(db, cid, "daily_runs") or {}).get(fmt) or {}
    return st.get("date") == local_now().date().isoformat()


def daily(db: Session, cid: str, fmt: str, actor: str = "n8n", force: bool = False) -> dict:
    if fmt not in ("photo", "short"):
        raise vs.VisualError("Günlük oto pilot sadece photo ve short içindir")
    if not force and not enabled(db, cid):
        return {"character_id": cid, "skipped": "oto pilot kapalı"}
    if not force and ran_today(db, cid, fmt):
        return {"character_id": cid, "skipped": "bugün zaten yapıldı"}
    job = content.daily_job(db, cid, fmt, actor)
    result: dict = {"character_id": cid, "job_id": job.id, "format": fmt}
    try:
        if fmt == "photo":
            if job.status in ("idea", "failed", "rejected"):
                v = write_photo_draft(db, job)
                result["quality"] = {"ok": v.ok, "score": v.score}
            _schedule_today(db, cid, job)
            db.commit()
            result.update(_prepare_image(db, job, actor))
        else:
            if not job.topic:
                picks = [t for t in trend.current(db, cid) if t.get("format") == "short"]
                used = set((vs.get_state(db, cid, "trends_used") or {}).get("topics", []))
                pick = next((t for t in picks if t["topic"] not in used), None)
                if pick:
                    job.topic = f"{pick['topic']}: {pick['angle']}"[:300] if pick.get("angle") else pick["topic"]
                    vs.set_state(db, cid, "trends_used", {"topics": list(used | {pick["topic"]})[-50:]})
                    result["trend"] = pick["topic"]
            _schedule_today(db, cid, job)
            db.commit()
            result.update(shorts.queue_short(db, job, actor))
    except (text_ai.NoProviderError, *vs.KNOWN_ERRORS) as e:
        db.rollback()
        result["error"] = str(e)[:300]
        vs.event(db, cid, "video_error" if fmt == "short" else "autopilot_error",
                 f"Günlük {'video' if fmt == 'short' else 'fotoğraf'} hazırlanamadı: {e}", job.id, actor)
    _mark_daily(db, cid, fmt, {k: v for k, v in result.items() if k in ("job_id", "error", "queued")})
    db.commit()
    return result


# ---------- haftalık döngü ----------
def week_key(dt: datetime | None = None) -> str:
    y, w, _ = (dt or local_now()).isocalendar()
    return f"{y}-W{w:02d}"


def weekly(db: Session, cid: str, actor: str = "n8n", force: bool = False) -> dict:
    if not force and not enabled(db, cid):
        return {"character_id": cid, "skipped": "oto pilot kapalı"}
    if not force and (vs.get_state(db, cid, "weekly_run") or {}).get("week") == week_key():
        return {"character_id": cid, "skipped": "bu hafta zaten yapıldı"}
    steps: dict = {}

    def run(name: str, fn):
        try:
            steps[name] = fn() or "tamam"
        except Exception as e:  # bir ajan düşerse diğerleri devam etsin
            db.rollback()
            steps[name] = f"hata: {str(e)[:200]}"
            log.warning("haftalık %s: %s", name, e)

    run("istatistik", lambda: bool(analytics.collect(db, cid)) and "tamam")
    run("rapor", lambda: analytics.weekly_report(db, cid, actor) and "tamam")
    run("öğrenme", lambda: f"{learning.learn(db, cid, actor)['samples']} içerik")
    run("trend", lambda: f"{len(trend.refresh(db, cid, actor)['items'])} konu")
    run("strateji", lambda: strategy.weekly(db, cid, actor)["provider"])
    run("plan", lambda: f"{len(content.plan_week(db, cid, actor))} içerik")
    vs.set_state(db, cid, "weekly_run", {"week": week_key(), "at": vs.now_iso(), "steps": steps})
    vs.event(db, cid, "weekly_loop", " · ".join(f"{k}: {v}" for k, v in steps.items()), actor=actor)
    db.commit()
    return {"character_id": cid, "steps": steps}


# ---------- bekçi ----------
def _alert_once(db: Session, cid: str, key: str, action: str, detail: str, job_id: int | None = None) -> bool:
    st = vs.get_state(db, cid, "watchdog") or {}
    sent = st.get("sent", {})
    if key in sent:
        return False
    sent[key] = vs.now_iso()
    if len(sent) > 300:
        sent = dict(sorted(sent.items(), key=lambda kv: kv[1])[-200:])
    vs.set_state(db, cid, "watchdog", {**st, "sent": sent})
    vs.event(db, cid, action, detail, job_id)
    return True


def watchdog(db: Session, cid: str) -> dict:
    now = datetime.now(timezone.utc)
    out = {"character_id": cid, "actions": []}
    jobs = db.scalars(select(models.ContentJob).where(
        models.ContentJob.character_id == cid,
        models.ContentJob.status.in_(("scripted", "image_queued", "video_queued", "awaiting_approval",
                                       "approved")))).all()
    gpu_busy = bool(vs.get_state(db, cid, "gpu_run"))
    waiting = []
    for j in jobs:
        age = (now - _aware(j.updated_at or j.created_at)).total_seconds() / 3600
        if j.status == "image_queued" and age > STUCK_IMAGE_HOURS and not gpu_busy:
            j.status, j.note = "failed", f"Görsel {STUCK_IMAGE_HOURS} saattir üretilemedi (bekçi kapattı)"
            vs.event(db, cid, "watchdog", j.note, j.id)
            db.commit()
            out["actions"].append(f"#{j.id} görsel kapatıldı")
        elif j.status == "video_queued" and age > STUCK_VIDEO_HOURS:
            if _alert_once(db, cid, f"video:{j.id}", "watchdog",
                           f"Video {int(age)} saattir hazırlanıyor; /video durum ile bak", j.id):
                out["actions"].append(f"#{j.id} video uyarısı")
        elif j.status == "scripted" and age > STUCK_SCRIPTED_HOURS and j.format in ("photo", "carousel", "story"):
            db.commit()
            _prepare_image(db, j, "watchdog")  # n8n yazdı ama görsel adımı çalışmadı
            db.commit()
            out["actions"].append(f"#{j.id} görsel adımına itildi")
        elif j.status == "awaiting_approval" and age > REMIND_APPROVAL_HOURS:
            waiting.append(j.id)
        elif j.status == "approved" and age > 1 and _publishable(db, j):
            try:  # onaylandı ama yayın planına giremedi (ör. geçici hata): tekrar dene
                publish_service.schedule(db, j, "watchdog")
                out["actions"].append(f"#{j.id} yayın planı yeniden denendi")
            except PublishError as e:
                j.note = str(e)[:500]
    if waiting:
        day = local_now().date().isoformat()
        if _alert_once(db, cid, f"remind:{day}", "approval_reminder",
                       f"{len(waiting)} içerik 1 günden uzun süredir onayını bekliyor: "
                       + ", ".join(f"#{i}" for i in waiting[:10]) + " (/onay)"):
            out["actions"].append("onay hatırlatması")
    db.commit()
    # kaçan günlük/haftalık adımlar
    if enabled(db, cid):
        ln = local_now()
        for fmt, hour in CATCHUP_HOUR.items():
            if ln.hour >= hour and not ran_today(db, cid, fmt):
                vs.event(db, cid, "autopilot_catchup", f"Günlük {fmt} adımı n8n'den gelmedi; sunucu yapıyor")
                db.commit()
                daily(db, cid, fmt, "watchdog")
                out["actions"].append(f"günlük {fmt} telafi")
        if ln.weekday() == 6 and ln.hour >= WEEKLY_CATCHUP_HOUR and \
                (vs.get_state(db, cid, "weekly_run") or {}).get("week") != week_key():
            vs.event(db, cid, "autopilot_catchup", "Haftalık döngü n8n'den gelmedi; sunucu yapıyor")
            db.commit()
            weekly(db, cid, "watchdog")
            out["actions"].append("haftalık döngü telafi")
    return out


def _publishable(db: Session, j: models.ContentJob) -> bool:
    """Onaylı ama planı olmayan, yayınlanabilir medyası olan içerik mi (sessizce bekleyenleri tekrar dener)."""
    found = publish_service.job_media(db, j) if j.platforms else None
    if found is None or not publish_service.targets(j, found[0]):
        return False
    return db.scalar(select(models.Post.id).where(models.Post.job_id == j.id).limit(1)) is None


_last_watch = {"t": 0.0}


def watch_all(ids: list[str]) -> None:
    """Yayın işçisinden her dakika çağrılır; 10 dakikada bir bekçiyi çalıştırır."""
    if _time.time() - _last_watch["t"] < WATCH_EVERY_MIN * 60:
        return
    _last_watch["t"] = _time.time()
    for cid in ids:
        with SessionLocal() as db:
            try:
                watchdog(db, cid)
            except Exception as e:  # bekçi asla sunucuyu düşürmesin
                db.rollback()
                log.warning("bekçi %s: %s", cid, e)


def status(db: Session, cid: str) -> dict:
    return {
        "enabled": enabled(db, cid),
        "daily_runs": vs.get_state(db, cid, "daily_runs") or {},
        "weekly_run": vs.get_state(db, cid, "weekly_run"),
        "strategy": vs.get_state(db, cid, "strategy"),
        "learned": vs.get_state(db, cid, "learned"),
        "trends": vs.get_state(db, cid, "trends"),
        "trends_manual": trend.manual(db, cid),
        "quality": quality.stats(db, cid),
    }
