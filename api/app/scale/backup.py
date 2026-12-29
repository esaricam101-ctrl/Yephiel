"""Yedek ve taşıma paketi.

İki seviye:
  1) Karakter paketi (bu dosya): bir karakterin tüm verisi (içerikler, planlar, istatistikler, öğrenilenler,
     strateji, gelirler, olay geçmişi) + istenirse dosyaları (görseller, videolar, LoRA, ses kimliği) tek bir
     .tar.gz içinde. Başka bir YEPHIEL sunucusuna /api/import ile yüklenir; numaralar çakışmasın diye yeniden
     numaralandırılır. Platform hesapları/anahtarları pakete GİRMEZ (güvenlik): yeni sunucuda /baglan ile 1 dakikada
     yeniden bağlanır.
       - Telegram: her pazar 22:00 veri yedeği (dosyasız, küçük) sana belge olarak gelir; /yedek ile istediğinde.
       - Panel > Pilot > "Tam paketi indir": dosyalar dahil.
  2) Tüm sunucu (scripts/yedekle.sh + scripts/geri-yukle.sh): veritabanının tamamı (anahtarlar dahil) + tüm
     dosyalar. Sunucu taşırken bu kullanılır.
"""
from __future__ import annotations

import io
import json
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import DateTime, select
from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from ..visual import service as vs

VERSION = 1
# (model, karakter sütunu) — sıra önemli: önce içerikler, sonra onlara bağlı kayıtlar
TABLES = [models.ContentJob, models.Asset, models.VideoPlan, models.Post, models.Metric, models.CostEntry,
          models.EventLog, models.CharacterState, models.QualityReview, models.Revenue, models.Sponsor,
          models.SponsorPhoto]
SKIP_STATE = {"gpu_run"}  # o anki GPU işi yeni sunucuda anlamsız
EVENT_LIMIT = 5000


def _ser(obj) -> dict:
    out = {}
    for col in obj.__table__.columns:
        v = getattr(obj, col.key)
        out[col.key] = v.isoformat() if isinstance(v, datetime) else v
    return out


def _deser(model, row: dict) -> dict:
    out = {}
    for col in model.__table__.columns:
        if col.key not in row:
            continue
        v = row[col.key]
        if isinstance(col.type, DateTime) and isinstance(v, str):
            v = datetime.fromisoformat(v)
        out[col.key] = v
    return out


def export_data(db: Session, cid: str) -> dict:
    c = db.get(models.Character, cid)
    if c is None:
        raise vs.VisualError("Bilinmeyen karakter")
    tables = {}
    for m in TABLES:
        q = select(m).where(m.character_id == cid)
        if m is models.EventLog:
            q = q.order_by(m.id.desc()).limit(EVENT_LIMIT)
        rows = [_ser(r) for r in db.scalars(q).all()]
        if m is models.CharacterState:
            rows = [r for r in rows if r["key"] not in SKIP_STATE]
        tables[m.__tablename__] = rows
    return {"version": VERSION, "exported_at": vs.now_iso(), "character": _ser(c), "tables": tables}


def _private_root() -> Path:
    return vs.media_root().resolve().parent / "private"


def exports_dir() -> Path:
    p = _private_root() / "_exports"
    p.mkdir(parents=True, exist_ok=True)
    return p


def build_archive(db: Session, cid: str, media: bool) -> Path:
    data = export_data(db, cid)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    out = exports_dir() / f"{cid}-{'tam' if media else 'veri'}-{stamp}.tar.gz"
    for old in exports_dir().glob(f"{cid}-*.tar.gz"):  # eski paketler yer kaplamasın (son 3 kalır)
        if len(list(exports_dir().glob(f"{cid}-*.tar.gz"))) > 3 and time.time() - old.stat().st_mtime > 3600:
            old.unlink(missing_ok=True)
    with tarfile.open(out, "w:gz") as tar:
        raw = json.dumps(data, ensure_ascii=False).encode()
        info = tarfile.TarInfo("data.json")
        info.size = len(raw)
        tar.addfile(info, io.BytesIO(raw))
        yaml_file = Path(settings.character_dir) / f"{cid}.yaml"
        if yaml_file.exists():
            tar.add(yaml_file, arcname=f"character/{cid}.yaml")
        if media:
            for folder, arc in ((vs.media_root() / cid, f"media/{cid}"), (_private_root() / cid, f"private/{cid}")):
                if folder.exists():
                    tar.add(folder, arcname=arc)
    vs.event(db, cid, "backup_created", f"{out.name} ({out.stat().st_size // 1024} KB)")
    db.commit()
    return out


def _safe_members(tar: tarfile.TarFile, cid: str):
    allowed = (f"media/{cid}/", f"private/{cid}/")
    for m in tar.getmembers():
        name = m.name
        if name.startswith("/") or ".." in Path(name).parts or not (m.isfile() or m.isdir()):
            continue
        if any(name.startswith(a) for a in allowed):
            yield m


