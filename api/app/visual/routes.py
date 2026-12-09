"""Faz 2 uçları: görsel üretimi, referans adayları, LoRA, yüz kontrolü."""
from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import costs, models
from ..ai import face_gate
from ..config import settings
from ..db import SessionLocal, get_db
from . import fal, service

log = logging.getLogger("yephiel.visual")
router = APIRouter(prefix="/api")


def _run(fn, *args):
    """Arka plan işi: kendi veritabanı oturumuyla çalışır, hatayı geçmişe yazar
    (Telegram botu geçmişteki hataları sana iletir)."""
    with SessionLocal() as db:
        try:
            fn(db, *args)
        except (service.VisualError, costs.BudgetExceeded, fal.FalNotConfigured) as e:
            db.rollback()
            service.event(db, "yephiel", "visual_error", str(e))
            db.commit()
        except Exception as e:  # beklenmeyen hata
            log.exception("arka plan işi çöktü")
            db.rollback()
            service.event(db, "yephiel", "visual_error", f"Beklenmeyen hata: {e}"[:500])
            db.commit()


def _http(e: Exception) -> HTTPException:
    if isinstance(e, costs.BudgetExceeded):
        return HTTPException(402, str(e))
    return HTTPException(409, str(e))


KNOWN = (service.VisualError, costs.BudgetExceeded, fal.FalNotConfigured)


@router.get("/visual/status")
def visual_status(character_id: str = "yephiel", db: Session = Depends(get_db)):
    refs = db.scalars(select(models.Asset).where(
        models.Asset.character_id == character_id, models.Asset.kind == "reference")).all()
    by = {}
    for a in refs:
        s = (a.meta or {}).get("status", "?")
        by[s] = by.get(s, 0) + 1
    d = service.dna(db, character_id)
    return {
        "fal_configured": fal.configured(),
        "face_model": face_gate.models_available(),
        "preset": settings.image_preset,
        "usd_per_image": fal.preset().usd_per_image,
        "threshold": service.threshold(db, character_id),
        "base_references": len(service.base_reference_paths(d)),
        "candidates": by,
        "training_set": len(service.training_paths(db, character_id)),
        "training_min": service.MIN_TRAINING_IMAGES,
        "training_target": service.TARGET_TRAINING_IMAGES,
        "lora": service.get_state(db, character_id, "lora"),
        "lora_training": service.get_state(db, character_id, "lora_training"),
        "month_cost_usd": round(costs.month_cost(db), 2),
        "budget_usd": settings.monthly_budget_usd,
    }


class Actor(BaseModel):
    actor: str = "panel"


@router.post("/jobs/{job_id}/image")
def make_image(job_id: int, body: Actor = Actor(), db: Session = Depends(get_db)):
    """Görsel üretir (en fazla 3 deneme, ~10-60 sn). Geçen görsel onaya düşer."""
    job = db.get(models.ContentJob, job_id)
    if job is None:
        raise HTTPException(404, "İş bulunamadı")
    try:
        return service.generate_for_job(db, job, body.actor)
    except KNOWN as e:
        raise _http(e) from e


@router.post("/jobs/{job_id}/prepare")
def prepare_for_approval(job_id: int, body: Actor = Actor(actor="n8n"), db: Session = Depends(get_db)):
    """Günlük akışın son adımı: görsel üretilebiliyorsa üretir (yüz kapısıyla) ve onaya
    gönderir; LoRA/anahtar henüz yoksa veya bütçe dolduysa metni görselsiz onaya gönderir.
    Yüz 3 denemede tutmazsa iş onaya GİTMEZ ("failed"), bot sana haber verir."""
    job = db.get(models.ContentJob, job_id)
    if job is None:
        raise HTTPException(404, "İş bulunamadı")
    try:
        return service.generate_for_job(db, job, body.actor)
    except KNOWN as e:
        db.rollback()
        job = db.get(models.ContentJob, job_id)
        job.status = "awaiting_approval"
        job.note = f"Görselsiz: {e}"[:500]
        service.event(db, job.character_id, "sent_without_image", str(e), job.id, body.actor)
        if isinstance(e, costs.BudgetExceeded):
            service.event(db, job.character_id, "visual_error", str(e), job.id)
        db.commit()
        return {"ok": True, "image_url": None, "note": job.note}


class CountIn(BaseModel):
    character_id: str = "yephiel"
    count: int = Field(default=12, ge=1, le=40)


@router.post("/references/candidates", status_code=202)
def make_candidates(body: CountIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """Referans görsellerden yeni açı/ışıkta aday üretir (arka planda, ~0,04 $/aday)."""
    try:
        costs.ensure_budget(db, body.count * fal.EDIT_USD)
        if not fal.configured():
            raise fal.FalNotConfigured("FAL_KEY girilmemiş")
        if not face_gate.models_available():
            raise service.VisualError("Yüz kontrol modeli kurulu değil")
    except KNOWN as e:
        raise _http(e) from e
    bg.add_task(_run, service.generate_candidates, body.character_id, body.count)
    return {"started": True, "count": body.count, "est_usd": round(body.count * fal.EDIT_USD, 2)}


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
    steps: int = Field(default=1000, ge=100, le=4000)
    force: bool = False


@router.post("/lora/train", status_code=202)
def train_lora(body: TrainIn, db: Session = Depends(get_db)):
    try:
        return service.start_training(db, body.character_id, body.steps, body.force)
    except KNOWN as e:
        raise _http(e) from e


@router.post("/lora/check")
def lora_check(character_id: str = "yephiel", db: Session = Depends(get_db)):
    return service.check_training(db, character_id)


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


def _test_batch(db: Session, ids: list[int]) -> None:
    for jid in ids:  # bütçe veya ayar hatası olursa durur ve geçmişe yazılır
        service.generate_for_job(db, db.get(models.ContentJob, jid))


@router.post("/test-batch", status_code=202)
def test_batch(body: TestBatchIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """Faz 2 kapanış testi: 20 farklı sahnede görsel üretir, hepsi onayına gelir."""
    p = fal.preset()
    try:
        service.require_lora(db, body.character_id)
        costs.ensure_budget(db, body.count * p.usd_per_image * settings.max_image_attempts)
    except KNOWN as e:
        raise _http(e) from e
    ids = service.create_test_batch(db, body.character_id, body.count)
    bg.add_task(_run, _test_batch, ids)
    return {"started": True, "job_ids": ids,
            "est_usd_max": round(body.count * p.usd_per_image * settings.max_image_attempts, 2)}


@router.get("/test-batch/report")
def test_batch_report(character_id: str = "yephiel", db: Session = Depends(get_db)):
    return service.test_report(db, character_id)
