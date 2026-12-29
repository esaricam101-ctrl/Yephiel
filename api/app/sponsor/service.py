"""Sponsor kartı: markanın gerçek ürün fotoğrafları ve kanıtını gördüğün etki iddiaları.

Kart, içerikteki marka adıyla (ContentJob.sponsor) eşleşir; büyük/küçük harf ve fazla boşluk önemli değildir. Kart
yoksa da reklam kuralları (agents/ads.py) geçerlidir, yalnızca ürün gösterilmez.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..agents import ads
from ..visual import service as vs

MAX_CLAIMS = 30
_FOLD = str.maketrans("çğıöşüâ", "cgiosua")


class SponsorError(vs.VisualError):
    pass


def key(name: str) -> str:
    return " ".join(ads.lower(name).split())


def fold(text: str) -> str:
    return key(text).translate(_FOLD)


def find(db: Session, cid: str, name: str) -> models.Sponsor | None:
    if not (name or "").strip():
        return None
    return db.scalar(select(models.Sponsor).where(models.Sponsor.character_id == cid,
                                                  models.Sponsor.name_key == key(name)))


def get_or_create(db: Session, cid: str, name: str) -> models.Sponsor:
    name = " ".join((name or "").split())
    if not name or len(name) > 120:
        raise SponsorError("Marka adı gerekli (en fazla 120 karakter)")
    if db.get(models.Character, cid) is None:
        raise SponsorError("Bilinmeyen karakter")
    s = find(db, cid, name)
    if s is None:
        s = models.Sponsor(character_id=cid, name=name, name_key=key(name), proven_claims=[])
        db.add(s)
        db.flush()
    return s


def photos(db: Session, s: models.Sponsor) -> list[models.SponsorPhoto]:
    return list(db.scalars(select(models.SponsorPhoto).where(models.SponsorPhoto.sponsor_id == s.id)
                           .order_by(models.SponsorPhoto.id)))


def proven(db: Session, job: models.ContentJob) -> list[str]:
    s = find(db, job.character_id, job.sponsor)
    return list(s.proven_claims) if s else []


def set_claims(db: Session, cid: str, name: str, claims: list[str], actor: str) -> models.Sponsor:
    """Kanıtını gördüğün ifadelerin tam listesi (öncekinin yerine geçer)."""
    clean = list(dict.fromkeys(c for c in (" ".join(str(x).split())[:200] for x in claims) if c))[:MAX_CLAIMS]
    for c in clean:
        if ads.hits(ads.BEFORE_AFTER, c):
            raise SponsorError("Önce/sonra karşılaştırması kanıtla da yayınlanmaz")
        if not ads.claims(c):  # "kırışıklık" gibi tek kelime kaydedilirse bütün iddialar serbest kalırdı
            raise SponsorError(f"\"{c}\" tek başına bir etki iddiası değil; reklamda geçecek ifadeyi tam yaz "
                               "(ör. dermatolojik olarak test edilmiştir)")
    s = get_or_create(db, cid, name)
    s.proven_claims = clean
    vs.event(db, cid, "sponsor_claims_set", f"{s.name}: {', '.join(clean) or 'boş'}", actor=actor)
    db.commit()
    return s


def as_dict(db: Session, s: models.Sponsor) -> dict:
    return {"id": s.id, "name": s.name, "proven_claims": s.proven_claims,
            "photos": [{"id": p.id, "label": p.label, "url": p.url} for p in photos(db, s)]}


def split_claims(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"[,\n]", text or "") if x.strip()]


# ---------- reklam denetimi ----------
def published_text(db: Session, job: models.ContentJob) -> str:
    """Yayında görünecek ya da duyulacak bütün metin (açıklama boşsa konu, videoda başlık da yayınlanır)."""
    plan = db.get(models.VideoPlan, job.id)
    parts = [job.script, job.caption or job.topic]
    if plan is not None:
        parts.append(plan.title or job.topic)
    return "\n".join(p for p in parts if p)


def issues(db: Session, job: models.ContentJob) -> list[str]:
    return ads.issues(job.sponsor, published_text(db, job), proven(db, job)) if job.sponsor else []


def prompt_rules(db: Session, job: models.ContentJob) -> str:
    return ads.prompt_rules(job.sponsor, proven(db, job))
