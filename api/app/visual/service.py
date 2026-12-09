"""Görsel hattı: referans setini büyütme, LoRA eğitimi, görsel üretimi ve yüz kapısı.

Akış (Faz 0 planındaki 4 katman):
 1) Referans setini büyüt: referans görsellerle aday üret, yüz kapısından geçenleri
    sana gönder, "bu o" dediklerin eğitim setine girer (hedef 25-30).
 2) LoRA eğit: seçilen setle Yephiel'e özel model (fal.ai).
 3) Üret: her görsel LoRA ile üretilir.
 4) Yüz kapısı: eşik altı otomatik çöpe, en fazla 3 deneme; geçen görsel senin onayına gider.
"""
from __future__ import annotations

import io
import logging
import random
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import costs, models
from ..ai import face_gate
from ..ai import text as text_ai
from ..config import settings
from . import fal

log = logging.getLogger("yephiel.visual")

MIN_TRAINING_IMAGES = 15
TARGET_TRAINING_IMAGES = 25
CANDIDATE_FLOOR = 0.45  # bunun altındaki aday sana hiç gösterilmez (açıkça başka biri)


class VisualError(RuntimeError):
    """Kullanıcıya gösterilecek, düzeltilebilir hata (anahtar yok, LoRA yok vb.)."""


# ---------- durum (anahtar/değer) ----------
def get_state(db: Session, character_id: str, key: str) -> dict | None:
    row = db.get(models.CharacterState, (character_id, key))
    return row.value if row else None


def set_state(db: Session, character_id: str, key: str, value: dict | None) -> None:
    row = db.get(models.CharacterState, (character_id, key))
    if value is None:
        if row:
            db.delete(row)
        return
    if row is None:
        db.add(models.CharacterState(character_id=character_id, key=key, value=value))
    else:
        row.value = dict(value)


def event(db: Session, character_id: str, action: str, detail: str = "", job_id: int | None = None,
          actor: str = "system") -> None:
    db.add(models.EventLog(character_id=character_id, job_id=job_id, actor=actor, action=action,
                           detail=detail[:2000]))


# ---------- dosyalar ----------
def media_root() -> Path:
    p = Path(settings.media_dir)
    p.mkdir(parents=True, exist_ok=True)
    return p


def save_media(character_id: str, folder: str, data: bytes, ext: str = "jpg") -> str:
    """Dosyayı kaydeder, /media/... adresini döner. Ad tahmin edilemez (uuid)."""
    rel = Path(character_id) / folder / f"{uuid.uuid4().hex}.{ext}"
    full = media_root() / rel
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_bytes(data)
    return "/media/" + rel.as_posix()


def media_path(url: str) -> Path:
    return media_root() / url.removeprefix("/media/")


def dna(db: Session, character_id: str) -> dict:
    c = db.get(models.Character, character_id)
    if c is None:
        raise VisualError("Bilinmeyen karakter")
    return c.dna or {}


def base_reference_paths(d: dict) -> list[Path]:
    rel = d.get("look", {}).get("references_dir", "character/references")
    root = Path(settings.character_dir).resolve().parent
    folder = (root / rel).resolve()
    return sorted(p for p in folder.glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))


def approved_reference_assets(db: Session, character_id: str) -> list[models.Asset]:
    rows = db.scalars(select(models.Asset).where(
        models.Asset.character_id == character_id, models.Asset.kind == "reference")).all()
    return [a for a in rows if (a.meta or {}).get("status") == "approved"]


def gate_reference_paths(db: Session, character_id: str) -> list[Path]:
    paths = base_reference_paths(dna(db, character_id))
    paths += [media_path(a.url) for a in approved_reference_assets(db, character_id)]
    return [p for p in paths if p.exists()]


def training_paths(db: Session, character_id: str) -> list[Path]:
    d = dna(db, character_id)
    skip = set(d.get("look", {}).get("training_exclude", []))
    paths = [p for p in base_reference_paths(d) if p.name not in skip]
    paths += [media_path(a.url) for a in approved_reference_assets(db, character_id)]
    return [p for p in paths if p.exists()]


def threshold(db: Session, character_id: str) -> float:
    st = get_state(db, character_id, "face_threshold")
    if st and "value" in st:
        return float(st["value"])
    return float(dna(db, character_id).get("look", {}).get("face_similarity_min", 0.62))


def trigger(d: dict) -> str:
    return d.get("look", {}).get("trigger", "yphl woman")


# ---------- yüz kontrolü ----------
def score_image(db: Session, character_id: str, data: bytes) -> face_gate.FaceResult:
    if not face_gate.models_available():
        raise VisualError("Yüz kontrol modeli kurulu değil; yüz kontrolü olmadan görsel üretilmez")
    refs = gate_reference_paths(db, character_id)
    if not refs:
        raise VisualError("Referans görsel yok")
    return face_gate.face_similarity(data, refs)


