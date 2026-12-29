"""YEPHIEL çekirdek servisi: içerik işleri, onaylar, maliyet, panel."""
import hmac
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models
from .agents import autopilot as agents_autopilot
from .agents import routes as agents_routes
from .ai import face_gate
from .ai import text as text_ai
from .character import load_characters
from .config import settings
from .costs import month_cost
from .db import SessionLocal, create_schema, get_db
from .publish import accounts as publish_accounts
from .publish import routes as publish_routes
from .publish import service as publish_service
from .publish.http import PublishError
from .scale import routes as scale_routes
from .sponsor import product
from .sponsor import routes as sponsor_routes
from .sponsor import service as sponsors
from .video import content as video_content
from .video import hfspace, montage, shorts
from .video import routes as video_routes
from .visual import gpu
from .visual import routes as visual_routes
from .visual.service import media_root

PANEL_DIR = Path(__file__).parent / "panel"


def sync_characters() -> None:
    with SessionLocal() as db:
        for c in load_characters():
            row = db.get(models.Character, c["id"])
            if row is None:
                db.add(models.Character(id=c["id"], name=c.get("name", c["id"]), dna=c))
            else:
                row.name, row.dna = c.get("name", c["id"]), c
        db.commit()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    create_schema()
    text_ai.local_busy[0] = gpu.busy
    sync_characters()
    shorts.register()  # Faz 3 video/ses adımları aynı ücretsiz GPU sırasını kullanır
    with SessionLocal() as db:
        video_content.load_text_order(db)  # kör testte seçtiğin metin modeli sırası
    if video_routes.tick_once not in visual_routes.AFTER_TICK:
        visual_routes.AFTER_TICK.append(video_routes.tick_once)
    visual_routes.start_worker()  # ücretsiz GPU sırasını her dakika ilerletir
    if settings.autopilot_worker and agents_autopilot.watch_all not in publish_routes.AFTER_MINUTE:
        publish_routes.AFTER_MINUTE.append(agents_autopilot.watch_all)  # Faz 5: bekçi
    publish_routes.start_worker()  # Faz 4: onaylı içerikleri zamanı gelince yayınlar, istatistik toplar
    yield


app = FastAPI(title="YEPHIEL", version="0.6.0", lifespan=lifespan)


def require_token(authorization: str = Header(default="")) -> str:
    token = authorization.removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(token, settings.admin_token):
        raise HTTPException(401, "Geçersiz anahtar")
    return token


def log(db: Session, character_id: str, actor: str, action: str, job_id: int | None = None,
        detail: str = "") -> None:
    db.add(models.EventLog(character_id=character_id, job_id=job_id, actor=actor,
                           action=action, detail=detail))


# ---------- şemalar ----------
class JobIn(BaseModel):
    character_id: str = "yephiel"
    format: str = Field(default="photo", pattern="^(photo|carousel|short|story)$")
    platforms: list[str] = ["instagram"]
    topic: str = ""
    sponsor: str = Field(default="", max_length=120)
    actor: str = "panel"


class JobPatch(BaseModel):
    status: str | None = None
    script: str | None = None
    caption: str | None = None
    face_score: float | None = None
    scheduled_at: datetime | None = None
    note: str | None = None
    actor: str = "n8n"


class SponsorIn(BaseModel):
    sponsor: str = Field(default="", max_length=120)  # boş: reklam değil
    actor: str = "panel"


class Decision(BaseModel):
    actor: str = "panel"
    note: str = ""


class CostIn(BaseModel):
    character_id: str = "yephiel"
    provider: str
    usd: float = 0.0
    detail: str = ""


def job_dict(j: models.ContentJob, image_url: str | None = None, video_url: str | None = None) -> dict:
    return {
        "image_url": image_url, "video_url": video_url,
        "id": j.id, "character_id": j.character_id, "format": j.format,
        "platforms": j.platforms, "status": j.status, "topic": j.topic,
        "script": j.script, "caption": j.caption, "sponsor": j.sponsor, "face_score": j.face_score,
        "scheduled_at": j.scheduled_at.isoformat() if j.scheduled_at else None,
        "note": j.note, "created_at": j.created_at.isoformat() if j.created_at else None,
    }


def job_images(db: Session, job_ids: list[int], kind: str = "image") -> dict[int, str]:
    """Her işin en son görseli (kind="video": en son videosu)."""
    if not job_ids:
        return {}
    rows = db.execute(select(models.Asset.job_id, models.Asset.url).where(
        models.Asset.job_id.in_(job_ids), models.Asset.kind == kind).order_by(models.Asset.id)).all()
    return {jid: url for jid, url in rows}


