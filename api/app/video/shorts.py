"""Shorts / Reels hattı (Faz 3): ortalama 60 sn dikey video, tamamen ücretsiz.

Adımlar (VideoPlan.stage):
 1) script   : ücretsiz metin AI 6-8 sahnelik senaryo yazar (her sahne: Türkçe cümle + İngilizce görüntü
               tarifi; 2-3 sahne "hareketli"). Sıraya koyarken hemen yapılır.
 2) assets   : Kaggle (ücretsiz GPU) tek seferde sahne görsellerini (Yephiel LoRA'sı, 720x1280, sahne başına
               2 deneme) ve seslendirmeyi (seçilen Yephiel sesiyle, cümle cümle) üretir.
               Sunucu her görseli yüz kapısından geçirir; geçmeyen görsel kullanılmaz.
 3) clips    : hareketli sahneler Hugging Face ZeroGPU'daki Wan 2.2 alanında 5 sn'lik klibe çevrilir
               (günde ~2-3 klip ücretsiz). Kota biterse Kaggle'daki yavaş yola (animate) geçer.
               Klibin karelerinde yüz yine kontrol edilir; tutmayan klip atılır, yerine hareketsiz sahne girer.
 4) montage  : FFmpeg ile birleştirme, ses, altyazı, "yapay zekâ ile üretildi" etiketi -> onaya gelir.
Hiçbir adımda yüzü tutmayan kare yayına gitmez; klip olmazsa video yine hareketsiz sahnelerle biter.
"""
from __future__ import annotations

import json
import logging
import math
import random
import re
import shutil
import statistics
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..agents import ads, quality
from ..ai import text as text_ai
from ..config import settings
from ..sponsor import product
from ..sponsor import service as sponsors
from ..visual import service as vs
from . import hfspace, montage, voice

log = logging.getLogger("yephiel.video")

MAX_SHORTS_PER_RUN = 2
SEEDS_PER_SCENE = 2
WORDS_PER_SECOND = 2.2        # Türkçe rahat konuşma hızı (yaklaşık)
SHORT_SIZE = (720, 1280)      # Kaggle'da üretilen sahne görseli (9:16); montajda 1080x1920'ye büyütülür
CLIP_SECONDS = 5.0
LOCAL_SIZE = (704, 1280)      # yerelde görsel ve klip aynı boyda üretilir (LTX 64'ün katını ister)
LOCAL_FPS = 24                # mac/runner.py ile aynı olmalı
LOCAL_MAX_FRAMES = 241        # ~10 sn; daha uzun cümle dudak eşlemeli çekilmez
TALK_VISUAL = (", facing the camera directly at eye level, head and shoulders framing, mouth clearly visible, "
                "relaxed friendly expression")
HF_PAUSE_HOURS = 6            # kota dolunca bu kadar saat HF denenmez
CLIP_FACE_TOLERANCE = 0.08    # klip karelerinde en kötü kare eşiğin en fazla bu kadar altında olabilir


class ShortError(vs.VisualError):
    pass


# ---------- senaryo ----------
def script_request(d: dict, topic: str, seconds: int, clips: int) -> tuple[str, str]:
    words = int(seconds * WORDS_PER_SECOND)
    pers = d.get("personality") or {}
    system = (f"Sen {d.get('name', 'Yephiel')} adlı yapay zekâ influencer karakterisin, İstanbul'da yaşıyorsun. "
              f"Ton: {pers.get('tone', 'samimi, sıcak')}. Değerler: {', '.join(pers.get('values', []))}. "
              f"Asla: {', '.join(pers.get('never', []))}. Türkçe yaz; yapay zekâ olduğunu gizleme.")
    subject = topic or "İstanbul'da günlük, sıcak bir an (konuyu sen seç)"
    prompt = f"""Konu: {subject}
Yaklaşık {seconds} saniyelik dikey bir video (Reels/Shorts) için senaryo yaz.

Kurallar:
- 6-8 sahne. Her sahnede "say": Yephiel'in seslendirdiği 1-2 kısa Türkçe cümle.
- Tüm "say" metinleri toplam yaklaşık {words} kelime olsun.
- İlk sahne merak uyandıran bir giriş, son sahne izleyiciye sıcak bir soru veya davet.
- "visual": o sahnenin görüntüsü, TEK İngilizce cümle: mekan, kıyafet, poz, ışık. Karede sadece Yephiel
  olsun, yüzü net görünsün; marka, logo, yazı olmasın.
- Tam olarak {clips} sahnede "motion": true olsun (hareketin anlamlı olduğu sahneler) ve "motion_prompt":
  kısa İngilizce hareket tarifi (ör. "she slowly turns to the camera and smiles, gentle wind in her hair").
  Diğerlerinde "motion": false.
- "caption": paylaşım açıklaması (2-3 cümle) ve sonunda 3-5 hashtag.

Sadece şu biçimde geçerli JSON döndür, başka hiçbir şey yazma:
{{"title": "...", "caption": "...", "scenes": [{{"say": "...", "visual": "...", "motion": false, "motion_prompt": ""}}]}}"""
    return prompt, system