# ---------- istem (prompt) ----------
def look_prompt(d: dict) -> str:
    lk = d.get("look", {})
    return lk.get("prompt_en") or (
        "a 27 year old woman with long tight curly golden-blonde hair, brown almond-shaped eyes, "
        "warm olive skin, defined dark eyebrows, thin layered gold necklace")


def scene_prompt(topic: str, script: str) -> str:
    """Türkçe konu/senaryoyu kısa İngilizce sahne tarifine çevirir (ücretsiz metin AI).
    Metin AI yoksa Türkçe metni olduğu gibi kullanır."""
    raw = (topic + ". " + script).strip(". ")[:900] or "a calm morning in an Istanbul cafe"
    if not text_ai.providers():
        return raw
    try:
        out, _ = text_ai.generate(
            f"Scene notes (Turkish):\n{raw}\n\nWrite ONE English sentence (max 45 words) describing "
            "only the photo: place, outfit, pose, light. No names, no brands, no text overlays.",
            "You write concise prompts for a photorealistic image model.")
        return out.strip().split("\n")[0][:400]
    except Exception as e:  # metin AI çökerse görsel yine üretilsin
        log.warning("sahne çevirisi olmadı: %s", e)
        return raw


def full_prompt(d: dict, scene: str) -> str:
    return (f"{trigger(d)}, {look_prompt(d)}. {scene}. Photorealistic smartphone photo, natural light, "
            "face clearly visible and in focus, no text, no logos.")


# ---------- 3+4) LoRA ile üretim + yüz kapısı ----------
def require_lora(db: Session, character_id: str) -> dict:
    lora = get_state(db, character_id, "lora")
    if not lora:
        raise VisualError("Yephiel'in LoRA modeli henüz eğitilmedi (önce referans seti + /lora)")
    if lora.get("preset") != settings.image_preset:
        raise VisualError(f"LoRA '{lora.get('preset')}' için eğitildi, şu an '{settings.image_preset}' "
                          "seçili; yeniden eğitmek gerekiyor")
    return lora


def generate_for_job(db: Session, job: models.ContentJob, actor: str = "system") -> dict:
    """İçerik için görsel üretir. Yüz kapısını geçen ilk görsel onaya gider."""
    cid = job.character_id
    d = dna(db, cid)
    if not fal.configured():
        raise VisualError("FAL_KEY girilmemiş")
    lora = require_lora(db, cid)
    minimum = threshold(db, cid)
    if not face_gate.models_available():  # para harcamadan önce kontrol
        raise VisualError("Yüz kontrol modeli kurulu değil")
    prompt = full_prompt(d, scene_prompt(job.topic, job.script))
    p = fal.preset()
    tries: list[float | None] = []
    for attempt in range(1, settings.max_image_attempts + 1):
        costs.ensure_budget(db, p.usd_per_image)
        seed = random.randint(1, 2**31 - 1)
        res = fal.text_to_image(prompt, lora["url"], seed=seed, lora_scale=lora.get("scale", 1.0))
        costs.record(db, cid, f"fal:{settings.image_preset}", p.usd_per_image, f"image job {job.id}")
        db.commit()
        try:
            data = fal.download(fal.first_image_url(res))
        except ValueError as e:
            tries.append(None)
            event(db, cid, "image_blocked", str(e), job.id)
            continue
        fr = score_image(db, cid, data)
        tries.append(fr.score)
        ok = face_gate.passes(fr.score, minimum)
        event(db, cid, "face_check", f"deneme {attempt}: skor {fr.score} eşik {minimum} "
              f"{'GEÇTİ' if ok else 'reddedildi'}", job.id)
        if ok:
            url = save_media(cid, "images", data)
            db.add(models.Asset(character_id=cid, job_id=job.id, kind="image", url=url, meta={
                "face_score": fr.score, "threshold": minimum, "seed": seed, "prompt": prompt,
                "preset": settings.image_preset, "attempt": attempt}))
            job.face_score = fr.score
            job.status = "awaiting_approval"
            event(db, cid, "image_ready", f"skor {fr.score:.2f}", job.id, actor)
            db.commit()
            return {"ok": True, "image_url": url, "face_score": fr.score, "attempts": attempt}
        db.commit()
    best = max((t for t in tries if t is not None), default=None)
    job.status = "failed"
    job.note = (f"Yüz eşleşmedi: {len(tries)} denemenin en iyisi "
                f"{'yok' if best is None else f'{best:.2f}'}, eşik {minimum:.2f}")
    event(db, cid, "image_failed", job.note, job.id)
    db.commit()
    return {"ok": False, "attempts": len(tries), "best_score": best, "note": job.note}


