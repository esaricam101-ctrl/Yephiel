"""Mac mini (yerel GPU) hattı: gerçek mac/runner.py ayrı süreç olarak çalışır, yalnızca modeller taklittir."""
import dataclasses
import json
import os
import shutil
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ai import text as text_ai
from app.db import SessionLocal, engine
from app.main import app
from app.video import montage, shorts, voice
from app.visual import gpu, local, service
from tests.test_video import GOOD, H, SCRIPT, needs_tools

FAKE_PYTHON = f'''#!{sys.executable}
import json, os, shutil, subprocess, sys
s = json.load(open(sys.argv[2]))
assert "TELEGRAM_BOT_TOKEN" not in os.environ
out = s["out"]
def wav(path, d):
    subprocess.run(["ffmpeg","-y","-v","error","-f","lavfi","-i",f"sine=f=220:d={{d}}","-ar","48000",path],check=True)
if "images" in s:
    assert s["lora"] is None or os.path.exists(s["lora"])
    for im in s["images"]:
        shutil.copy({str(GOOD)!r}, os.path.join(out, im["file"]))
    rep = [im["file"] for im in s["images"]]
else:
    rep = {{}}
    for ln in s["lines"]:
        wav(os.path.join(out, ln["file"]), 1.4)
        rep[ln["file"]] = {{"duration": 1.4, "voice_score": 0.8}}
        if s["mode"] == "clone":
            assert os.path.exists(s["ref"])
            w = ln["text"].split()
            rep[ln["file"]]["words"] = [[x, round(i*1.4/len(w),3), round((i+1)*1.4/len(w),3)]
                                        for i, x in enumerate(w)]
json.dump(rep, open(s["report"], "w"))
'''
FAKE_LTX = f'''#!{sys.executable}
import json, os, subprocess, sys
a = sys.argv[1:]
opt = lambda n: a[a.index(n) + 1]
open(os.path.join(os.environ["YEPHIEL_TOOLS"], "ltx.log"), "a").write(json.dumps(a) + "\\n")
assert os.path.exists(opt("--image")) and (int(opt("-f")) - 1) % 8 == 0
subprocess.run(["ffmpeg","-y","-v","error","-loop","1","-framerate","24","-i",opt("--image"),"-frames:v",opt("-f"),
                "-vf","scale=352:-2","-pix_fmt","yuv420p",opt("-o")],check=True)
'''
FAKE_TRAIN = f'''#!{sys.executable}
import json, os, sys, zipfile
c = json.load(open(sys.argv[2]))
n = [f for f in os.listdir(c["data"]) if not f.endswith(".txt")]
assert n and all(os.path.exists(os.path.join(c["data"], os.path.splitext(f)[0] + ".txt")) for f in n)
cap = {{f: open(os.path.join(c["data"], f)).read() for f in os.listdir(c["data"]) if f.endswith(".txt")}}
json.dump(cap, open(os.path.join(os.environ["YEPHIEL_TOOLS"], "captions.json"), "w"))
d = os.path.join(c["checkpoint"]["output_path"], "checkpoints"); os.makedirs(d)
for k, body in ((10, b"eski"), (20, b"lora")):
    with zipfile.ZipFile(os.path.join(d, f"{{k:07d}}_checkpoint.zip"), "w") as z:
        z.writestr(f"{{k:07d}}_adapter.safetensors", body)
'''


def tool(path: Path, code: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code)
    path.chmod(0o755)


@pytest.fixture()
def tools(tmp_path, monkeypatch):
    t = tmp_path / "tools"
    tool(t / "image/bin/python", FAKE_PYTHON)
    tool(t / "voice/bin/python", FAKE_PYTHON)
    tool(t / "image/bin/mflux-train", FAKE_TRAIN)
    tool(t / "ltx/.venv/bin/ltx-2-mlx", FAKE_LTX)
    s = dataclasses.replace(local.settings, gpu_backend="local", local_tools_dir=str(t), ollama_url="")
    monkeypatch.setattr(gpu, "settings", s)
    monkeypatch.setattr(local, "settings", s)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "gizli")
    shutil.rmtree(local.root(), ignore_errors=True)
    yield t
    local.cancel()
    shutil.rmtree(local.root(), ignore_errors=True)


@pytest.fixture()
def c(tools):
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)
    with TestClient(app) as client:
        yield client
    shutil.rmtree(service.lora_file("yephiel").parent, ignore_errors=True)
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)