def parse_script(raw: str, clips: int) -> dict:
    """Metin AI'nın cevabındaki JSON'u okur ve düzeltir. Bozuksa ShortError."""
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        raise ShortError("Senaryo JSON biçiminde gelmedi")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise ShortError(f"Senaryo okunamadı: {e}") from e
    scenes = []
    for s in data.get("scenes") or []:
        say = " ".join(str(s.get("say") or "").split())
        visual = " ".join(str(s.get("visual") or "").split())
        if say and visual:
            scenes.append({"say": say[:400], "visual": visual[:400], "motion": bool(s.get("motion")),
                           "motion_prompt": " ".join(str(s.get("motion_prompt") or "").split())[:300]})
    if not 3 <= len(scenes) <= 12:
        raise ShortError(f"Senaryoda {len(scenes)} sahne var (3-12 olmalı)")
    used = 0
    for s in scenes:  # en fazla `clips` hareketli sahne
        if s["motion"] and used < clips:
            used += 1
            s["motion_prompt"] = s["motion_prompt"] or "she moves naturally and smiles, subtle camera motion"
        else:
            s["motion"] = False
    return {"title": str(data.get("title") or "")[:200], "caption": str(data.get("caption") or "")[:2000],
            "scenes": scenes}


def readable_script(plan: dict) -> str:
    out = []
    for i, s in enumerate(plan["scenes"], 1):
        out.append(f"{i}. {'🎬' if s['motion'] else '🖼'} {s['say']}\n   [{s['visual']}]")
    return "\n".join(out)


# ---------- sıraya koyma ----------
def require_ready(db: Session, cid: str) -> None:
    vs.require_ready_for_images(db, cid)  # Kaggle + yüz modeli + LoRA
    if not voice.current(db, cid):
        raise ShortError("Yephiel'in sesi henüz seçilmedi (önce /ses aday, sonra birini seç)")
    if not montage.available():
        raise ShortError("Sunucuda ffmpeg yok")