def job_out(db: Session, j: models.ContentJob) -> dict:
    return job_dict(j, job_images(db, [j.id]).get(j.id), job_images(db, [j.id], "video").get(j.id))


def get_job(db: Session, job_id: int) -> models.ContentJob:
    job = db.get(models.ContentJob, job_id)
    if job is None:
        raise HTTPException(404, "İş bulunamadı")
    return job


# ---------- uçlar ----------
@app.get("/health")
def health():
    return {"ok": True, "text_providers": text_ai.providers(), "image_gpu": gpu.configured(),
            "face_model": face_gate.models_available(), "video_clips_hf": hfspace.configured(),
            "ffmpeg": montage.available(),
            "publish": {p: publish_accounts.configured(p) for p in publish_accounts.PROVIDERS}}


@app.get("/api/characters", dependencies=[Depends(require_token)])
def characters(db: Session = Depends(get_db)):
    rows = db.scalars(select(models.Character)).all()
    return [{"id": c.id, "name": c.name, "active": c.active, "dna": c.dna} for c in rows]


@app.get("/api/summary", dependencies=[Depends(require_token)])
def summary(character_id: str = "yephiel", db: Session = Depends(get_db)):
    counts = dict(db.execute(
        select(models.ContentJob.status, func.count()).where(
            models.ContentJob.character_id == character_id).group_by(models.ContentJob.status)
    ).all())
    spent = month_cost(db)
    return {
        "character_id": character_id,
        "counts": {s: counts.get(s, 0) for s in models.JOB_STATUSES},
        "month_cost_usd": round(spent, 2),
        "budget_usd": settings.monthly_budget_usd,
        "budget_ok": spent < settings.monthly_budget_usd,
        "text_providers": text_ai.providers(),
    }


@app.get("/api/jobs", dependencies=[Depends(require_token)])
def list_jobs(status: str | None = None, character_id: str = "yephiel",
              limit: int = Query(50, le=200), db: Session = Depends(get_db)):
    q = select(models.ContentJob).where(models.ContentJob.character_id == character_id)
    if status:
        q = q.where(models.ContentJob.status == status)
    q = q.order_by(models.ContentJob.id.desc()).limit(limit)
    jobs = db.scalars(q).all()
    ids = [j.id for j in jobs]
    imgs, vids = job_images(db, ids), job_images(db, ids, "video")
    return [job_dict(j, imgs.get(j.id), vids.get(j.id)) for j in jobs]


@app.post("/api/jobs", status_code=201, dependencies=[Depends(require_token)])
def create_job(body: JobIn, db: Session = Depends(get_db)):
    if db.get(models.Character, body.character_id) is None:
        raise HTTPException(400, "Bilinmeyen karakter")
    job = models.ContentJob(character_id=body.character_id, format=body.format,
                            platforms=body.platforms, topic=body.topic, sponsor=body.sponsor.strip())
    db.add(job)
    db.flush()
    log(db, body.character_id, body.actor, "job_created", job.id, body.topic)
    db.commit()
    return job_dict(job)


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_token)])
def read_job(job_id: int, db: Session = Depends(get_db)):
    return job_out(db, get_job(db, job_id))


@app.patch("/api/jobs/{job_id}", dependencies=[Depends(require_token)])
def patch_job(job_id: int, body: JobPatch, db: Session = Depends(get_db)):
    job = get_job(db, job_id)
    data = body.model_dump(exclude_unset=True, exclude={"actor"})
    if "status" in data and data["status"] not in models.JOB_STATUSES:
        raise HTTPException(400, "Geçersiz durum")
    for k, v in data.items():
        setattr(job, k, v)
    log(db, job.character_id, body.actor, "job_updated", job.id, ",".join(data))
    db.commit()
    return job_dict(job)


