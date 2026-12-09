"""Faz 3 uçları: ses kimliği, Shorts videoları, haftalık plan, kör Türkçe metin testi. Hepsi ücretsiz."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import models
from ..db import SessionLocal, get_db
from ..visual import service as vs
from . import content, shorts, voice

log = logging.getLogger("yephiel.video")
router = APIRouter(prefix="/api")
KNOWN = vs.KNOWN_ERRORS


def _http(e: Exception) -> HTTPException:
    return HTTPException(409, str(e))


_last_error = {"msg": ""}


def tick_once(character_id: str = "yephiel") -> dict:
    """Sunucudaki video adımları (HF klipleri, montaj). GPU sırası her dakika bundan önce çalışır."""
    with SessionLocal() as db:
        try:
            r = shorts.tick(db, character_id)
            _last_error["msg"] = ""
            return r
        except Exception as e:  # sunucu çökmesin
            db.rollback()
            msg = str(e)[:500]
            log.warning("video sırası: %s", msg)
            if msg != _last_error["msg"]:
                _last_error["msg"] = msg
                vs.event(db, character_id, "video_error", f"Video sırası: {msg}")
                db.commit()
            return {"state": "error", "error": msg}


class Actor(BaseModel):
    actor: str = "panel"


# ---------- ses ----------
@router.get("/voice/status")
def voice_status(character_id: str = "yephiel", db: Session = Depends(get_db)):
    cur = voice.current(db, character_id)
    cands = voice.candidates(db, character_id)
    by: dict[str, int] = {}
    for a in cands:
        s = (a.meta or {}).get("status", "?")
        by[s] = by.get(s, 0) + 1
    return {"voice": cur, "candidates": by, "model": "VoxCPM2 (Apache 2.0)", "cost_usd": 0,
            "requested": (vs.get_state(db, character_id, "gpu_requests") or {}).get("voice_candidates")}


class VoiceCandidatesIn(BaseModel):
    character_id: str = "yephiel"
    count: int = Field(default=8, ge=1, le=16)
    description: str = ""
    actor: str = "panel"


@router.post("/voice/candidates", status_code=202)
def voice_candidates(body: VoiceCandidatesIn, db: Session = Depends(get_db)):
    try:
        return voice.request_candidates(db, body.character_id, body.count, body.description, body.actor)
    except KNOWN as e:
        raise _http(e) from e


@router.get("/voice/candidates")
def list_voice_candidates(status: str | None = None, character_id: str = "yephiel",
                          db: Session = Depends(get_db)):
    return [{"id": a.id, "url": a.url, **(a.meta or {})} for a in voice.candidates(db, character_id, status)]


@router.post("/voice/{asset_id}/select")
def select_voice(asset_id: int, body: Actor = Actor(), db: Session = Depends(get_db)):
    try:
        return voice.select_voice(db, asset_id, body.actor)
    except KNOWN as e:
        raise _http(e) from e


@router.post("/voice/{asset_id}/reject")
def reject_voice(asset_id: int, body: Actor = Actor(), db: Session = Depends(get_db)):
    try:
        voice.reject_voice(db, asset_id, body.actor)
        return {"ok": True}
    except KNOWN as e:
        raise _http(e) from e


# ---------- Shorts ----------
class ShortIn(BaseModel):
    actor: str = "panel"
    soft: bool = False  # n8n için: hazır değilse hata yerine not döner ve bot haber verir


@router.post("/jobs/{job_id}/short", status_code=202)
def make_short(job_id: int, body: ShortIn = ShortIn(), db: Session = Depends(get_db)):
    """Senaryoyu yazar ve videoyu sıraya koyar (ücretsiz GPU + FFmpeg; toplam ~1-3 saat)."""
    job = db.get(models.ContentJob, job_id)
    if job is None:
        raise HTTPException(404, "İş bulunamadı")
    try:
        return shorts.queue_short(db, job, body.actor)
    except KNOWN as e:
        if not body.soft:
            raise _http(e) from e
        db.rollback()
        vs.event(db, job.character_id, "video_error", f"Günlük video hazırlanamadı: {e}", job_id, body.actor)
        db.commit()
        return {"queued": False, "note": str(e)}


@router.get("/shorts/status")
def shorts_status(character_id: str = "yephiel", db: Session = Depends(get_db)):
    return shorts.status(db, character_id)


@router.get("/jobs/{job_id}/plan")
def job_plan(job_id: int, db: Session = Depends(get_db)):
    p = db.get(models.VideoPlan, job_id)
    if p is None:
        raise HTTPException(404, "Bu içeriğin video planı yok")
    return {"job_id": p.job_id, "stage": p.stage, "title": p.title, "scenes": p.scenes, "info": p.info}


@router.post("/video/tick")
def video_tick(character_id: str = "yephiel"):
    return tick_once(character_id)


# ---------- içerik motoru ----------
@router.post("/plan/week", status_code=201)
def plan_week(body: Actor = Actor(), character_id: str = "yephiel", db: Session = Depends(get_db)):
    try:
        return content.plan_week(db, character_id, body.actor)
    except KNOWN as e:
        raise _http(e) from e


@router.post("/daily/{fmt}")
def daily(fmt: str, body: Actor = Actor(actor="n8n"), character_id: str = "yephiel",
          db: Session = Depends(get_db)):
    if fmt not in ("photo", "short", "carousel", "story"):
        raise HTTPException(400, "Geçersiz format")
    j = content.daily_job(db, character_id, fmt, body.actor)
    return {"id": j.id, "format": j.format, "topic": j.topic, "status": j.status}


@router.post("/text-test", status_code=202)
def text_test_start(body: Actor = Actor(), character_id: str = "yephiel", db: Session = Depends(get_db)):
    try:
        return content.start_test(db, character_id, body.actor)
    except KNOWN as e:
        raise _http(e) from e


@router.get("/text-test")
def text_test(character_id: str = "yephiel", db: Session = Depends(get_db)):
    return content.public_view(vs.get_state(db, character_id, "text_test")) or {"status": "none"}


class VoteIn(BaseModel):
    test_id: str
    index: int = Field(ge=0, le=50)
    letter: str = Field(pattern="^[A-Z]$")
    actor: str = "panel"


@router.post("/text-test/vote")
def text_test_vote(body: VoteIn, character_id: str = "yephiel", db: Session = Depends(get_db)):
    try:
        return content.vote(db, character_id, body.test_id, body.index, body.letter, body.actor)
    except (KNOWN + (IndexError,)) as e:
        raise _http(e) from e