# ---------- 1) referans setini büyütme ----------
CANDIDATE_SCENES = [
    "close-up portrait, looking straight at the camera, soft window light, neutral cream background",
    "three-quarter view portrait, slight smile, golden hour on a Bosphorus terrace",
    "profile view, looking to the left, Istanbul street at dusk, warm street lights",
    "laughing naturally, sitting in a cozy cafe, cream knit sweater",
    "serious calm expression, overcast daylight, Galata tower blurred in background",
    "looking over the shoulder, Beyoğlu street, burgundy turtleneck",
    "head tilted, reading a book at home, warm lamp light, plants behind",
    "selfie angle from slightly above, bright morning light, linen shirt",
    "waist-up, walking toward the camera, Karaköy waterfront, beige trench coat",
    "close-up, eyes looking down at a coffee cup, soft backlight",
    "front view, no makeup look, white t-shirt, plain light background, even studio light",
    "three-quarter view from the right, evening cafe, candle light, gold earrings",
]


def reference_upload_urls(db: Session, character_id: str) -> list[str]:
    """Temel referansları fal.ai'ye bir kez yükler (adresleri saklanır)."""
    d = dna(db, character_id)
    names = d.get("look", {}).get("edit_references") or []
    paths = [p for p in base_reference_paths(d) if not names or p.name in names][:4]
    st = get_state(db, character_id, "ref_urls") or {}
    key = ",".join(p.name for p in paths)
    if st.get("key") == key and st.get("urls"):
        return st["urls"]
    urls = [fal.upload(p.read_bytes(), "image/jpeg", p.name) for p in paths]
    set_state(db, character_id, "ref_urls", {"key": key, "urls": urls})
    db.commit()
    return urls


def generate_candidates(db: Session, character_id: str, count: int) -> dict:
    d = dna(db, character_id)
    if not fal.configured():
        raise VisualError("FAL_KEY girilmemiş")
    if not face_gate.models_available():
        raise VisualError("Yüz kontrol modeli kurulu değil")
    urls = reference_upload_urls(db, character_id)
    minimum = threshold(db, character_id)
    made = shown = 0
    for i in range(count):
        costs.ensure_budget(db, fal.EDIT_USD)
        scene = CANDIDATE_SCENES[i % len(CANDIDATE_SCENES)]
        prompt = (f"The same woman as in the reference photos, identical face, same identity. "
                  f"{look_prompt(d)}. {scene}. Photorealistic photo, face clearly visible, "
                  "no text, no logos.")
        res = fal.edit_with_references(prompt, urls, seed=random.randint(1, 2**31 - 1))
        costs.record(db, character_id, "fal:nano-banana-edit", fal.EDIT_USD, "reference candidate")
        db.commit()
        try:
            data = fal.download(fal.first_image_url(res))
        except ValueError:
            continue
        fr = score_image(db, character_id, data)
        made += 1
        status = "candidate" if (fr.score or 0) >= CANDIDATE_FLOOR else "auto_rejected"
        shown += status == "candidate"
        url = save_media(character_id, "references", data)
        db.add(models.Asset(character_id=character_id, kind="reference", url=url, meta={
            "status": status, "face_score": fr.score, "threshold": minimum, "scene": scene}))
        db.commit()
    event(db, character_id, "candidates_ready", f"{made} aday üretildi, {shown} tanesi onayına gönderildi")
    db.commit()
    return {"made": made, "shown": shown}


def label_reference(db: Session, asset_id: int, approve: bool, actor: str) -> models.Asset:
    a = db.get(models.Asset, asset_id)
    if a is None or a.kind != "reference":
        raise VisualError("Referans adayı bulunamadı")
    meta = dict(a.meta or {})
    meta["status"] = "approved" if approve else "rejected"
    meta["labeled_by"] = actor
    a.meta = meta
    event(db, a.character_id, "reference_" + meta["status"], f"aday {a.id} skor {meta.get('face_score')}",
          actor=actor)
    db.commit()
    return a


def calibration_samples(db: Session, character_id: str) -> list[tuple[float, bool]]:
    """Senin verdiğin her "bu o / değil" kararı (referans adayları + test görselleri)."""
    out: list[tuple[float, bool]] = []
    for a in db.scalars(select(models.Asset).where(models.Asset.character_id == character_id)).all():
        m = a.meta or {}
        if a.kind == "reference" and m.get("status") in ("approved", "rejected") \
                and m.get("face_score") is not None:
            out.append((float(m["face_score"]), m["status"] == "approved"))
    return out


def calibrate(db: Session, character_id: str, apply: bool) -> dict:
    current = threshold(db, character_id)
    r = face_gate.suggest_threshold(calibration_samples(db, character_id), current)
    r["current"] = current
    if apply and r["enough_data"]:
        set_state(db, character_id, "face_threshold",
                  {"value": r["threshold"], "at": datetime.now(timezone.utc).isoformat()})
        event(db, character_id, "threshold_set", f"{current} -> {r['threshold']}")
        db.commit()
        r["applied"] = True
    return r