def queue_short(db: Session, job: models.ContentJob, actor: str) -> dict:
    cid = job.character_id
    require_ready(db, cid)
    d = vs.dna(db, cid)
    seconds = int((d.get("content") or {}).get("short_length_seconds", 60))
    clips = settings.video_clips_per_short
    if not text_ai.providers():
        raise ShortError("Metin yapay zekâsı ayarlı değil (Gemini/Groq/OpenRouter anahtarı)")
    prompt, system = script_request(d, job.topic, seconds, clips)
    prompt += sponsors.prompt_rules(db, job)
    if job.sponsor:
        prompt += ("\n\"visual\" ve \"motion_prompt\" içinde ürün, ambalaj ya da şişe gösterme; karakterin elleri boş "
                   "olsun.")
        if product.pick(db, job):
            prompt += (" Ürünün gerçek fotoğrafını sistem ortadaki bir sahneye kendisi koyar: ürünü adıyla ilk ve son "
                       "olmayan bir sahnede tanıt.")
    got: dict = {}

    def write(feedback: str) -> tuple[str, str]:
        try:
            try:
                raw, provider = text_ai.generate(prompt + feedback, system)
                plan = parse_script(raw, clips)
            except ShortError:  # bir kez daha dene (JSON bozuk gelebilir)
                raw, provider = text_ai.generate(prompt + feedback + "\n\nDİKKAT: Yalnızca geçerli JSON.", system)
                plan = parse_script(raw, clips)
        except text_ai.NoProviderError as e:
            raise ShortError(f"Metin yapay zekâsı kullanılamıyor: {e}") from e
        got.update(plan=plan, provider=provider)
        return readable_script(plan), plan["caption"]

    job.note = ""
    quality.ensure(db, job, write)  # Faz 5: kalite kontrol; kötü senaryo GPU'ya gitmeden yeniden yazılır
    plan, provider = got["plan"], got["provider"]
    old = db.get(models.VideoPlan, job.id)
    if old:
        db.delete(old)
        db.flush()
    db.add(models.VideoPlan(job_id=job.id, character_id=cid, stage="assets", title=plan["title"],
                            scenes=plan["scenes"], info={"provider": provider, "queued_by": actor}))
    job.format = "short"
    job.topic = job.topic or plan["title"]
    job.script = readable_script(plan)
    job.caption = plan["caption"]
    job.status = "video_queued"
    db.add(models.CostEntry(character_id=cid, provider=provider, usd=0.0, detail=f"short script {job.id}"))
    vs.event(db, cid, "short_queued", f"{len(plan['scenes'])} sahne, "
             f"{sum(s['motion'] for s in plan['scenes'])} hareketli", job.id, actor)
    db.commit()
    return {"queued": True, "job_id": job.id, "scenes": len(plan["scenes"]), "title": plan["title"]}


def plans(db: Session, cid: str, stage: str, limit: int = 50) -> list[models.VideoPlan]:
    return list(db.scalars(select(models.VideoPlan).where(
        models.VideoPlan.character_id == cid, models.VideoPlan.stage == stage)
        .order_by(models.VideoPlan.job_id).limit(limit)).all())


def _set_scenes(p: models.VideoPlan, scenes: list[dict]) -> None:
    p.scenes = [dict(s) for s in scenes]  # JSON sütununun değiştiği anlaşılsın diye yeni liste


def _fail(db: Session, p: models.VideoPlan, note: str) -> None:
    job = db.get(models.ContentJob, p.job_id)
    p.stage = "failed"
    p.info = {**(p.info or {}), "error": note[:800]}
    if job and job.status == "video_queued":
        job.status = "failed"
        job.note = note[:500]
    vs.event(db, p.character_id, "short_failed", note[:800], p.job_id)


