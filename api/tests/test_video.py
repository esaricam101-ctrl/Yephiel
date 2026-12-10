"""Faz 3 testleri: ses kimliği, Shorts hattı (Kaggle ve Hugging Face taklit edilir, FFmpeg gerçek),
haftalık plan, kör Türkçe metin testi."""
import dataclasses
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ai import face_gate
from app.ai import text as text_ai
from app.db import SessionLocal, engine
from app.main import app
from app.video import content, hfspace, montage, shorts, voice
from app.visual import kaggle, service

H = {"Authorization": "Bearer test-token"}
ROOT = Path(__file__).resolve().parents[2]
GOOD = ROOT / "character" / "references" / "ref-04-teras-boy.jpg"
OTHER = Path(__file__).parent / "fixtures" / "baska-yuz.jpg"

needs_tools = pytest.mark.skipif(not (face_gate.models_available() and montage.available()),
                                 reason="yüz modeli veya ffmpeg yok")


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def wav(path: Path, seconds: float, freq: int = 220):
    ff("-f", "lavfi", "-i", f"sine=f={freq}:d={seconds}", "-ar", "48000", str(path))


def clip_from(img: Path, path: Path, seconds: float = 2.0):
    ff("-loop", "1", "-framerate", "12", "-i", str(img), "-t", str(seconds), "-pix_fmt", "yuv420p", str(path))


SCRIPT = {
    "title": "Karaköy sabahı",
    "caption": "Günaydın İstanbul ☕ #karaköy #istanbul #sabah",
    "scenes": [
        {"say": "Günaydın! Bugün seni Karaköy'e götürüyorum.", "visual": "she smiles at a cafe table",
         "motion": True, "motion_prompt": "she turns to the camera and smiles"},
        {"say": "Önce sıcacık bir kahve.", "visual": "close-up holding a coffee cup", "motion": False},
        {"say": "Sonra Boğaz'a karşı kısa bir yürüyüş.", "visual": "walking by the waterfront",
         "motion": True, "motion_prompt": "she walks slowly toward the camera"},
        {"say": "Sen sabahları ne yaparsın? Yorumlara yaz!", "visual": "waving at the camera", "motion": True,
         "motion_prompt": "she waves"},
    ],
}