# ---------- 2) LoRA eğitimi ----------
def start_training(db: Session, character_id: str, steps: int, force: bool) -> dict:
    if not fal.configured():
        raise VisualError("FAL_KEY girilmemiş")
    if get_state(db, character_id, "lora_training"):
        raise VisualError("Zaten süren bir eğitim var (/lora ile durumuna bak)")
    paths = training_paths(db, character_id)
    if len(paths) < MIN_TRAINING_IMAGES and not force:
        raise VisualError(f"Eğitim seti {len(paths)} görsel; en az {MIN_TRAINING_IMAGES} "
                          f"(hedef {TARGET_TRAINING_IMAGES}) gerekli. Önce aday üret ve seç.")
    p = fal.preset()
    est = round(steps * p.train_usd_per_step, 2)
    costs.ensure_budget(db, est)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, path in enumerate(paths, 1):
            z.write(path, f"img{i:02d}{path.suffix.lower()}")
    zip_url = fal.upload(buf.getvalue(), "application/zip", f"{character_id}-train.zip")
    request_id = fal.submit_training(zip_url, trigger(dna(db, character_id)), steps)
    costs.record(db, character_id, f"fal:train:{settings.image_preset}", est, f"lora {steps} adım")
    st = {"request_id": request_id, "trainer": p.trainer, "preset": settings.image_preset,
          "steps": steps, "images": len(paths), "started": datetime.now(timezone.utc).isoformat()}
    set_state(db, character_id, "lora_training", st)
    event(db, character_id, "lora_training_started", f"{len(paths)} görsel, {steps} adım, ~{est} $")
    db.commit()
    return st


def check_training(db: Session, character_id: str) -> dict:
    st = get_state(db, character_id, "lora_training")
    if not st:
        return {"state": "idle", "lora": get_state(db, character_id, "lora")}
    try:
        state, result = fal.training_status(st["trainer"], st["request_id"])
    except Exception as e:
        set_state(db, character_id, "lora_training", None)
        event(db, character_id, "lora_training_failed", str(e)[:500])
        db.commit()
        return {"state": "failed", "error": str(e)[:500]}
    if state != "done":
        return {"state": "running", **st}
    lora = {"url": fal.lora_url_from(result), "preset": st["preset"], "steps": st["steps"],
            "images": st["images"], "scale": 1.0, "trained_at": datetime.now(timezone.utc).isoformat()}
    set_state(db, character_id, "lora", lora)
    set_state(db, character_id, "lora_training", None)
    event(db, character_id, "lora_ready", f"{st['images']} görsel, {st['steps']} adım")
    db.commit()
    return {"state": "done", "lora": lora}


# ---------- Faz 2 kapanış testi: 20 görsel ----------
TEST_TOPICS = [
    "Karaköy'de sabah kahvesi", "Boğaz kenarında gün batımı", "Evde kitap okuma",
    "Galata sokaklarında yürüyüş", "Kadıköy pazarında alışveriş", "Terasta çay",
    "Moda sahilinde rüzgarlı gün", "Kafede laptopla çalışma", "Çiçekçide buket seçimi",
    "Yağmurlu İstanbul akşamı", "Vapurda martılar", "Evde kahvaltı hazırlığı",
    "Balat'ın renkli evleri", "Sahafta eski kitaplar", "Akşam yemeğine hazırlık",
    "Parkta sonbahar yaprakları", "Pencere önünde sabah ışığı", "Müze gezisi",
    "Bebek sahilinde yürüyüş", "Mum ışığında akşam",
]


def create_test_batch(db: Session, character_id: str, count: int) -> list[int]:
    ids = []
    for i in range(count):
        j = models.ContentJob(character_id=character_id, format="photo", platforms=["instagram"],
                              topic=TEST_TOPICS[i % len(TEST_TOPICS)], status="scripted",
                              note="faz2-test")
        db.add(j)
        db.flush()
        ids.append(j.id)
    event(db, character_id, "test_batch_created", f"{count} test görseli")
    db.commit()
    return ids


def test_report(db: Session, character_id: str) -> dict:
    jobs = db.scalars(select(models.ContentJob).where(
        models.ContentJob.character_id == character_id, models.ContentJob.note.like("faz2-test%"))).all()
    by = {}
    for j in jobs:
        by[j.status] = by.get(j.status, 0) + 1
    decided = by.get("approved", 0) + by.get("rejected", 0)
    return {"total": len(jobs), "by_status": by,
            "approved_ratio": round(by.get("approved", 0) / decided, 2) if decided else None,
            "passed_gate_scores": sorted(j.face_score for j in jobs if j.face_score is not None)}