# ---------- konuşan sahneler (yalnızca yerel GPU) ----------
def talk_scenes(count: int) -> list[int]:
    """Yephiel'in kameraya bakıp konuşacağı sahneler: önce ilk (kanca), sonra son (soru), sonra ortadakiler."""
    if not vs.gpu.is_local() or count < 1:
        return []
    order = [0, count - 1, *sorted(range(1, count - 1), key=lambda i: abs(i - count // 2))]
    return list(dict.fromkeys(order))[:max(0, settings.video_talk_scenes)]


def local_frames(seconds: float) -> int:
    """Süreyi örten en küçük kare sayısı. LTX 8'in katı + 1 kare ister."""
    return math.ceil(max(seconds, 1.0) * LOCAL_FPS / 8) * 8 + 1


# ---------- GPU sırası kancaları: sahne görselleri + ses ----------
def next_assets_task(db: Session, cid: str) -> dict | None:
    todo = plans(db, cid, "assets", MAX_SHORTS_PER_RUN)
    v = voice.current(db, cid)
    if not todo or not v:
        return None
    d = vs.dna(db, cid)
    items = []
    for p in todo:
        ad = bool(db.get(models.ContentJob, p.job_id).sponsor)
        talk = talk_scenes(len(p.scenes))
        framing = ", vertical 9:16 framing, waist-up or closer"
        scenes = [{"idx": i, "prompt": vs.full_prompt(
                       d, s["visual"] + framing + (TALK_VISUAL if i in talk else ""), ad),
                   "seeds": [random.randint(1, 2**31 - 1) for _ in range(SEEDS_PER_SCENE)]}
                  for i, s in enumerate(p.scenes)]
        lines = [{"idx": i, "text": s["say"], "seed": random.randint(1, 2**20)} for i, s in enumerate(p.scenes)]
        items.append({"job_id": p.job_id, "scenes": scenes, "lines": lines})
    return {"mode": "short", "items": items, "size": list(LOCAL_SIZE if vs.gpu.is_local() else SHORT_SIZE),
            "voice": {"ref": f"voice/{voice.REF_NAME}", "prompt_text": v["text"], "tries": 3,
                      "min": settings.voice_similarity_min}}


def assets_started(db: Session, cid: str, task: dict) -> None:
    for it in task["items"]:
        p = db.get(models.VideoPlan, it["job_id"])
        if p:
            p.stage = "assets_running"


def process_assets(db: Session, cid: str, res: dict, out: Path, run: dict) -> None:
    minimum = vs.threshold(db, cid)
    imgs: dict[tuple[int, int], list[tuple[float | None, bytes, int]]] = {}
    auds: dict[tuple[int, int], dict] = {}
    for it in res.get("items", []):
        f = out / it["file"]
        if not f.exists():
            continue
        if it.get("kind") == "image":
            data = f.read_bytes()
            imgs.setdefault((it["job_id"], it["scene"]), []).append(
                (vs.score_image(db, cid, data).score, data, it["seed"]))
        elif it.get("kind") == "audio":
            auds[(it["job_id"], it["line"])] = {**it, "path": f}
    for jid in run.get("job_ids", []):
        p = db.get(models.VideoPlan, jid)
        if p is None or p.stage != "assets_running":
            continue
        scenes = [dict(s) for s in p.scenes]
        for i, s in enumerate(scenes):
            tries = imgs.get((jid, i), [])
            passing = [t for t in tries if vs.face_gate.passes(t[0], minimum)]
            s["image_scores"] = [None if t[0] is None else round(t[0], 3) for t in tries]
            if passing:
                score, data, seed = max(passing, key=lambda t: t[0])
                s["image"] = vs.save_media(cid, "shorts", data)
                s["face_score"], s["seed"] = score, seed
            a = auds.get((jid, i))
            if a:
                s["audio"] = vs.save_media(cid, "shorts", a["path"].read_bytes(), "wav")
                s["duration"] = float(a.get("duration") or montage.duration(a["path"]))
                s["voice_score"] = a.get("voice_score")
                s["words"] = a.get("words") or []
        missing_audio = [i + 1 for i, s in enumerate(scenes) if not s.get("audio")]
        with_image = [i for i, s in enumerate(scenes) if s.get("image")]
        _set_scenes(p, scenes)
        if missing_audio:
            _fail(db, p, f"Seslendirme eksik (sahne {missing_audio})")
            continue
        if not with_image:
            best = max((t[0] or 0 for k, v in imgs.items() if k[0] == jid for t in v), default=0)
            _fail(db, p, f"Hiçbir sahne görselinde yüz eşleşmedi (en iyi {best:.2f}, eşik {minimum:.2f})")
            continue
        for i, s in enumerate(scenes):  # yüzü tutmayan sahne en yakın geçen sahnenin görselini kullanır
            if not s.get("image"):
                near = min(with_image, key=lambda k: abs(k - i))
                s["image"], s["face_score"], s["borrowed_from"] = scenes[near]["image"], \
                    scenes[near]["face_score"], near
                s["motion"] = False
        for i in talk_scenes(len(scenes)):  # kendi görseli olan ve ~10 sn'ye sığan sahneler konuşur
            s = scenes[i]
            if "borrowed_from" not in s and local_frames(s["duration"] + montage.PAD) <= LOCAL_MAX_FRAMES:
                s["talk"] = s["motion"] = True
        low_voice = [round(s["voice_score"], 2) for s in scenes
                     if s.get("voice_score") is not None and s["voice_score"] < settings.voice_similarity_min]
        _set_scenes(p, scenes)
        p.info = {**(p.info or {}), "voice_warnings": low_voice}
        p.stage = "clips" if any(s["motion"] for s in scenes) else "montage"
        vs.event(db, cid, "short_assets_ready", f"{len(with_image)}/{len(scenes)} sahne görseli yüz kontrolünden "
                 f"geçti; ses hazır", jid)


def assets_failed(db: Session, cid: str, run: dict, reason: str) -> None:
    for jid in run.get("job_ids", []):
        p = db.get(models.VideoPlan, jid)
        if p and p.stage == "assets_running":
            _fail(db, p, f"Sahne görselleri/ses üretilemedi: {reason}")


# ---------- klipler ----------
def clip_face_check(db: Session, cid: str, clip: Path) -> tuple[bool, dict]:
    minimum = vs.threshold(db, cid)
    with tempfile.TemporaryDirectory() as d:
        frames = montage.frames(clip, Path(d))
        scores = [vs.score_image(db, cid, f.read_bytes()).score for f in frames]
    faced = [s for s in scores if s is not None]
    info = {"frames": len(scores), "faced": len(faced),
            "median": round(statistics.median(faced), 3) if faced else None,
            "min": round(min(faced), 3) if faced else None, "threshold": minimum}
    if len(faced) < max(2, len(scores) // 2):
        return False, {**info, "reason": "yüz çoğu karede görünmüyor"}
    ok = info["median"] >= minimum and info["min"] >= minimum - CLIP_FACE_TOLERANCE
    return ok, info if ok else {**info, "reason": "yüz klip içinde değişiyor"}


def _accept_clip(db: Session, cid: str, s: dict, clip: Path, source: str) -> None:
    ok, info = clip_face_check(db, cid, clip)
    s["clip_check"] = info
    if ok:
        s["clip"] = vs.save_media(cid, "shorts", clip.read_bytes(), "mp4")
        s["clip_status"] = f"ok_{source}"
    else:
        s["clip_status"] = "face_failed"


def _hf_paused(db: Session, cid: str) -> bool:
    st = vs.get_state(db, cid, "hf_pause") or {}
    return bool(st.get("until") and datetime.fromisoformat(st["until"]) > datetime.now(timezone.utc))


def step_clips(db: Session, p: models.VideoPlan) -> str:
    """Bir hareketli sahneyi işler (her dakika bir tane)."""
    cid = p.character_id
    scenes = [dict(s) for s in p.scenes]
    pending = [i for i, s in enumerate(scenes) if s.get("motion") and not s.get("clip_status")]
    if not pending:
        p.stage = "animate" if any(s.get("clip_status") == "kaggle" for s in scenes) else "montage"
        return p.stage
    if vs.gpu.is_local():  # bütün klipler tek seferde bu makinede üretilir; Hugging Face kotası gerekmez
        status = "kaggle" if vs.gpu.local.video_ready() else "still"
        for i in pending:
            scenes[i]["clip_status"] = status  # "kaggle": GPU sırasında bekliyor (adı eski sürümden)
        _set_scenes(p, scenes)
        return "clip"
    i = pending[0]
    s = scenes[i]
    fallback = "kaggle" if (settings.video_kaggle_fallback and vs.gpu.configured()) else "still"
    if not hfspace.configured() or _hf_paused(db, cid):
        s["clip_status"] = fallback
    else:
        with tempfile.TemporaryDirectory() as d:
            try:
                clip = hfspace.make_clip(vs.media_path(s["image"]), s["motion_prompt"],
                                         random.randint(1, 2**31 - 1), CLIP_SECONDS, Path(d) / "clip.mp4")
                _accept_clip(db, cid, s, clip, "hf")
            except hfspace.QuotaExceeded as e:
                until = datetime.now(timezone.utc) + timedelta(hours=HF_PAUSE_HOURS)
                vs.set_state(db, cid, "hf_pause", {"until": until.isoformat(), "reason": str(e)})
                vs.event(db, cid, "video_info", f"{e}; klipler {'Kaggle' if fallback == 'kaggle' else 'hareketsiz'}"
                         " yoluna geçti", p.job_id)
                s["clip_status"] = fallback
            except hfspace.SpaceError as e:
                s["clip_error"] = str(e)[:300]
                s["clip_status"] = fallback
    scenes[i] = s
    _set_scenes(p, scenes)
    return "clip"


def next_animate_task(db: Session, cid: str) -> dict | None:
    todo = plans(db, cid, "animate", MAX_SHORTS_PER_RUN)
    items = []
    for p in todo:
        for i, s in enumerate(p.scenes):
            if s.get("clip_status") == "kaggle":
                it = {"job_id": p.job_id, "scene": i, "still": "stills/" + Path(s["image"]).name,
                      "prompt": s["motion_prompt"], "negative": hfspace.NEGATIVE,
                      "seed": random.randint(1, 2**31 - 1), "frames": 121, "steps": 30}
                items.append(_local_clip(s, it) if vs.gpu.is_local() else it)
    size = LOCAL_SIZE if vs.gpu.is_local() else (480, 832)
    return {"mode": "animate", "items": items, "size": list(size)} if items else None


def _local_clip(s: dict, it: dict) -> dict:
    """Yerel klip sahne süresi kadar üretilir (yavaşlatma gerekmez); konuşan sahneye sesi de verilir."""
    it["frames"] = min(local_frames(s["duration"] + montage.PAD), LOCAL_MAX_FRAMES)
    if s.get("talk"):
        it["audio"] = "lines/" + Path(s["audio"]).name
        it["prompt"] = (f"{s['visual']}. She looks into the camera and speaks Turkish in a warm, natural voice, "
                        f"lips moving in sync with her words: \"{s['say']}\". Subtle head movement and blinking, "
                        "steady handheld smartphone shot.")
    return it


def animate_assets(db: Session, cid: str) -> dict[str, list[Path]]:
    paths = [vs.media_path(s["image"]) for st in ("animate",) for p in plans(db, cid, st)
             for s in p.scenes if s.get("clip_status") == "kaggle"]
    lines = [vs.media_path(s["audio"]) for p in plans(db, cid, "animate") for s in p.scenes
             if s.get("clip_status") == "kaggle" and s.get("talk")]
    return {k: v for k, v in (("stills", paths), ("lines", lines)) if v}


def animate_started(db: Session, cid: str, task: dict) -> None:
    for jid in {it["job_id"] for it in task["items"]}:
        p = db.get(models.VideoPlan, jid)
        if p:
            p.stage = "animate_running"


def process_animate(db: Session, cid: str, res: dict, out: Path, run: dict) -> None:
    got = {(it["job_id"], it["scene"]): out / it["file"] for it in res.get("items", [])
           if (out / it["file"]).exists()}
    for jid in set(run.get("job_ids", [])):
        p = db.get(models.VideoPlan, jid)
        if p is None or p.stage != "animate_running":
            continue
        scenes = [dict(s) for s in p.scenes]
        for i, s in enumerate(scenes):
            if s.get("clip_status") == "kaggle":
                if (jid, i) in got:
                    _accept_clip(db, cid, s, got[(jid, i)], "kaggle")
                else:
                    s["clip_status"] = "still"
        _set_scenes(p, scenes)
        p.stage = "montage"


def animate_failed(db: Session, cid: str, run: dict, reason: str) -> None:
    for jid in set(run.get("job_ids", [])):
        p = db.get(models.VideoPlan, jid)
        if p and p.stage == "animate_running":
            _set_scenes(p, [{**s, "clip_status": "still"} if s.get("clip_status") == "kaggle" else s
                            for s in p.scenes])
            p.stage = "montage"
            vs.event(db, cid, "video_info", f"Klipler üretilemedi, hareketsiz sahne kullanılacak: {reason[:300]}",
                     jid)


# ---------- montaj ----------
def step_montage(db: Session, p: models.VideoPlan) -> None:
    cid = p.character_id
    job = db.get(models.ContentJob, p.job_id)
    scenes = []
    for s in p.scenes:
        scenes.append(montage.Scene(
            duration=float(s.get("duration") or 2.0) + montage.PAD, image=vs.media_path(s["image"]),
            clip=vs.media_path(s["clip"]) if s.get("clip") else None,
            audio=vs.media_path(s["audio"]) if s.get("audio") else None, text=s["say"], words=s.get("words")))
    label = "Yapay zekâ ile üretildi" if (vs.dna(db, cid).get("disclosure") or {}).get("ai_label") else ""
    photo = product.pick(db, job) if job else None
    work = Path(tempfile.mkdtemp(prefix="short-"))
    try:
        out = work / "short.mp4"
        if photo:  # ürün sahnesi: markanın gerçek fotoğrafı, yapay zekâ görseli değil
            shown = scenes[product.scene_index(job, photo, p.scenes)]
            shown.image, shown.clip = work / "product.jpg", None
            shown.image.write_bytes(product.scene_image(photo))
        info = montage.render(scenes, out, work / "w", label, ads.label(job.sponsor) if job else "")
        url = vs.save_media(cid, "videos", out.read_bytes(), "mp4")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    face = min(float(s.get("face_score") or 0) for s in p.scenes)
    voice_scores = [s["voice_score"] for s in p.scenes if s.get("voice_score") is not None]
    meta = {**info, "product": product.meta(job, photo) if photo else None,
            "sponsor": job.sponsor if job else "", "face_score_min": round(face, 3),
            "voice_score_min": round(min(voice_scores), 3) if voice_scores else None,
            "voice_warnings": (p.info or {}).get("voice_warnings", []), "title": p.title,
            "clip_sources": [s.get("clip_status") for s in p.scenes if s.get("motion")]}
    db.add(models.Asset(character_id=cid, job_id=p.job_id, kind="video", url=url, meta=meta))
    p.stage = "done"
    p.info = {**(p.info or {}), **meta}
    if job:
        job.face_score = face
        job.status = "awaiting_approval"
        product.set_note(db, job)
    vs.event(db, cid, "short_ready", f"{info['duration']:.0f} sn, {info['clips']} klip", p.job_id)


def tick(db: Session, cid: str = "yephiel") -> dict:
    """Sunucu tarafındaki video adımlarını ilerletir: her çağrıda bir klip ya da bir montaj."""
    for p in plans(db, cid, "clips", 1):
        r = step_clips(db, p)
        db.commit()
        return {"state": r, "job_id": p.job_id}
    for p in plans(db, cid, "montage", 1):
        try:
            step_montage(db, p)
        except (montage.MontageError, OSError, KeyError) as e:
            _fail(db, p, f"Montaj olmadı: {e}")
        db.commit()
        return {"state": "montage", "job_id": p.job_id}
    return {"state": "idle"}


def status(db: Session, cid: str) -> dict:
    rows = db.scalars(select(models.VideoPlan).where(models.VideoPlan.character_id == cid)
                      .order_by(models.VideoPlan.job_id.desc()).limit(10)).all()
    return {"plans": [{"job_id": p.job_id, "stage": p.stage, "title": p.title, "scenes": len(p.scenes),
                       "error": (p.info or {}).get("error")} for p in rows],
            "hf_video": hfspace.configured(), "hf_pause": vs.get_state(db, cid, "hf_pause"),
            "kaggle_fallback": settings.video_kaggle_fallback, "ffmpeg": montage.available()}


def register() -> None:
    """Video adımlarını ücretsiz GPU sırasına bağlar (uygulama açılırken bir kez)."""
    if voice.next_task not in vs.EXTRA_TASKS:
        vs.EXTRA_TASKS.extend([voice.next_task, next_assets_task, next_animate_task])
        vs.EXTRA_ASSETS.extend([voice.assets, animate_assets])
    vs.EXTRA_STARTED.update({"voice_candidates": voice.started, "short": assets_started,
                             "animate": animate_started})
    vs.EXTRA_PROCESSORS.update({"voice_candidates": voice.process, "short": process_assets,
                                "animate": process_animate})
    vs.EXTRA_FAILED.update({"voice_candidates": voice.failed, "short": assets_failed,
                            "animate": animate_failed})