class FakeGPU:
    """Kaggle yerine geçer (Faz 2 + Faz 3 görevleri)."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.tasks, self.uploads = [], []
        self.state = "idle"
        self.bad_scene = 1  # bu sahnenin görselleri başka yüz -> komşu sahnenin görseli kullanılmalı

    def install(self, mp):
        mp.setattr(kaggle, "configured", lambda: True)
        mp.setattr(kaggle, "upload_assets", lambda paths, lora, first_time, extra=None:
                   self.uploads.append({"refs": len(paths), "lora": lora is not None,
                                        "extra": {k: [p.name for p in v] for k, v in (extra or {}).items()}}))
        mp.setattr(kaggle, "dataset_ready", lambda: True)
        mp.setattr(kaggle, "push", self.push)
        mp.setattr(kaggle, "status", lambda: self.state)
        mp.setattr(kaggle, "fetch_output", self.fetch)

    def push(self, task):
        json.dumps(task)  # Kaggle'a gidecek görev JSON'a çevrilebilmeli
        self.tasks.append(task)
        self.state = "running"

    def fetch(self, dest):
        task = self.tasks[-1]
        res = {"mode": task["mode"], "items": [], "ok": True}
        if task["mode"] == "voice_candidates":
            for i, it in enumerate(task["items"]):
                wav(dest / f"v{i}.wav", 3.0, 200 + i * 20)
                res["items"].append({**it, "file": f"v{i}.wav", "duration": 3.0})
        elif task["mode"] == "short":
            assert task["voice"]["ref"] == "voice/yephiel-voice.wav" and task["size"] == [720, 1280]
            for it in task["items"]:
                for sc in it["scenes"]:
                    for k, seed in enumerate(sc["seeds"]):
                        name = f"j{it['job_id']}_{sc['idx']}_{k}.jpg"
                        shutil.copy(OTHER if sc["idx"] == self.bad_scene else GOOD, dest / name)
                        res["items"].append({"kind": "image", "job_id": it["job_id"], "scene": sc["idx"],
                                             "seed": seed, "file": name})
                for ln in it["lines"]:
                    name = f"j{it['job_id']}_l{ln['idx']}.wav"
                    wav(dest / name, 1.0 + ln["idx"] * 0.2)
                    res["items"].append({"kind": "audio", "job_id": it["job_id"], "line": ln["idx"], "file": name,
                                         "duration": 1.0 + ln["idx"] * 0.2, "voice_score": 0.81})
        elif task["mode"] == "animate":
            for it in task["items"]:
                name = f"clip{it['scene']}.mp4"
                clip_from(OTHER, dest / name)  # yüzü tutmayan klip: atılmalı
                res["items"].append({"kind": "clip", "job_id": it["job_id"], "scene": it["scene"], "file": name})
        (dest / "result.json").write_text(json.dumps(res))
        res["_dir"] = str(dest)
        return res

    def run(self, c):
        r1 = c.post("/api/gpu/tick", headers=H).json()
        if r1["state"] == "uploading_assets":
            r1 = c.post("/api/gpu/tick", headers=H).json()
        self.state = "complete"
        r2 = c.post("/api/gpu/tick", headers=H).json()
        self.state = "idle"
        return r1, r2


@pytest.fixture(scope="module")
def c():
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)
    with TestClient(app) as client:
        yield client
    shutil.rmtree(service.lora_file("yephiel").parent, ignore_errors=True)  # diğer test dosyaları temiz başlasın
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)


def test_parse_script_limits_motion_and_cleans():
    raw = "Tamam işte:\n```json\n" + json.dumps(SCRIPT, ensure_ascii=False) + "\n```"
    p = shorts.parse_script(raw, clips=2)
    assert len(p["scenes"]) == 4 and [s["motion"] for s in p["scenes"]] == [True, False, True, False]
    with pytest.raises(shorts.ShortError):
        shorts.parse_script("JSON yok", 2)
    with pytest.raises(shorts.ShortError):
        shorts.parse_script(json.dumps({"scenes": [SCRIPT["scenes"][0]]}), 2)


def test_subtitle_cues_follow_audio():
    scenes = [montage.Scene(2.35, GOOD, text="Günaydın! Bugün seni Karaköy'e götürüyorum."),
              montage.Scene(1.35, GOOD, text="Kahve")]
    cues = montage.cues(scenes)
    assert cues[0][0] == 0 and abs(cues[-2][1] - 2.0) < 0.01  # ilk cümle sesin bittiği yerde biter
    assert cues[-1] == (2.35, 2.35 + 1.0, "Kahve")
    assert all(len(t) <= 24 for _, _, t in cues)


def test_think_tags_removed():
    assert text_ai.clean("<think>uzun düşünce</think>\n Merhaba ") == "Merhaba"


def test_short_needs_voice_and_lora(c):
    j = c.post("/api/jobs", json={"topic": "Karaköy"}, headers=H).json()
    r = c.post(f"/api/jobs/{j['id']}/short", json={}, headers=H)
    assert r.status_code == 409 and "Kaggle" in r.json()["detail"]
    r = c.post(f"/api/jobs/{j['id']}/short", json={"soft": True, "actor": "n8n"}, headers=H).json()
    assert r["queued"] is False
    assert any(e["action"] == "video_error" for e in c.get("/api/events", headers=H).json())


@needs_tools
def test_voice_and_short_pipeline(c, monkeypatch, tmp_path):
    gpu = FakeGPU(tmp_path)
    gpu.install(monkeypatch)
    with SessionLocal() as db:  # Faz 2 bitmiş gibi: LoRA hazır
        service.set_state(db, "yephiel", "lora", {"images": 25})
        db.commit()
    service.lora_file("yephiel").parent.mkdir(parents=True, exist_ok=True)
    service.lora_file("yephiel").write_bytes(b"lora")

    # ses seçilmeden video olmaz
    j = c.post("/api/jobs", json={"topic": "Karaköy sabahı", "format": "short"}, headers=H).json()
    r = c.post(f"/api/jobs/{j['id']}/short", json={}, headers=H)
    assert r.status_code == 409 and "ses" in r.json()["detail"]

    # 1) aday sesler -> birini seç
    assert c.post("/api/voice/candidates", json={"count": 4}, headers=H).status_code == 202
    r1, r2 = gpu.run(c)
    assert r1 == {"state": "started", "mode": "voice_candidates"} and r2["state"] == "finished"
    assert len({it["description"] for it in gpu.tasks[-1]["items"]}) == 4
    cands = c.get("/api/voice/candidates?status=candidate", headers=H).json()
    assert len(cands) == 4 and c.get(cands[0]["url"]).status_code == 200
    sel = c.post(f"/api/voice/{cands[2]['id']}/select", json={"actor": "telegram"}, headers=H).json()
    assert sel["asset_id"] == cands[2]["id"] and voice.ref_file("yephiel").exists()
    assert c.get("/api/voice/status", headers=H).json()["voice"]["asset_id"] == cands[2]["id"]

    # 2) senaryo (ücretsiz metin AI taklidi) + sıraya koyma
    monkeypatch.setattr(text_ai, "providers", lambda: ["gemini:test"])
    monkeypatch.setattr(text_ai, "generate", lambda p, s="": (json.dumps(SCRIPT, ensure_ascii=False), "gemini"))
    q = c.post(f"/api/jobs/{j['id']}/short", json={"actor": "telegram"}, headers=H).json()
    assert q["queued"] and q["scenes"] == 4
    job = c.get(f"/api/jobs/{j['id']}", headers=H).json()
    assert job["status"] == "video_queued" and "#karaköy" in job["caption"] and "🎬" in job["script"]

    # 3) sahne görselleri + ses (Kaggle). Ses referansı veri setine eklenir.
    gpu.run(c)
    assert gpu.uploads[-1]["extra"] == {"voice": ["yephiel-voice.wav"]} and gpu.uploads[-1]["lora"]
    task = gpu.tasks[-1]
    assert task["mode"] == "short" and "yphl woman" in task["items"][0]["scenes"][0]["prompt"]
    assert [ln["text"] for ln in task["items"][0]["lines"]][0].startswith("Günaydın")
    plan = c.get(f"/api/jobs/{j['id']}/plan", headers=H).json()
    assert plan["stage"] == "clips"
    s = plan["scenes"]
    assert s[1]["borrowed_from"] in (0, 2) and s[1]["motion"] is False  # yüzü tutmayan sahne
    assert all(x["face_score"] >= 0.62 and x["audio"] for x in s)
    assert sum(x["motion"] for x in s) == 3

    # 4) klipler: ilki Hugging Face'ten gelir; ikincisinde kota dolar -> kalanlar Kaggle yoluna
    calls = []

    def fake_clip(image, prompt, seed, seconds, dest):
        calls.append(prompt)
        if len(calls) == 1:
            clip_from(GOOD, dest)
            return dest
        raise hfspace.QuotaExceeded("kota doldu")

    monkeypatch.setattr(hfspace, "configured", lambda: True)
    monkeypatch.setattr(hfspace, "make_clip", fake_clip)
    for _ in range(4):
        c.post("/api/video/tick", headers=H)
    plan = c.get(f"/api/jobs/{j['id']}/plan", headers=H).json()
    st = [x.get("clip_status") for x in plan["scenes"]]
    assert st == ["ok_hf", None, "kaggle", "kaggle"] and plan["stage"] == "animate" and len(calls) == 2
    assert plan["scenes"][0]["clip_check"]["median"] >= 0.62

    # 5) yedek klipler Kaggle'da; yüzü tutmayan klip atılır (hareketsiz sahne kalır)
    gpu.run(c)
    assert gpu.tasks[-1]["mode"] == "animate" and len(gpu.tasks[-1]["items"]) == 2
    assert len(gpu.uploads[-1]["extra"]["stills"]) >= 1
    plan = c.get(f"/api/jobs/{j['id']}/plan", headers=H).json()
    assert plan["stage"] == "montage"
    assert [x.get("clip_status") for x in plan["scenes"]] == ["ok_hf", None, "face_failed", "face_failed"]

    # 6) montaj -> onaya düşer
    c.post("/api/video/tick", headers=H)
    job = c.get(f"/api/jobs/{j['id']}", headers=H).json()
    assert job["status"] == "awaiting_approval" and job["video_url"], job
    assert c.get(job["video_url"]).status_code == 200
    info = c.get(f"/api/jobs/{j['id']}/plan", headers=H).json()["info"]
    expected = sum(1.0 + i * 0.2 + montage.PAD for i in range(4))
    assert abs(info["duration"] - expected) < 0.3 and info["clips"] == 1
    # Faz 4: onay = yayın planı (video olduğu için Instagram/Facebook/YouTube/TikTok sırasına girer)
    assert c.post(f"/api/jobs/{j['id']}/approve", json={}, headers=H).json()["status"] == "scheduled"


def test_week_plan_and_daily(c, monkeypatch):
    items = [{"day": d, "format": f, "topic": f"Gün {d} {f}"} for d in range(1, 8) for f in ("short", "photo")]
    monkeypatch.setattr(text_ai, "generate", lambda p, s="": ("Plan:\n" + json.dumps(items), "groq"))
    r = c.post("/api/plan/week", json={"actor": "telegram"}, headers=H)
    assert r.status_code == 201 and len(r.json()) == 14
    # bugün için planlı short yoksa yenisi açılır
    d = c.post("/api/daily/short", json={}, headers=H).json()
    assert d["format"] == "short" and d["topic"] == ""
    assert c.post("/api/daily/xyz", json={}, headers=H).status_code == 400


def test_blind_text_test(c, monkeypatch):
    monkeypatch.setattr(text_ai, "has_key", lambda p: p in ("gemini", "groq"))
    monkeypatch.setattr(content, "settings", dataclasses.replace(
        content.settings, text_test_candidates="gemini:g1,groq:q1,openrouter:o1"))
    monkeypatch.setattr(text_ai, "call", lambda cand, p, s="": f"{cand} yazdı: {p[:10]}")
    with SessionLocal() as db:
        r = content.start_test(db, "yephiel", "telegram", background=False)
    assert r["candidates"] == 2 and r["tasks"] == 10
    t = c.get("/api/text-test", headers=H).json()
    assert t["status"] == "voting" and len(t["tasks"]) == 10
    assert all("candidate" not in o for o in t["tasks"][0]["outputs"])  # kör: model adı gizli
    for task in t["tasks"]:  # hep Groq'un yazdığını seç
        letter = next(o["letter"] for o in task["outputs"] if o["text"].startswith("groq"))
        r = c.post("/api/text-test/vote", json={"test_id": t["id"], "index": task["index"], "letter": letter},
                   headers=H)
        assert r.status_code == 200
    done = r.json()
    assert done["status"] == "done" and done["result"]["order"][0] == "groq:q1"
    assert text_ai.preferred()[0] == "groq:q1"
    text_ai.set_preferred([])
