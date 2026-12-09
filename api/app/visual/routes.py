"""Faz 2 uçları: görsel üretimi, referans adayları, LoRA, yüz kontrolü. Hepsi ücretsiz."""
from __future__ import annotations

import logging
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..ai import face_gate
from ..config import settings
from ..db import SessionLocal, get_db
from . import kaggle, service

log = logging.getLogger("yephiel.visual")
router = APIRouter(prefix="/api")
KNOWN = service.KNOWN_ERRORS


def _http(e: Exception) -> HTTPException:
    return HTTPException(409, str(e))


# ---------- arka plan: GPU sırasını her dakika ilerlet ----------
_last_error = {"msg": ""}


def tick_once(character_id: str = "yephiel") -> dict:
    with SessionLocal() as db:
        try:
            r = service.tick(db, character_id)
            _last_error["msg"] = ""
            return r
        except Exception as e:  # sunucu çökmesin; aynı hatayı tekrar tekrar bildirme
            db.rollback()
            msg = str(e)[:500]
            log.warning("GPU sırası: %s", msg)
            if msg != _last_error["msg"]:
                _last_error["msg"] = msg
                service.event(db, character_id, "visual_error", f"GPU sırası: {msg}")
                db.commit()
            return {"state": "error", "error": msg}


AFTER_TICK: list = []  # Faz 3: video adımları (HF klipleri, montaj) GPU sırasından sonra çalışır


def start_worker() -> None:
    if not settings.gpu_worker:
        return

    def loop():
        while True:
            time.sleep(60)
            tick_once()
            for fn in AFTER_TICK:
                fn()

    threading.Thread(target=loop, name="gpu-queue", daemon=True).start()


# ---------- uçlar ----------
@router.get("/visual/status")
def visual_status(character_id: str = "yephiel", db: Session = Depends(get_db)):
    refs = db.scalars(select(models.Asset).where(
        models.Asset.character_id == character_id, models.Asset.kind == "reference")).all()
    by: dict[str, int] = {}
    for a in refs:
        s = (a.meta or {}).get("status", "?")
        by[s] = by.get(s, 0) + 1
    queued = db.scalar(select(models.ContentJob.id).where(
        models.ContentJob.character_id == character_id, models.ContentJob.status == "image_queued").limit(1))
    d = service.dna(db, character_id)
    return {
        "gpu_configured": kaggle.configured(),
        "gpu": "Kaggle (ücretsiz, haftada ~30 saat)",
        "face_model": face_gate.models_available(),
        "threshold": service.threshold(db, character_id),
        "base_references": len(service.base_reference_paths(d)),
        "candidates": by,
        "training_set": len(service.training_paths(db, character_id)),
        "training_min": service.MIN_TRAINING_IMAGES,
        "training_target": service.TARGET_TRAINING_IMAGES,
        "lora": service.get_state(db, character_id, "lora"),
        "gpu_run": service.get_state(db, character_id, "gpu_run"),
        "gpu_requests": service.get_state(db, character_id, "gpu_requests") or {},
        "images_queued": queued is not None,
        "cost_usd": 0,
    }


class Actor(BaseModel):
    actor: str = "panel"


def _job(db: Session, job_id: int) -> models.ContentJob:
    job = db.get(models.ContentJob, job_id)
    if job is None:
        raise HTTPException(404, "İş bulunamadı")
    return job


@router.post("/jobs/{job_id}/image", status_code=202)
def make_image(job_id: int, body: Actor = Actor(), db: Session = Depends(get_db)):
    """Görseli ücretsiz GPU sırasına koyar (~15-30 dk). Yüz kapısını geçen onaya düşer."""
    try:
        return service.queue_image(db, _job(db, job_id), body.actor)
    except KNOWN as e:
        raise _http(e) from e


@router.post("/jobs/{job_id}/prepare")
def prepare_for_approval(job_id: int, body: Actor = Actor(actor="n8n"), db: Session = Depends(get_db)):
    """Günlük akışın son adımı: LoRA hazırsa görseli sıraya koyar (görsel gelince onaya düşer);
    değilse metni görselsiz onaya gönderir."""
    job = _job(db, job_id)
    try:
        return service.queue_image(db, job, body.actor)
    except KNOWN as e:
        db.rollback()
        job = _job(db, job_id)
        job.status = "awaiting_approval"
        job.note = f"Görselsiz: {e}"[:500]
        service.event(db, job.character_id, "sent_without_image", str(e), job.id, body.actor)
        db.commit()
        return {"queued": False, "note": job.note}


