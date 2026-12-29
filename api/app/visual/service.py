"""Görsel hattı (tamamen ücretsiz): referans setini büyütme, LoRA eğitimi, görsel üretimi, yüz kapısı.

Ağır işler (görsel üretimi, LoRA eğitimi) Kaggle'ın ücretsiz GPU'sunda ya da Mac mini'nin kendi
GPU'sunda çalışır (gpu.py seçer); yüz kontrolü sunucuda. Model: FLUX.2 Klein 4B (Apache 2.0). Para harcayan hiçbir servis yoktur.

Akış (Faz 0 planındaki 4 katman):
 1) Referans setini büyüt: referans görsellerle aday üret, yüz kapısından geçenleri sana
    gönder, "bu o" dediklerin eğitim setine girer (hedef 25-30).
 2) LoRA eğit: seçilen setle Yephiel'e özel model.
 3) Üret: her içerik için LoRA ile birkaç görsel (farklı tohum) üretilir.
 4) Yüz kapısı: eşiği geçen en iyi görsel senin onayına gider; hiçbiri geçmezse gitmez.

GPU işleri sıraya girer; sunucu her dakika sırayı ilerletir (tick). Kaggle'da bir iş,
kurulum ve model indirme dahil yaklaşık 15-30 dk sürer (eğitim birkaç saat).
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..ai import face_gate
from ..ai import text as text_ai
from ..config import settings
from . import gpu, kaggle

log = logging.getLogger("yephiel.visual")

MIN_TRAINING_IMAGES = 15
TARGET_TRAINING_IMAGES = 25
CANDIDATE_FLOOR = 0.45  # bunun altındaki aday sana hiç gösterilmez (açıkça başka biri)
MAX_JOBS_PER_RUN = 10
RUN_TIMEOUT_HOURS = 12  # Kaggle oturum sınırı; yerelde takılan işi yakalar
LOCAL_TRAIN_TIMEOUT_HOURS = 36  # yerel LoRA eğitiminin süresi gerçek cihazda henüz ölçülmedi


# Faz 3 (video ve ses) aynı ücretsiz GPU sırasını kullanır. Video modülü buraya kendi
# görevlerini, veri seti klasörlerini ve sonuç işleyicilerini kaydeder (bkz. app/video/service.py).
EXTRA_TASKS: list = []        # fn(db, cid) -> görev sözlüğü | None   (sırayla denenir)
EXTRA_ASSETS: list = []       # fn(db, cid) -> {"voice": [Path], "stills": [Path]}
EXTRA_STARTED: dict = {}      # mod -> fn(db, cid, task)   (iş Kaggle'a gönderilince)
EXTRA_PROCESSORS: dict = {}   # mod -> fn(db, cid, res, out_dir, run)
EXTRA_FAILED: dict = {}       # mod -> fn(db, cid, run, reason)


class VisualError(RuntimeError):
    """Kullanıcıya gösterilecek, düzeltilebilir hata (anahtar yok, LoRA yok vb.)."""


KNOWN_ERRORS = (VisualError, kaggle.KaggleNotConfigured, kaggle.KaggleError)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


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
        db.add(models.CharacterState(character_id=character_id, key=key, value=dict(value)))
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


def lora_file(character_id: str) -> Path:
    """Eğitilmiş model. /media dışında tutulur: dışarıdan indirilemez."""
    return media_root().resolve().parent / "private" / character_id / "yephiel.safetensors"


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


def private_reference_dir(character_id: str) -> Path:
    """Depoya konmayan referanslar (depo herkese açık). Yedeğe girer, /media'dan indirilemez."""
    return lora_file(character_id).parent / "references"


def private_reference_paths(character_id: str) -> list[Path]:
    folder = private_reference_dir(character_id)
    return sorted(p for p in folder.glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))


def own_reference_paths(db: Session, character_id: str) -> list[Path]:
    """Karakterin yüzünü tanımlayan set: özel klasör doluysa yalnızca o, değilse depodaki referanslar."""
    return private_reference_paths(character_id) or base_reference_paths(dna(db, character_id))