def import_archive(db: Session, data: bytes, overwrite: bool, actor: str) -> dict:
    """Paketi yükler. Karakter varsa ve overwrite yoksa durur. Numaralar yeniden verilir."""
    try:
        tar = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    except tarfile.TarError as e:
        raise vs.VisualError(f"Paket okunamadı: {e}") from e
    with tar:
        try:
            payload = json.loads(tar.extractfile("data.json").read())
        except (KeyError, AttributeError, json.JSONDecodeError) as e:
            raise vs.VisualError("Pakette data.json yok ya da bozuk") from e
        if payload.get("version") != VERSION:
            raise vs.VisualError("Paket sürümü desteklenmiyor")
        ch = payload["character"]
        cid = ch["id"]
        if not isinstance(cid, str) or not cid.replace("-", "").isalnum():
            raise vs.VisualError("Geçersiz karakter kimliği")
        if db.get(models.Character, cid) is not None:
            if not overwrite:
                raise vs.VisualError(f"'{cid}' bu sunucuda zaten var (üzerine yazmak için overwrite)")
            _delete_character_rows(db, cid)
        else:
            db.add(models.Character(**_deser(models.Character, ch)))
        if overwrite and db.get(models.Character, cid) is not None:
            c = db.get(models.Character, cid)
            c.name, c.dna, c.active = ch["name"], ch["dna"], ch["active"]
        db.flush()
        counts = _insert_rows(db, cid, payload["tables"])
        root = vs.media_root().resolve().parent
        files = 0
        for m in _safe_members(tar, cid):
            target = root / m.name
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(m).read())
            files += 1
    vs.event(db, cid, "backup_restored", f"{sum(counts.values())} kayıt, {files} dosya", actor=actor)
    db.commit()
    return {"character_id": cid, "rows": counts, "files": files}


def _delete_character_rows(db: Session, cid: str) -> None:
    for m in reversed(TABLES):
        for r in db.scalars(select(m).where(m.character_id == cid)).all():
            db.delete(r)
    db.flush()


def _insert_rows(db: Session, cid: str, tables: dict) -> dict:
    job_map: dict[int, int] = {}
    post_map: dict[int, int] = {}
    counts = {}

    def new_id(row: dict) -> dict:
        row = dict(row)
        row.pop("id", None)
        row["character_id"] = cid
        return row

    for r in tables.get("content_jobs", []):
        old = r["id"]
        obj = models.ContentJob(**_deser(models.ContentJob, new_id(r)))
        db.add(obj)
        db.flush()
        job_map[old] = obj.id
    counts["content_jobs"] = len(job_map)

    def remap_job(row: dict, key: str = "job_id") -> dict:
        if row.get(key) is not None:
            row[key] = job_map.get(row[key])
        return row

    for r in tables.get("posts", []):
        old = r["id"]
        row = remap_job(new_id(r))
        if row["job_id"] is None:
            continue
        obj = models.Post(**_deser(models.Post, row))
        db.add(obj)
        db.flush()
        post_map[old] = obj.id
    counts["posts"] = len(post_map)
    for r in tables.get("video_plans", []):
        row = dict(r, character_id=cid, job_id=job_map.get(r["job_id"]))
        if row["job_id"] is not None:
            db.add(models.VideoPlan(**_deser(models.VideoPlan, row)))
    for m, has_job in ((models.Asset, True), (models.EventLog, True), (models.CostEntry, False),
                       (models.QualityReview, True), (models.Revenue, True), (models.Metric, False)):
        n = 0
        for r in tables.get(m.__tablename__, []):
            row = new_id(r)
            if has_job:
                row = remap_job(row)
                if m is models.QualityReview and row["job_id"] is None:
                    continue
            if m is models.Metric and row.get("post_id") is not None:
                row["post_id"] = post_map.get(row["post_id"])
            db.add(m(**_deser(m, row)))
            n += 1
        counts[m.__tablename__] = n
    sponsor_map: dict[int, int] = {}
    for r in tables.get("sponsors", []):  # eski paketlerde yoktur
        obj = models.Sponsor(**_deser(models.Sponsor, new_id(r)))
        db.add(obj)
        db.flush()
        sponsor_map[r["id"]] = obj.id
    counts["sponsors"], counts["sponsor_photos"] = len(sponsor_map), 0
    for r in tables.get("sponsor_photos", []):
        row = {**new_id(r), "sponsor_id": sponsor_map.get(r["sponsor_id"])}
        if row["sponsor_id"] is not None:
            db.add(models.SponsorPhoto(**_deser(models.SponsorPhoto, row)))
            counts["sponsor_photos"] += 1
    for r in tables.get("character_state", []):
        if r["key"] in SKIP_STATE:
            continue
        db.merge(models.CharacterState(**_deser(models.CharacterState, dict(r, character_id=cid))))
    db.flush()
    return counts