class CountIn(BaseModel):
    character_id: str = "yephiel"
    count: int = Field(default=20, ge=1, le=40)
    actor: str = "panel"


@router.post("/references/candidates", status_code=202)
def make_candidates(body: CountIn, db: Session = Depends(get_db)):
    """Referans görsellerden yeni açı/ışıkta aday üretimini sıraya koyar (ücretsiz GPU)."""
    try:
        return service.request_candidates(db, body.character_id, body.count, body.actor)
    except KNOWN as e:
        raise _http(e) from e


def asset_dict(a: models.Asset) -> dict:
    return {"id": a.id, "url": a.url, "kind": a.kind, "job_id": a.job_id, **(a.meta or {}),
            "created_at": a.created_at.isoformat() if a.created_at else None}


@router.get("/references")
def list_references(status: str | None = None, character_id: str = "yephiel",
                    db: Session = Depends(get_db)):
    rows = db.scalars(select(models.Asset).where(
        models.Asset.character_id == character_id, models.Asset.kind == "reference")
        .order_by(models.Asset.id)).all()
    return [asset_dict(a) for a in rows if status is None or (a.meta or {}).get("status") == status]


@router.post("/references/{asset_id}/approve")
def approve_reference(asset_id: int, body: Actor = Actor(), db: Session = Depends(get_db)):
    try:
        return asset_dict(service.label_reference(db, asset_id, True, body.actor))
    except KNOWN as e:
        raise _http(e) from e


@router.post("/references/{asset_id}/reject")
def reject_reference(asset_id: int, body: Actor = Actor(), db: Session = Depends(get_db)):
    try:
        return asset_dict(service.label_reference(db, asset_id, False, body.actor))
    except KNOWN as e:
        raise _http(e) from e


class TrainIn(BaseModel):
    character_id: str = "yephiel"
    steps: int = Field(default=1500, ge=100, le=4000)
    force: bool = False
    actor: str = "panel"


@router.post("/lora/train", status_code=202)
def train_lora(body: TrainIn, db: Session = Depends(get_db)):
    try:
        return service.request_training(db, body.character_id, body.steps, body.force, body.actor)
    except KNOWN as e:
        raise _http(e) from e


@router.post("/gpu/tick")
def gpu_tick(character_id: str = "yephiel"):
    """GPU sırasını hemen ilerletir (normalde sunucu her dakika kendisi yapar)."""
    return tick_once(character_id)


@router.post("/face/score")
async def face_score(request: Request, character_id: str = "yephiel", db: Session = Depends(get_db)):
    """Gövdedeki görseli (jpeg/png bayt) referanslarla karşılaştırır. Para harcamaz."""
    data = await request.body()
    if not data:
        raise HTTPException(400, "Görsel yok")
    try:
        fr = service.score_image(db, character_id, data)
    except service.VisualError as e:
        raise _http(e) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    t = service.threshold(db, character_id)
    return {"score": fr.score, "faces": fr.faces, "threshold": t, "passes": face_gate.passes(fr.score, t)}


@router.post("/face/calibrate")
def face_calibrate(character_id: str = "yephiel", apply: bool = False, db: Session = Depends(get_db)):
    return service.calibrate(db, character_id, apply)


class TestBatchIn(BaseModel):
    character_id: str = "yephiel"
    count: int = Field(default=20, ge=1, le=40)


@router.post("/test-batch", status_code=202)
def test_batch(body: TestBatchIn, db: Session = Depends(get_db)):
    """Faz 2 kapanış testi: 20 farklı sahnede görsel üretir, hepsi onayına gelir."""
    try:
        ids = service.create_test_batch(db, body.character_id, body.count)
    except KNOWN as e:
        raise _http(e) from e
    return {"queued": True, "job_ids": ids}


@router.get("/test-batch/report")
def test_batch_report(character_id: str = "yephiel", db: Session = Depends(get_db)):
    return service.test_report(db, character_id)
