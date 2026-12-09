"""Yephiel'in ses kimliği (Faz 3). 0 $.

1) Aday sesler: VoxCPM2'nin "ses tasarımı" özelliğiyle yazılı tariften (gerçek bir kişinin sesi
   kopyalanmadan) 8 farklı genç kadın sesi üretilir; hepsi aynı Türkçe cümleyi okur.
2) Sen Telegram'da dinleyip birini seçersin. Seçilen kayıt Yephiel'in "ses referansı" olur.
3) Bundan sonra her seslendirme bu referansla (ses klonlama) üretilir; Kaggle tarafında her cümlenin
   sesi referansla karşılaştırılır (SpeechBrain ECAPA), benzemeyen tekrar üretilir.

Modeller: VoxCPM2 (Apache 2.0, Türkçe destekli), ECAPA (Apache 2.0). Kaggle'ın ücretsiz GPU'sunda çalışır.
"""
from __future__ import annotations

import random
import shutil
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..visual import service as vs

SAMPLE_TEXT = ("Merhaba, ben Yephiel. Bugün İstanbul'da çok güzel bir sabah var; Karaköy'de bir kahve alıp "
               "Boğaz'a karşı biraz yürüyeceğim. Sen de gelsene, beraber keşfedelim!")
VOICE_STYLES = [
    "A young Turkish woman in her late twenties, warm, calm and soft voice with a gentle smile, "
    "native Istanbul Turkish accent",
    "A young woman, bright and friendly voice, medium pitch, relaxed and natural, native Turkish speaker",
    "A woman in her late twenties with a slightly low, velvety and confident voice, calm pace, native Turkish",
    "A young woman with a soft, airy, cheerful and sincere voice, speaking Turkish like a lifestyle vlogger",
]
REF_NAME = "yephiel-voice.wav"


def ref_file(cid: str) -> Path:
    """Seçilen ses referansı. /media dışında: dışarıdan indirilemez."""
    return vs.lora_file(cid).parent / "voice" / REF_NAME


def current(db: Session, cid: str) -> dict | None:
    st = vs.get_state(db, cid, "voice")
    return st if st and ref_file(cid).exists() else None


def sample_text(db: Session, cid: str) -> str:
    return (vs.dna(db, cid).get("voice") or {}).get("sample_text") or SAMPLE_TEXT


def request_candidates(db: Session, cid: str, count: int, extra: str, actor: str) -> dict:
    if not vs.kaggle.configured():
        raise vs.VisualError("Kaggle anahtarı girilmemiş (ses de ücretsiz GPU'da üretilir, bkz. docs/FAZ2.md)")
    req = vs.get_state(db, cid, "gpu_requests") or {}
    req["voice_candidates"] = {"count": int(count), "extra": extra.strip()[:300]}
    vs.set_state(db, cid, "gpu_requests", req)
    vs.event(db, cid, "voice_candidates_requested", f"{count} aday ses", actor=actor)
    db.commit()
    return {"queued": True, "count": count}


# ---------- GPU sırası kancaları ----------
def next_task(db: Session, cid: str) -> dict | None:
    req = (vs.get_state(db, cid, "gpu_requests") or {}).get("voice_candidates")
    if not req:
        return None
    styles = [req["extra"]] if req.get("extra") else VOICE_STYLES
    text = sample_text(db, cid)
    items = [{"description": styles[i % len(styles)], "seed": random.randint(1, 2**31 - 1), "text": text}
             for i in range(min(int(req.get("count", 8)), 16))]
    return {"mode": "voice_candidates", "items": items}


def started(db: Session, cid: str, task: dict) -> None:
    req = vs.get_state(db, cid, "gpu_requests") or {}
    req.pop("voice_candidates", None)
    vs.set_state(db, cid, "gpu_requests", req)


def process(db: Session, cid: str, res: dict, out: Path, run: dict) -> None:
    n = 0
    for it in res.get("items", []):
        f = out / it["file"]
        if not f.exists():
            continue
        url = vs.save_media(cid, "voices", f.read_bytes(), "wav")
        db.add(models.Asset(character_id=cid, kind="voice", url=url, meta={
            "status": "candidate", "description": it.get("description"), "seed": it.get("seed"),
            "text": it.get("text"), "duration": it.get("duration")}))
        n += 1
    vs.event(db, cid, "voice_candidates_ready", f"{n} aday ses hazır; dinleyip birini seç")


def failed(db: Session, cid: str, run: dict, reason: str) -> None:
    vs.event(db, cid, "voice_error", f"Aday sesler üretilemedi: {reason[:600]}")


def assets(db: Session, cid: str) -> dict[str, list[Path]]:
    f = ref_file(cid)
    return {"voice": [f]} if f.exists() else {}


# ---------- seçim ----------
def candidates(db: Session, cid: str, status: str | None = None) -> list[models.Asset]:
    rows = db.scalars(select(models.Asset).where(models.Asset.character_id == cid, models.Asset.kind == "voice")
                      .order_by(models.Asset.id)).all()
    return [a for a in rows if status is None or (a.meta or {}).get("status") == status]


def select_voice(db: Session, asset_id: int, actor: str) -> dict:
    a = db.get(models.Asset, asset_id)
    if a is None or a.kind != "voice":
        raise vs.VisualError("Aday ses bulunamadı")
    cid = a.character_id
    src = vs.media_path(a.url)
    if not src.exists():
        raise vs.VisualError("Ses dosyası bulunamadı")
    for other in candidates(db, cid, "selected"):
        other.meta = {**(other.meta or {}), "status": "candidate"}
    dst = ref_file(cid)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, dst)
    a.meta = {**(a.meta or {}), "status": "selected"}
    info = {"asset_id": a.id, "text": (a.meta or {}).get("text") or sample_text(db, cid),
            "description": (a.meta or {}).get("description"), "chosen_at": vs.now_iso()}
    vs.set_state(db, cid, "voice", info)
    vs.event(db, cid, "voice_selected", f"ses #{a.id} Yephiel'in sesi oldu", actor=actor)
    db.commit()
    return info


def reject_voice(db: Session, asset_id: int, actor: str) -> None:
    a = db.get(models.Asset, asset_id)
    if a is None or a.kind != "voice":
        raise vs.VisualError("Aday ses bulunamadı")
    a.meta = {**(a.meta or {}), "status": "rejected"}
    vs.event(db, a.character_id, "voice_rejected", f"ses #{a.id}", actor=actor)
    db.commit()
