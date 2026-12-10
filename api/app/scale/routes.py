"""Faz 6 uçları: karakterler, yedek/taşıma, gelir."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..visual import service as vs
from . import backup, characters, revenue

router = APIRouter(prefix="/api")
MAX_UPLOAD = 2 * 1024 ** 3  # 2 GB


def _err(e: Exception) -> HTTPException:
    return HTTPException(409, str(e))


# ---------- karakterler ----------
class CharacterIn(BaseModel):
    id: str
    name: str = ""
    description: str = ""
    actor: str = "panel"


class ActiveIn(BaseModel):
    active: bool
    actor: str = "panel"


class DnaPatch(BaseModel):
    changes: dict
    actor: str = "panel"


@router.get("/characters/overview")
def characters_overview(db: Session = Depends(get_db)):
    return characters.overview(db)


@router.post("/characters", status_code=201)
def character_create(body: CharacterIn, db: Session = Depends(get_db)):
    try:
        return characters.create(db, body.id, body.name, body.description, body.actor)
    except vs.VisualError as e:
        raise _err(e) from e


@router.post("/characters/{cid}/active")
def character_active(cid: str, body: ActiveIn, db: Session = Depends(get_db)):
    try:
        c = characters.set_active(db, cid, body.active, body.actor)
    except vs.VisualError as e:
        raise _err(e) from e
    return {"id": c.id, "active": c.active}


@router.patch("/characters/{cid}/dna")
def character_dna(cid: str, body: DnaPatch, db: Session = Depends(get_db)):
    try:
        return characters.update_dna(db, cid, body.changes, body.actor)
    except vs.VisualError as e:
        raise _err(e) from e


@router.post("/characters/{cid}/references", status_code=201)
async def character_reference(cid: str, request: Request, actor: str = "panel", db: Session = Depends(get_db)):
    """Gövde: görselin kendisi (jpeg/png bayt)."""
    data = await request.body()
    try:
        return characters.add_reference(db, cid, data, actor)
    except vs.VisualError as e:
        raise _err(e) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


# ---------- yedek / taşıma ----------
@router.get("/export")
def export(character_id: str = "yephiel", media: bool = False, db: Session = Depends(get_db)):
    try:
        path = backup.build_archive(db, character_id, media)
    except vs.VisualError as e:
        raise _err(e) from e
    return FileResponse(path, media_type="application/gzip", filename=path.name)


@router.post("/import")
async def import_(request: Request, overwrite: bool = False, actor: str = "panel", db: Session = Depends(get_db)):
    """Gövde: /api/export ile alınmış .tar.gz paketi."""
    data = await request.body()
    if not data or len(data) > MAX_UPLOAD:
        raise HTTPException(400, "Paket yok ya da çok büyük")
    try:
        return backup.import_archive(db, data, overwrite, actor)
    except vs.VisualError as e:
        db.rollback()
        raise _err(e) from e


# ---------- gelir ----------
class RevenueIn(BaseModel):
    amount: float = Field(gt=0)
    currency: str = "TRY"
    source: str = "diger"
    note: str = ""
    job_id: int | None = None
    received_at: datetime | None = None
    actor: str = "panel"


class RevenueText(BaseModel):
    text: str
    actor: str = "telegram"


@router.get("/revenue")
def revenue_view(character_id: str = "yephiel", all_characters: bool = False, db: Session = Depends(get_db)):
    s = revenue.summary(db, None if all_characters else character_id)
    return {**s, "text": revenue.text(s), "sources": revenue.SOURCES}


@router.post("/revenue", status_code=201)
def revenue_add(body: RevenueIn, character_id: str = "yephiel", db: Session = Depends(get_db)):
    try:
        r = revenue.add(db, character_id, body.amount, body.currency, body.source, body.note, body.job_id,
                        body.received_at, body.actor)
    except vs.VisualError as e:
        raise _err(e) from e
    return revenue.row(r)


@router.post("/revenue/text", status_code=201)
def revenue_add_text(body: RevenueText, character_id: str = "yephiel", db: Session = Depends(get_db)):
    """Telegram'dan serbest yazı: '1500 TL sponsor Kahve markası'."""
    try:
        p = revenue.parse(body.text)
        r = revenue.add(db, character_id, actor=body.actor, **p)
    except vs.VisualError as e:
        raise _err(e) from e
    return revenue.row(r)


@router.delete("/revenue/{rid}")
def revenue_delete(rid: int, db: Session = Depends(get_db)):
    try:
        revenue.remove(db, rid, "panel")
    except vs.VisualError as e:
        raise _err(e) from e
    return {"deleted": rid}