def wait(want="complete", seconds=60):
    end = time.time() + seconds
    while local.status() == "running" and time.time() < end:
        time.sleep(0.1)
    assert local.status() == want, local.log_tail()


def run_gpu(c, mode):
    r = c.post("/api/gpu/tick", headers=H).json()
    assert r == {"state": "started", "mode": mode}
    wait()
    assert c.post("/api/gpu/tick", headers=H).json() == {"state": "finished", "mode": mode}


@needs_tools
def test_local_pipeline_from_training_to_talking_video(c, tools, monkeypatch, private_refs):
    assert c.get("/health").json()["image_gpu"] is True
    # LoRA eğitimi: son kontrol noktası alınır
    assert c.post("/api/lora/train", json={"steps": 100, "force": True}, headers=H).status_code == 202
    run_gpu(c, "train")
    assert service.lora_file("yephiel").read_bytes() == b"lora"
    captions = json.loads((tools / "captions.json").read_text())
    assert captions["yeni-02-topuz.txt"] == "yphl woman, hair tied in a low bun"
    assert captions["yeni-01-on-yuz.txt"] == "yphl woman, photo of a woman"

    # ses adayları
    c.post("/api/voice/candidates", json={"count": 2}, headers=H)
    run_gpu(c, "voice_candidates")
    cand = c.get("/api/voice/candidates?status=candidate", headers=H).json()
    c.post(f"/api/voice/{cand[0]['id']}/select", json={}, headers=H)
    assert voice.ref_file("yephiel").exists()

    # video: iki sahne konuşur (ilk ve son), klipler bu makinede üretilir
    monkeypatch.setattr(text_ai, "providers", lambda: ["gemini:test"])
    monkeypatch.setattr(text_ai, "generate", lambda p, s="": (json.dumps(SCRIPT, ensure_ascii=False), "gemini"))
    j = c.post("/api/jobs", json={"topic": "Karaköy", "format": "short"}, headers=H).json()
    assert c.post(f"/api/jobs/{j['id']}/short", json={}, headers=H).json()["queued"]
    run_gpu(c, "short")
    task = json.loads((local.work_dir() / "task.json").read_text())
    assert task["size"] == [704, 1280]
    front = ["facing the camera directly" in s["prompt"] for s in task["items"][0]["scenes"]]
    assert front == [True, False, False, True]
    c.post("/api/video/tick", headers=H)
    c.post("/api/video/tick", headers=H)
    run_gpu(c, "animate")
    calls = [json.loads(x) for x in (tools / "ltx.log").read_text().splitlines()]
    assert [a[0] for a in calls] == ["a2v", "generate", "a2v"]
    plan = c.get(f"/api/jobs/{j['id']}/plan", headers=H).json()
    assert [s.get("clip_status") for s in plan["scenes"]] == ["ok_kaggle", None, "ok_kaggle", "ok_kaggle"]
    c.post("/api/video/tick", headers=H)
    job = c.get(f"/api/jobs/{j['id']}", headers=H).json()
    assert job["status"] == "awaiting_approval" and job["video_url"], job


def test_dead_or_failed_run_is_reported(c, tools, private_refs):
    tool(tools / "image/bin/python", "#!/bin/sh\necho model bozuk >&2\nexit 3\n")
    c.post("/api/references/candidates", json={"count": 1}, headers=H)
    if not service.face_gate.models_available():
        pytest.skip("yüz modeli yok")
    assert c.post("/api/gpu/tick", headers=H).json()["state"] == "started"
    wait()  # runner hatayı result.json ile bildirir
    assert "model bozuk" in local.log_tail()
    c.post("/api/gpu/tick", headers=H)
    ev = [e for e in c.get("/api/events", headers=H).json() if e["action"] == "visual_error"]
    assert ev and "kod 3" in ev[0]["detail"] and "model bozuk" in ev[0]["detail"]


def test_cancel_stops_the_whole_process_group(tools):
    tool(tools / "image/bin/python", "#!/bin/sh\nsleep 60\n")
    local.upload_assets([GOOD], None, False)
    local.push({"mode": "candidates", "items": [{"prompt": "x", "seed": 1}]})
    assert local.status() == "running" and gpu.busy()
    with pytest.raises(local.LocalError):
        local.push({"mode": "candidates", "items": []})  # aynı anda iki iş belleğe sığmaz
    local.cancel()
    wait("error", 10)
    assert not gpu.busy()
    with pytest.raises(local.LocalError):
        local.fetch_output(Path("/yok"))


