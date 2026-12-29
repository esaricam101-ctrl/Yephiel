"""Reklamda sponsorun GERÇEK ürün fotoğrafı.

Karakter yapay zekâdır, ürün değildir: ürünü hiçbir görsel modeli çizmez. Model yalnızca karakteri üretir (eller boş),
sponsorun gönderdiği fotoğraf sonradan olduğu gibi yerleştirilir; ürünün şekli, rengi ve etiketi değişmez.

- Fotoğraf paylaşımı: ürün fotoğrafı, görselin alt köşesine çerçeveli olarak konur. Yüz kontrolü yerleştirilmiş görselde
  yeniden yapılır; fotoğraf yüzü kapatıyorsa öteki köşe denenir.
- Video: ortadaki bir sahnede ürün fotoğrafı tam ekran gösterilir.
- Sponsorun fotoğrafı yoksa reklamda ürün hiç gösterilmez.
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageCms, ImageDraw, ImageOps, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..visual import service as vs
from . import service

MAX_BYTES = 20_000_000
MAX_PIXELS = 60_000_000
MIN_SIDE = 600        # uzun kenar; daha küçüğü videoda bulanık görünür
MAX_SIDE = 2000
MAX_PHOTOS = 12
CARD_WIDTH, CARD_HEIGHT, MARGIN = 0.40, 0.42, 0.035   # görselin oranı olarak
SCENE_SIZE = (1080, 1920)
SCENE_BOX = (100, 290, 980, 1130)                       # alttaki altyazı ve üstteki ibarelerle çakışmaz
BACKGROUND = (244, 239, 230)


# ---------- fotoğraflar ----------
def clean(data: bytes) -> bytes:
    """Fotoğrafı doğrular, yönünü ve renk profilini düzeltir; konum gibi gizli bilgileri siler."""
    if not data or len(data) > MAX_BYTES:
        raise service.SponsorError("Fotoğraf yok ya da 20 MB'tan büyük")
    try:
        im = Image.open(io.BytesIO(data))
        if im.width * im.height > MAX_PIXELS:
            raise service.SponsorError("Fotoğraf çok büyük")
        profile = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "PA", "P"):  # saydam zemin beyaz olur
            im = im.convert("RGBA")
            im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im).convert("RGB")
        if profile and im.mode in ("RGB", "CMYK", "L"):  # telefon renkleri (Display P3) sRGB'ye çevrilir
            try:
                im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                               ImageCms.createProfile("sRGB"), outputMode="RGB")
            except ImageCms.PyCMSError:
                pass
        im = im.convert("RGB")
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as e:
        raise service.SponsorError("Fotoğraf okunamadı; JPG ya da PNG gönder") from e
    if max(im.size) < MIN_SIDE:
        raise service.SponsorError(f"Fotoğraf çok küçük ({im.width}x{im.height}); uzun kenarı en az {MIN_SIDE} piksel olmalı")
    im.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    return _jpeg(im)


def _jpeg(im: Image.Image) -> bytes:
    out = io.BytesIO()
    im.save(out, "JPEG", quality=95, subsampling=0)
    return out.getvalue()


def add(db: Session, cid: str, name: str, data: bytes, label: str, actor: str) -> models.Sponsor:
    """Fotoğrafı markanın kartına ekler; kart yoksa açar."""
    data = clean(data)
    s = service.get_or_create(db, cid, name)
    if len(service.photos(db, s)) >= MAX_PHOTOS:
        raise service.SponsorError(f"Bir markada en fazla {MAX_PHOTOS} ürün fotoğrafı olur; önce birini sil")
    p = models.SponsorPhoto(character_id=cid, sponsor_id=s.id, label=" ".join((label or "").split())[:80],
                            url=vs.save_media(cid, "products", data))
    db.add(p)
    vs.event(db, cid, "sponsor_photo_added", s.name + (f" · {p.label}" if p.label else ""), actor=actor)
    db.commit()
    return s


def remove(db: Session, cid: str, photo_id: int, actor: str) -> models.Sponsor:
    """Fotoğrafı siler. Daha önce hazırlanmış içeriklerdeki kopyası değişmez."""
    p = db.get(models.SponsorPhoto, photo_id)
    if p is None or p.character_id != cid:
        raise service.SponsorError("Fotoğraf bulunamadı")
    s, path = db.get(models.Sponsor, p.sponsor_id), vs.media_path(p.url)
    db.delete(p)
    vs.event(db, cid, "sponsor_photo_removed", s.name + (f" · {p.label}" if p.label else ""), actor=actor)
    db.commit()
    path.unlink(missing_ok=True)
    return s


def _choose(db: Session, job: models.ContentJob) -> tuple[models.SponsorPhoto | None, bool]:
    """(fotoğraf, emin miyiz). İçerikte adı geçen ürünün fotoğrafı seçilir; geçen yoksa ilk fotoğraf."""
    s = service.find(db, job.character_id, job.sponsor)
    rows = [p for p in service.photos(db, s) if vs.media_path(p.url).exists()] if s else []
    if not rows:
        return None, False
    text = service.fold(f"{job.topic}\n{job.script}\n{job.caption}")
    named = [p for p in rows if p.label and service.fold(p.label) in text]
    if named:
        return max(named, key=lambda p: len(p.label)), True
    return rows[0], len(rows) == 1


def pick(db: Session, job: models.ContentJob) -> models.SponsorPhoto | None:
    return _choose(db, job)[0]


def set_note(db: Session, job: models.ContentJob, problem: str = "") -> None:
    """Onay notundaki 📦 satırını yeniler: ürün gösterilmiyorsa ya da hangi ürün olduğu kesin değilse uyarır."""
    text = problem
    if job.sponsor and not problem:
        p, sure = _choose(db, job)
        if p is None:
            text = f"{job.sponsor} için ürün fotoğrafı yok; reklamda ürün gösterilmiyor"
        elif not sure:
            text = (f"İçerikte ürün adı bulunamadı, \"{p.label or 'adsız'}\" fotoğrafı kullanıldı; "
                    "doğru ürün olduğunu kontrol et")
    rest = [x for x in (job.note or "").split(" · ") if x and not x.startswith("📦")]
    job.note = " · ".join(([f"📦 {text}"] if text else []) + rest)[:500]


def meta(job: models.ContentJob, p: models.SponsorPhoto) -> dict:
    return {"url": p.url, "label": p.label, "sponsor": service.key(job.sponsor)}


def wrong_brand(job: models.ContentJob, asset: models.Asset) -> bool:
    """Görselde başka bir markanın ürünü mü duruyor?"""
    shown = (asset.meta or {}).get("product")
    return bool(shown) and shown.get("sponsor") != service.key(job.sponsor)


# ---------- fotoğraf paylaşımı ----------
def _card(im: Image.Image, width: int, height: int) -> Image.Image:
    """Beyaz çerçeveli ürün fotoğrafı. Kırpılmaz, oranı değişmez."""
    pad = max(6, width // 40)
    im = ImageOps.contain(im, (width - 2 * pad, height - 2 * pad), Image.Resampling.LANCZOS)
    card = Image.new("RGB", (im.width + 2 * pad, im.height + 2 * pad), "white")
    card.paste(im, (pad, pad))
    ImageDraw.Draw(card).rectangle((0, 0, card.width - 1, card.height - 1), outline=(214, 208, 198))
    return card


def _compose(base: bytes, photo: Path, right: bool) -> bytes:
    im = Image.open(io.BytesIO(base)).convert("RGB")
    with Image.open(photo) as src:
        card = _card(src.convert("RGB"), int(im.width * CARD_WIDTH), int(im.height * CARD_HEIGHT))
    m = int(im.width * MARGIN)
    im.paste(card, (im.width - card.width - m if right else m, im.height - card.height - m))
    return _jpeg(im)


def place(db: Session, cid: str, base: bytes, p: models.SponsorPhoto) -> tuple[bytes, float] | None:
    """Ürünü yüzü kapatmayan köşeye koyar: (görsel, yüz skoru). İki köşede de yüz bozuluyorsa None."""
    minimum = vs.threshold(db, cid)
    for right in (True, False):
        data = _compose(base, vs.media_path(p.url), right)
        score = vs.score_image(db, cid, data).score
        if vs.face_gate.passes(score, minimum):
            return data, score
    return None


def refresh(db: Session, job: models.ContentJob) -> None:
    """Hazır görselin sponsoru değişince ürün fotoğrafını koyar, değiştirir ya da kaldırır; notu yeniler."""
    a = db.scalar(select(models.Asset).where(models.Asset.job_id == job.id, models.Asset.kind == "image")
                  .order_by(models.Asset.id.desc()).limit(1))
    if a is None:
        set_note(db, job)
        return
    p, old = pick(db, job), dict(a.meta or {})
    shown, base = old.pop("product", None), old.pop("base", a.url)
    base_score = old.pop("base_score", old.get("face_score"))
    if (shown or {}).get("url") == (p.url if p else None) and not wrong_brand(job, a):
        set_note(db, job)
        return
    problem = ""
    if p is not None:
        try:
            done = place(db, job.character_id, vs.media_path(base).read_bytes(), p)
            problem = "" if done else "Ürün fotoğrafı yüzü kapattığı için eklenmedi; görseli yeniden üret"
        except (vs.VisualError, OSError):
            done, problem = None, "Ürün fotoğrafı görsele eklenemedi; görseli yeniden üret"
        if done:
            _image(db, job, vs.save_media(job.character_id, "images", done[0]),
                   {**old, "face_score": done[1], "base": base, "base_score": base_score, "product": meta(job, p)})
            set_note(db, job)
            return
    if shown:  # eski ürün kalkar, görselin ürünsüz hâline dönülür
        _image(db, job, base, {**old, "face_score": base_score})
    set_note(db, job, problem)


def _image(db: Session, job: models.ContentJob, url: str, m: dict) -> None:
    db.add(models.Asset(character_id=job.character_id, job_id=job.id, kind="image", url=url, meta=m))
    job.face_score = m.get("face_score")


# ---------- video ----------
def scene_image(p: models.SponsorPhoto) -> bytes:
    """Ürün sahnesi: fotoğraf sade zeminde, dikey videoda kırpılmadan."""
    im = Image.new("RGB", SCENE_SIZE, BACKGROUND)
    x0, y0, x1, y1 = SCENE_BOX
    with Image.open(vs.media_path(p.url)) as src:
        card = _card(src.convert("RGB"), x1 - x0, y1 - y0)
    im.paste(card, (x0 + (x1 - x0 - card.width) // 2, y0 + (y1 - y0 - card.height) // 2))
    return _jpeg(im)


def scene_index(job: models.ContentJob, p: models.SponsorPhoto, scenes: list[dict]) -> int:
    """Ürünün gösterileceği sahne: ilk ve son hariç, önce ürünü anlatan, sonra klibi olmayan, sonra ortadaki."""
    names = [service.fold(n) for n in (p.label, job.sponsor) if n]
    mid = len(scenes) // 2
    return min(range(1, len(scenes) - 1), key=lambda i: (
        not any(n in service.fold(scenes[i]["say"]) for n in names), bool(scenes[i].get("clip")), abs(i - mid)))