@app.post("/api/jobs/{job_id}/sponsor", dependencies=[Depends(require_token)])
def set_sponsor(job_id: int, body: SponsorIn, db: Session = Depends(get_db)):
    """İçeriği bir markanın reklamı yapar (boş marka: reklam olmaktan çıkarır). Hazır video, ibare için yeniden
    birleştirilir; metin reklam kurallarına uymuyorsa sorunlar döner."""
    job = get_job(db, job_id)
    if job.status in ("scheduled", "published"):
        raise HTTPException(409, "Yayın planındaki içerik değiştirilemez; önce /iptal")
    job.sponsor = " ".join(body.sponsor.split())
    plan = db.get(models.VideoPlan, job.id)
    remake = bool(plan and plan.stage == "done")
    if remake:
        plan.stage, job.status = "montage", "video_queued"
    elif job.status == "approved":
        job.status = "awaiting_approval"  # reklam olduğu bilinerek yeniden onaylanmalı
    db.flush()
    if plan is None:
        product.refresh(db, job)  # hazır görseldeki ürün fotoğrafı yeni markaya uyar
    log(db, job.character_id, body.actor, "sponsor_set", job.id, job.sponsor or "reklam değil")
    db.commit()
    return {**job_out(db, job), "remaking_video": remake,
            "ad_issues": sponsors.issues(db, job)}


@app.post("/api/jobs/{job_id}/draft", dependencies=[Depends(require_token)])
def draft_job(job_id: int, db: Session = Depends(get_db)):
    """Ücretsiz metin yapay zekâsıyla senaryo + açıklama yazar."""
    job = get_job(db, job_id)
    try:
        agents_autopilot.write_photo_draft(db, job)  # Faz 5: yazar + Kalite kontrol (gerekirse yeniden yazar)
    except text_ai.NoProviderError as e:
        db.rollback()
        raise HTTPException(503, f"Metin yapay zekâsı kullanılamıyor: {e}") from e
    db.commit()
    return job_dict(job)


def _decide(job_id: int, body: Decision, db: Session, new_status: str, action: str):
    job = get_job(db, job_id)
    if job.status != "awaiting_approval":
        raise HTTPException(409, f"Bu iş onay beklemiyor (durum: {job.status})")
    job.status = new_status
    if body.note:
        job.note = body.note
    log(db, job.character_id, body.actor, action, job.id, body.note)
    if new_status == "approved":  # Faz 4: onay = yayın planı (zamanı geçmişse hemen)
        try:
            publish_service.schedule(db, job, body.actor)
        except PublishError as e:
            job.note = str(e)[:500]
    db.commit()
    return job_out(db, job)


@app.post("/api/jobs/{job_id}/approve", dependencies=[Depends(require_token)])
def approve(job_id: int, body: Decision = Decision(), db: Session = Depends(get_db)):
    return _decide(job_id, body, db, "approved", "approved")


@app.post("/api/jobs/{job_id}/reject", dependencies=[Depends(require_token)])
def reject(job_id: int, body: Decision = Decision(), db: Session = Depends(get_db)):
    return _decide(job_id, body, db, "rejected", "rejected")


@app.post("/api/costs", status_code=201, dependencies=[Depends(require_token)])
def add_cost(body: CostIn, db: Session = Depends(get_db)):
    db.add(models.CostEntry(**body.model_dump()))
    db.commit()
    return {"month_cost_usd": round(month_cost(db), 2), "budget_usd": settings.monthly_budget_usd}


@app.get("/api/events", dependencies=[Depends(require_token)])
def events(character_id: str = "yephiel", limit: int = Query(30, le=200),
           db: Session = Depends(get_db)):
    q = (select(models.EventLog).where(models.EventLog.character_id == character_id)
         .order_by(models.EventLog.id.desc()).limit(limit))
    return [{"id": e.id, "job_id": e.job_id, "actor": e.actor, "action": e.action,
             "detail": e.detail, "at": e.created_at.isoformat()} for e in db.scalars(q).all()]


# ---------- telefon paneli (PWA) ----------
@app.get("/", include_in_schema=False)
def panel_index():
    return FileResponse(PANEL_DIR / "index.html")


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse(PANEL_DIR / "sw.js", media_type="application/javascript")


app.include_router(visual_routes.router, dependencies=[Depends(require_token)])
app.include_router(video_routes.router, dependencies=[Depends(require_token)])
app.include_router(publish_routes.router, dependencies=[Depends(require_token)])
app.include_router(agents_routes.router, dependencies=[Depends(require_token)])
app.include_router(scale_routes.router, dependencies=[Depends(require_token)])
app.include_router(sponsor_routes.router, dependencies=[Depends(require_token)])
app.include_router(publish_routes.public)  # platform girişi dönüşleri ve gizlilik/koşullar sayfaları

# Üretilen görseller. Dosya adları tahmin edilemez (uuid); yayın için zaten herkese açılacaklar.
app.mount("/media", StaticFiles(directory=media_root()), name="media")
app.mount("/panel", StaticFiles(directory=PANEL_DIR), name="panel")