def training_captions(character_id: str) -> dict[str, str]:
    """references/captions.json: {dosya adı: kısa İngilizce tarif}. Yoksa her görsele genel tarif yazılır."""
    try:
        data = json.loads((private_reference_dir(character_id) / "captions.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError as e:
        raise VisualError(f"captions.json okunamadı: {e}") from e
    return {str(k): str(v) for k, v in data.items()}


def approved_reference_assets(db: Session, character_id: str) -> list[models.Asset]:
    rows = db.scalars(select(models.Asset).where(
        models.Asset.character_id == character_id, models.Asset.kind == "reference")).all()
    return [a for a in rows if (a.meta or {}).get("status") == "approved"]


def gate_reference_paths(db: Session, character_id: str) -> list[Path]:
    paths = own_reference_paths(db, character_id)
    paths += [media_path(a.url) for a in approved_reference_assets(db, character_id)]
    return [p for p in paths if p.exists()]


def training_paths(db: Session, character_id: str) -> list[Path]:
    d = dna(db, character_id)
    skip = set(d.get("look", {}).get("training_exclude", []))
    paths = [p for p in own_reference_paths(db, character_id) if p.name not in skip]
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


def scene_prompt(topic: str, script: str, ad: bool = False) -> str:
    """Türkçe konu/senaryoyu kısa İngilizce sahne tarifine çevirir (ücretsiz metin AI).
    Metin AI yoksa Türkçe metni olduğu gibi kullanır."""
    raw = (topic + ". " + script).strip(". ")[:900] or "a calm morning in an Istanbul cafe"
    if not text_ai.providers():
        return raw
    try:
        out, _ = text_ai.generate(
            f"Scene notes (Turkish):\n{raw}\n\nWrite ONE English sentence (max 45 words) describing "
            "only the photo: place, outfit, pose, light. No names, no brands, no text overlays."
            + (" This is an ad: do not mention or show the product or any packaging; her hands are empty." if ad else ""),
            "You write concise prompts for a photorealistic image model.")
        return out.strip().split("\n")[0][:400]
    except text_ai.NoProviderError as e:  # metin AI çökerse görsel yine üretilsin
        log.warning("sahne çevirisi olmadı: %s", e)
        return raw


def full_prompt(d: dict, scene: str, ad: bool = False) -> str:
    """ad: reklam. Ürünü model çizmez, gerçek fotoğrafı sonradan eklenir (sponsor/product.py)."""
    if ad:
        scene = f"{scene.rstrip('. ')}. Her hands are empty, no product, no bottle, no packaging in the frame"
    return (f"{trigger(d)}, {look_prompt(d)}. {scene}. Photorealistic smartphone photo, natural light, "
            "face clearly visible and in focus, no text, no logos.")


# ---------- istekler (sıraya koyma) ----------
def _require_gpu() -> None:
    if not gpu.configured():
        raise VisualError(gpu.missing_text())
    if not face_gate.models_available():
        raise VisualError("Yüz kontrol modeli kurulu değil")


def require_ready_for_images(db: Session, character_id: str) -> None:
    _require_gpu()
    if not get_state(db, character_id, "lora"):
        raise VisualError("Yephiel'in LoRA modeli henüz eğitilmedi (önce referans seti + /lora egit)")


def queue_image(db: Session, job: models.ContentJob, actor: str) -> dict:
    require_ready_for_images(db, job.character_id)
    job.status = "image_queued"
    job.note = ""
    event(db, job.character_id, "image_queued", "", job.id, actor)
    db.commit()
    return {"queued": True, "job_id": job.id}


NO_TRAINING_SET = ("Eğitim seti boş. yephiel-egitim-seti.zip dosyasını İndirilenler'e koyup kurulumu yeniden "
                   "çalıştır (docs/MAC-MINI.md).")


def request_candidates(db: Session, character_id: str, count: int, actor: str) -> dict:
    _require_gpu()
    if not training_paths(db, character_id):  # referanssız aday rastgele bir yüz olur
        raise VisualError(NO_TRAINING_SET)
    req = get_state(db, character_id, "gpu_requests") or {}
    req["candidates"] = int(req.get("candidates", 0)) + count
    set_state(db, character_id, "gpu_requests", req)
    event(db, character_id, "candidates_requested", f"{count} aday", actor=actor)
    db.commit()
    return {"queued": True, "count": req["candidates"]}


def request_training(db: Session, character_id: str, steps: int, force: bool, actor: str) -> dict:
    _require_gpu()
    run = get_state(db, character_id, "gpu_run")
    req = get_state(db, character_id, "gpu_requests") or {}
    if (run and run.get("mode") == "train") or req.get("train"):
        raise VisualError("Zaten sırada veya süren bir eğitim var")
    n = len(training_paths(db, character_id))
    if n == 0:
        raise VisualError(NO_TRAINING_SET)
    if n < MIN_TRAINING_IMAGES and not force:
        raise VisualError(f"Eğitim seti {n} görsel; en az {MIN_TRAINING_IMAGES} "
                          f"(hedef {TARGET_TRAINING_IMAGES}) gerekli. Önce /aday ile aday üret ve seç.")
    req["train"] = {"steps": steps, "images": n}
    set_state(db, character_id, "gpu_requests", req)
    event(db, character_id, "lora_training_requested", f"{n} görsel, {steps} adım", actor=actor)
    db.commit()
    return {"queued": True, "images": n, "steps": steps}


# ---------- GPU sırası (sunucu her dakika çağırır) ----------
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


def _assets_key(paths: list[Path], lora: Path, extra: dict[str, list[Path]] | None = None) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(f"{p.name}:{p.stat().st_size}".encode())
    if lora.exists():
        h.update(f"lora:{lora.stat().st_size}:{lora.stat().st_mtime}".encode())
    for folder in sorted(extra or {}):
        for p in sorted((extra or {})[folder]):
            h.update(f"{folder}/{p.name}:{p.stat().st_size}".encode())
    return h.hexdigest()[:16]


def _extra_assets(db: Session, cid: str) -> dict[str, list[Path]]:
    out: dict[str, list[Path]] = {}
    for fn in EXTRA_ASSETS:
        for folder, paths in (fn(db, cid) or {}).items():
            out.setdefault(folder, []).extend(p for p in paths if p.exists())
    return {k: v for k, v in out.items() if v}


def _assets_synced(db: Session, cid: str) -> bool:
    """Kaggle veri seti güncel mi? Değilse yükler; Kaggle hazırlayana kadar False döner."""
    paths = training_paths(db, cid)
    lf = lora_file(cid)
    extra = _extra_assets(db, cid)
    key = _assets_key(paths, lf, extra)
    if gpu.is_local():  # dosyalar aynı diskte: her işten önce kopyalanır, bekleme olmaz
        gpu.upload_assets(paths, lf if lf.exists() else None, first_time=False, extra=extra)
        return True
    st = get_state(db, cid, "kaggle_assets") or {}
    if st.get("key") != key:
        gpu.upload_assets(paths, lf if lf.exists() else None, first_time=not st.get("created"),
                             extra=extra)
        set_state(db, cid, "kaggle_assets", {"key": key, "created": True, "ready": False, "at": now_iso()})
        db.commit()
        return False
    if not st.get("ready"):
        if not gpu.dataset_ready():
            return False
        st["ready"] = True
        set_state(db, cid, "kaggle_assets", st)
        db.commit()
    return True


def _next_task(db: Session, cid: str) -> dict | None:
    d = dna(db, cid)
    req = get_state(db, cid, "gpu_requests") or {}
    if req.get("train"):
        return {"mode": "train", "trigger": trigger(d), "steps": req["train"]["steps"],
                "captions": training_captions(cid)}
    if req.get("candidates"):
        n = min(int(req["candidates"]), 40)
        base = f"The same woman as in the reference photos, identical face, same identity. {look_prompt(d)}. "
        items = []
        for i in range(n):
            scene = CANDIDATE_SCENES[i % len(CANDIDATE_SCENES)]
            items.append({"prompt": base + scene + ". Photorealistic photo, face clearly visible, no text, "
                          "no logos.", "scene": scene, "seed": random.randint(1, 2**31 - 1)})
        names = {p.name for p in training_paths(db, cid)}
        chosen = [n for n in d.get("look", {}).get("edit_references", []) if n in names]
        # GPU'ya yalnızca eğitim seti gider; seçili adlar orada yoksa setin ilk 4 görseli kullanılır
        return {"mode": "candidates", "items": items, "edit_references": chosen}
    for fn in EXTRA_TASKS:  # Faz 3: ses adayları, Shorts sahneleri + seslendirme, yedek klipler
        task = fn(db, cid)
        if task:
            return task
    if not get_state(db, cid, "lora"):
        return None
    jobs = db.scalars(select(models.ContentJob).where(
        models.ContentJob.character_id == cid, models.ContentJob.status == "image_queued")
        .order_by(models.ContentJob.id).limit(MAX_JOBS_PER_RUN)).all()
    if not jobs:
        return None
    items = [{"job_id": j.id, "prompt": full_prompt(d, scene_prompt(j.topic, j.script, bool(j.sponsor)), bool(j.sponsor)),
              "seeds": [random.randint(1, 2**31 - 1) for _ in range(settings.images_per_job)]}
             for j in jobs]
    return {"mode": "generate", "items": items}


def tick(db: Session, cid: str = "yephiel") -> dict:
    """Sırayı bir adım ilerletir: süren işi kontrol eder ya da sıradakini başlatır."""
    if not gpu.configured():
        return {"state": "not_configured"}
    run = get_state(db, cid, "gpu_run")
    if run:
        started = datetime.fromisoformat(run["started"])
        limit = LOCAL_TRAIN_TIMEOUT_HOURS if gpu.is_local() and run["mode"] == "train" else RUN_TIMEOUT_HOURS
        too_long = (datetime.now(timezone.utc) - started).total_seconds() > limit * 3600
        st = gpu.status()
        if st == "running" and not too_long:
            return {"state": "running", "mode": run["mode"]}
        if st == "running":
            gpu.cancel()
        _finish(db, cid, run, failed=(st != "complete"), reason="GPU işinin süresi doldu" if too_long else "")
        return {"state": "finished", "mode": run["mode"]}
    task = _next_task(db, cid)
    if task is None:
        return {"state": "idle"}
    if not _assets_synced(db, cid):
        return {"state": "uploading_assets"}
    gpu.push(task)
    req = get_state(db, cid, "gpu_requests") or {}
    if task["mode"] == "train":
        req.pop("train", None)
        event(db, cid, "lora_training_started", f"{task['steps']} adım; birkaç saat sürebilir")
    elif task["mode"] == "candidates":
        req["candidates"] = max(0, int(req.get("candidates", 0)) - len(task["items"]))
    set_state(db, cid, "gpu_requests", req)
    if task["mode"] in EXTRA_STARTED:
        EXTRA_STARTED[task["mode"]](db, cid, task)
    summary = {"mode": task["mode"], "started": now_iso(), "count": len(task.get("items", [])),
               "job_ids": [i["job_id"] for i in task.get("items", []) if "job_id" in i]}
    set_state(db, cid, "gpu_run", summary)
    event(db, cid, "gpu_run_started", f"{task['mode']} ({summary['count']} öğe)")
    db.commit()
    return {"state": "started", "mode": task["mode"]}


def _finish(db: Session, cid: str, run: dict, failed: bool, reason: str = "") -> None:
    if not failed:
        tmp = Path(tempfile.mkdtemp(prefix="kaggle-out-"))
        try:
            res = gpu.fetch_output(tmp)
            if not res.get("ok"):
                failed, reason = True, res.get("error", "bilinmeyen hata")
            else:
                processors = {"candidates": _process_candidates, "generate": _process_generate,
                              "train": _process_train, **EXTRA_PROCESSORS}
                processors[run["mode"]](db, cid, res, Path(res["_dir"]), run)
        except kaggle.KaggleError as e:
            failed, reason = True, str(e)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    if failed:
        reason = reason or gpu.failure_text()
        if run["mode"] == "train":
            event(db, cid, "lora_training_failed", reason[:800])
        elif run["mode"] in EXTRA_FAILED:
            EXTRA_FAILED[run["mode"]](db, cid, run, reason)
        else:
            event(db, cid, "visual_error", f"GPU işi ({run['mode']}) başarısız: {reason[:800]}")
        for jid in run.get("job_ids", []):
            j = db.get(models.ContentJob, jid)
            if j and j.status == "image_queued":
                j.status = "failed"
                j.note = "Görsel üretilemedi (GPU işi başarısız). Tekrar deneyebilirsin."
    set_state(db, cid, "gpu_run", None)
    db.commit()


def _process_candidates(db: Session, cid: str, res: dict, out: Path, run: dict) -> None:
    minimum = threshold(db, cid)
    made = shown = 0
    for it in res.get("items", []):
        f = out / it["file"]
        if not f.exists():
            continue
        data = f.read_bytes()
        fr = score_image(db, cid, data)
        made += 1
        status = "candidate" if (fr.score or 0) >= CANDIDATE_FLOOR else "auto_rejected"
        shown += status == "candidate"
        db.add(models.Asset(character_id=cid, kind="reference", url=save_media(cid, "references", data),
                            meta={"status": status, "face_score": fr.score, "threshold": minimum,
                                  "scene": it.get("scene", "")}))
    event(db, cid, "candidates_ready", f"{made} aday üretildi, {shown} tanesi onayına gönderildi")


def _process_generate(db: Session, cid: str, res: dict, out: Path, run: dict) -> None:
    from ..sponsor import product  # sponsor paketi bu dosyayı kullanır; döngüsel içe aktarma olmasın
    minimum = threshold(db, cid)
    by_job: dict[int, list[tuple[float | None, bytes, int]]] = {}
    for it in res.get("items", []):
        f = out / it["file"]
        if f.exists():
            data = f.read_bytes()
            by_job.setdefault(it["job_id"], []).append((score_image(db, cid, data).score, data, it["seed"]))
    for jid in run.get("job_ids", []):
        job = db.get(models.ContentJob, jid)
        if job is None or job.status != "image_queued":
            continue
        tries = by_job.get(jid, [])
        scores = [s for s, _, _ in tries if s is not None]
        passing = [t for t in tries if face_gate.passes(t[0], minimum)]
        event(db, cid, "face_check", f"{len(tries)} görsel, skorlar {[round(s, 2) for s in scores]}, "
              f"eşik {minimum}", jid)
        passing.sort(key=lambda t: t[0], reverse=True)
        photo, extra = product.pick(db, job), {}
        if passing and photo is not None:  # reklam: markanın gerçek ürün fotoğrafı yerleştirilir
            for base_score, base, seed in passing:
                done = product.place(db, cid, base, photo)
                if done:
                    extra = {"base": save_media(cid, "images", base), "base_score": base_score,
                             "product": product.meta(job, photo)}
                    passing = [(done[1], done[0], seed)]
                    break
            else:
                job.status, job.note = "failed", "Ürün fotoğrafı görsellerin hiçbirine yüzü kapatmadan sığmadı"
                event(db, cid, "image_failed", job.note, jid)
                continue
        if passing:
            score, data, seed = passing[0]
            url = save_media(cid, "images", data)
            db.add(models.Asset(character_id=cid, job_id=jid, kind="image", url=url, meta={
                "face_score": score, "threshold": minimum, "seed": seed, "candidates": len(tries), **extra}))
            job.face_score, job.status = score, "awaiting_approval"
            product.set_note(db, job)
            event(db, cid, "image_ready", f"skor {score:.2f}", jid)
        else:
            best = max(scores, default=None)
            job.status = "failed"
            job.note = (f"Yüz eşleşmedi: {len(tries)} görselin en iyisi "
                        f"{'yok' if best is None else f'{best:.2f}'}, eşik {minimum:.2f}")
            event(db, cid, "image_failed", job.note, jid)


def _process_train(db: Session, cid: str, res: dict, out: Path, run: dict) -> None:
    src = out / "yephiel.safetensors"
    if not src.exists():
        raise kaggle.KaggleError("LoRA dosyası çıktıda yok")
    dst = lora_file(cid)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, dst)
    info = (res.get("items") or [{}])[0]
    set_state(db, cid, "lora", {"images": info.get("images"), "trained_at": now_iso(),
                                "model": "FLUX.2-klein-base-4B"})
    event(db, cid, "lora_ready", f"{info.get('images')} görselle eğitildi")


# ---------- referans etiketleme ve eşik ----------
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
    """Senin verdiğin her "bu o / değil" kararı (referans adayları)."""
    out: list[tuple[float, bool]] = []
    for a in db.scalars(select(models.Asset).where(models.Asset.character_id == character_id,
                                                   models.Asset.kind == "reference")).all():
        m = a.meta or {}
        if m.get("status") in ("approved", "rejected") and m.get("face_score") is not None:
            out.append((float(m["face_score"]), m["status"] == "approved"))
    return out


def calibrate(db: Session, character_id: str, apply: bool) -> dict:
    current = threshold(db, character_id)
    r = face_gate.suggest_threshold(calibration_samples(db, character_id), current)
    r["current"] = current
    if apply and r["enough_data"]:
        set_state(db, character_id, "face_threshold", {"value": r["threshold"], "at": now_iso()})
        event(db, character_id, "threshold_set", f"{current} -> {r['threshold']}")
        db.commit()
        r["applied"] = True
    return r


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
    require_ready_for_images(db, character_id)
    ids = []
    for i in range(count):
        # platforms=[]: test görselleri onaylansa da hiçbir yerde yayınlanmaz
        j = models.ContentJob(character_id=character_id, format="photo", platforms=[],
                              topic=TEST_TOPICS[i % len(TEST_TOPICS)], status="image_queued")
        db.add(j)
        db.flush()
        ids.append(j.id)
    set_state(db, character_id, "test_batch", {"job_ids": ids, "at": now_iso()})
    event(db, character_id, "test_batch_created", f"{count} test görseli sıraya girdi")
    db.commit()
    return ids


def test_report(db: Session, character_id: str) -> dict:
    ids = (get_state(db, character_id, "test_batch") or {}).get("job_ids", [])
    jobs = [j for j in (db.get(models.ContentJob, i) for i in ids) if j is not None]
    by: dict[str, int] = {}
    for j in jobs:
        by[j.status] = by.get(j.status, 0) + 1
    decided = by.get("approved", 0) + by.get("rejected", 0)
    return {"total": len(jobs), "by_status": by,
            "approved_ratio": round(by.get("approved", 0) / decided, 2) if decided else None,
            "passed_gate_scores": sorted(j.face_score for j in jobs if j.face_score is not None)}