def test_reused_pid_is_not_mistaken_for_our_run(tools):
    local.work_dir().mkdir(parents=True)
    (local.work_dir() / "run.json").write_text(json.dumps({"pid": os.getpid(), "born": "Mon Jan 1 00:00:00 2024"}))
    assert local.status() == "error"
    local.cancel()  # başkasının sürecine dokunmaz (dokunsaydı test süreci ölürdü)


def test_frames_and_talk_scenes(tools):
    assert shorts.local_frames(5.0) == 121 and shorts.local_frames(5.01) == 129
    assert shorts.talk_scenes(7) == [0, 6]
    assert shorts.talk_scenes(1) == [0]


def test_ollama_goes_last_while_gpu_is_busy(monkeypatch):
    monkeypatch.setattr(text_ai, "settings", dataclasses.replace(
        text_ai.settings, gemini_api_key="k", ollama_url="http://x", text_local_first=True))
    monkeypatch.setattr(text_ai, "local_busy", [lambda: False])
    assert [p.split(":")[0] for p in text_ai.providers()] == ["ollama", "gemini"]
    text_ai.local_busy[0] = lambda: True
    assert [p.split(":")[0] for p in text_ai.providers()] == ["gemini", "ollama"]


# ---------- altyazı ve ses ----------
def test_align_keeps_script_words_and_uses_heard_times():
    heard = [["Boğaza", 0.0, 0.5], ["karşı", 0.6, 1.0], ["yürüdük", 1.6, 2.0]]
    got = montage.align("Boğaz'a karşı kısa bir yürüyüş", heard, 2.0)
    assert [w for w, _, _ in got] == ["Boğaz'a", "karşı", "kısa", "bir", "yürüyüş"]
    assert got[0][1:] == (0.0, 0.5) and got[1][1:] == (0.6, 1.0)
    assert got[2][1] == 1.0 and abs(got[-1][2] - 2.0) < 1e-6
    assert all(a <= b for _, a, b in got) and all(x[2] <= y[1] + 1e-9 for x, y in zip(got, got[1:], strict=False))
    assert montage.align("tek kelime", [], 1.0)[-1][2] == pytest.approx(1.0)


def test_word_cues_highlight_one_word_at_a_time():
    sc = montage.Scene(1.35, GOOD, text="Günaydın {İstanbul}", words=[["günaydın", 0.0, 0.5], ["istanbul", 0.5, 1.0]])
    cues = montage.cues([montage.Scene(1.0, GOOD, text="Selam"), sc])
    assert cues[1][:2] == (1.0, 1.5) and cues[2][:2] == (1.5, 2.0)
    assert cues[1][2].startswith(montage.HIGHLIGHT + "Günaydın{\\r}") and "(İstanbul)" in cues[1][2]


@needs_tools
def test_loudness_is_normalised(tmp_path):
    src = tmp_path / "quiet.wav"
    montage.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=300:d=6", "-af", "volume=0.05",
                 "-ar", "48000", str(src)])
    out = tmp_path / "out.wav"
    montage.audio_track([montage.Scene(6.0, GOOD, audio=src)], out)

    def level(p):
        import subprocess
        r = subprocess.run(["ffmpeg", "-i", str(p), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True)
        return float(r.stderr.rsplit("I:", 1)[1].split("LUFS")[0])
    assert level(src) < -30 and abs(level(out) + 14) < 1.5


def test_schema_adds_missing_column(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, inspect, text

    from app import db as dbm
    e = create_engine(f"sqlite:///{tmp_path}/eski.db")
    with e.begin() as conn:
        conn.execute(text("CREATE TABLE content_jobs (id INTEGER PRIMARY KEY)"))
        conn.execute(text("INSERT INTO content_jobs (id) VALUES (1)"))
    monkeypatch.setattr(dbm, "engine", e)
    dbm.create_schema()
    dbm.create_schema()
    assert "sponsor" in {c["name"] for c in inspect(e).get_columns("content_jobs")}
    with e.connect() as conn:
        assert conn.execute(text("SELECT sponsor FROM content_jobs")).scalar() == ""


def test_session_uses_wal(c):
    from sqlalchemy import text
    with SessionLocal() as db:
        assert db.execute(text("PRAGMA journal_mode")).scalar() == "wal"
