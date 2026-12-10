"""Faz 5 uçları: oto pilot, strateji, trend, öğrenme, kalite kontrol."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import models
from ..ai import text as text_ai
from ..character import active_ids
from ..db import get_db
from ..visual import service as vs
from . import autopilot, learning, quality, strategy, trend

router = APIRouter(prefix="/api")


class RunIn(BaseModel):
    actor: str = "n8n"
    force: bool = False
    character_id: str | None = None  # boş: tüm aktif karakterler


class Actor(BaseModel):
    actor: str = "panel"


class ToggleIn(BaseModel):
    on: bool
    actor: str = "panel"


class TrendIn(BaseModel):
    text: str
    actor: str = "panel"


def _ids(body: RunIn) -> list[str]:
    return [body.character_id] if body.character_id else active_ids()


def _known(e: Exception) -> HTTPException:
    return HTTPException(409, str(e))


@router.get("/autopilot")
def autopilot_status(character_id: str = "yephiel", db: Session = Depends(get_db)):
    return autopilot.status(db, character_id)


@router.post("/autopilot/toggle")
def autopilot_toggle(body: ToggleIn, character_id: str = "yephiel", db: Session = Depends(get_db)):
    return autopilot.set_enabled(db, character_id, body.on, body.actor)


@router.post("/autopilot/daily/{fmt}")
def autopilot_daily(fmt: str, body: RunIn = RunIn(), db: Session = Depends(get_db)):
    """n8n her gün çağırır: bugünün fotoğrafı (photo) veya videosu (short), tüm aktif karakterler için."""
    if fmt not in ("photo", "short"):
        raise HTTPException(400, "Geçersiz format")
    return [autopilot.daily(db, cid, fmt, body.actor, body.force) for cid in _ids(body)]


@router.post("/autopilot/weekly")
def autopilot_weekly(body: RunIn = RunIn(), db: Session = Depends(get_db)):
    """n8n her pazar çağırır: istatistik -> rapor -> öğrenme -> trend -> strateji -> haftalık plan."""
    return [autopilot.weekly(db, cid, body.actor, body.force) for cid in _ids(body)]


@router.post("/autopilot/watchdog")
def autopilot_watchdog(body: RunIn = RunIn(actor="panel"), db: Session = Depends(get_db)):
    return [autopilot.watchdog(db, cid) for cid in _ids(body)]


@router.post("/learning/run")
def learning_run(body: Actor = Actor(), character_id: str = "yephiel", db: Session = Depends(get_db)):
    learned = learning.learn(db, character_id, body.actor)
    return {**learned, "text": learning.summary_text(learned)}


@router.get("/strategy")
def strategy_view(character_id: str = "yephiel", db: Session = Depends(get_db)):
    return {"strategy": vs.get_state(db, character_id, "strategy"),
            "learned_text": learning.summary_text(vs.get_state(db, character_id, "learned"))}


@router.post("/strategy")
def strategy_run(body: Actor = Actor(), character_id: str = "yephiel", db: Session = Depends(get_db)):
    return strategy.weekly(db, character_id, body.actor)


@router.get("/trends")
def trends_view(character_id: str = "yephiel", db: Session = Depends(get_db)):
    return {"selected": vs.get_state(db, character_id, "trends"), "manual": trend.manual(db, character_id)}


@router.post("/trends", status_code=201)
def trends_add(body: TrendIn, character_id: str = "yephiel", db: Session = Depends(get_db)):
    try:
        return {"manual": trend.add_manual(db, character_id, body.text, body.actor)}
    except vs.VisualError as e:
        raise _known(e) from e


@router.delete("/trends")
def trends_clear(character_id: str = "yephiel", db: Session = Depends(get_db)):
    trend.clear_manual(db, character_id, "panel")
    return {"manual": []}


@router.post("/trends/refresh")
def trends_refresh(body: Actor = Actor(), character_id: str = "yephiel", db: Session = Depends(get_db)):
    return trend.refresh(db, character_id, body.actor)


@router.get("/quality/{job_id}")
def quality_view(job_id: int, db: Session = Depends(get_db)):
    return {"last": quality.last_for(db, job_id)}


@router.post("/jobs/{job_id}/review")
def quality_run(job_id: int, db: Session = Depends(get_db)):
    """Mevcut metni (yeniden yazmadan) Kalite kontrolden geçirir."""
    job = db.get(models.ContentJob, job_id)
    if job is None:
        raise HTTPException(404, "İş bulunamadı")
    v = quality.review(db, job, job.script, job.caption)
    db.commit()
    return {"ok": v.ok, "score": v.score, "issues": v.issues, "provider": v.provider,
            "text_ai": bool(text_ai.providers())}
