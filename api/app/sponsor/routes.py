"""Sponsor kartı uçları (panel ve bot kullanır)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..db import get_db
from . import product, service

router = APIRouter(prefix="/api/sponsors")


class ClaimsIn(BaseModel):
    character_id: str = "yephiel"
    sponsor: str = Field(max_length=120)
    claims: str = Field(default="", max_length=6000)  # virgül ya da satırla ayrılmış; boş: hepsini siler
    actor: str = "panel"


@router.get("")
def sponsors(character_id: str = "yephiel", db: Session = Depends(get_db)):
    rows = db.scalars(select(models.Sponsor).where(models.Sponsor.character_id == character_id)
                      .order_by(models.Sponsor.name_key)).all()
    return [service.as_dict(db, s) for s in rows]


@router.post("/claims")
def set_claims(body: ClaimsIn, db: Session = Depends(get_db)):
    try:
        s = service.set_claims(db, body.character_id, body.sponsor, service.split_claims(body.claims), body.actor)
    except service.SponsorError as e:
        raise HTTPException(409, str(e)) from e
    return service.as_dict(db, s)


@router.post("/photos", status_code=201)
async def add_photo(request: Request, sponsor: str, label: str = "", character_id: str = "yephiel",
                    actor: str = "panel", db: Session = Depends(get_db)):
    """Gövde: ürün fotoğrafının kendisi (jpeg/png bayt)."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > product.MAX_BYTES:
            raise HTTPException(413, "Fotoğraf 20 MB'tan büyük olamaz")
    try:
        s = product.add(db, character_id, sponsor, bytes(body), label, actor)
    except service.SponsorError as e:
        db.rollback()
        raise HTTPException(409, str(e)) from e
    return service.as_dict(db, s)


@router.delete("/photos/{photo_id}")
def delete_photo(photo_id: int, character_id: str = "yephiel", actor: str = "panel", db: Session = Depends(get_db)):
    try:
        s = product.remove(db, character_id, photo_id, actor)
    except service.SponsorError as e:
        raise HTTPException(404, str(e)) from e
    return service.as_dict(db, s)
