"""Faz 2 testleri: yüz kapısı (gerçek model) ve görsel hattı (fal.ai taklit edilir, para harcanmaz)."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import models
from app.ai import face_gate
from app.db import SessionLocal, engine
from app.main import app
from app.visual import fal, service

H = {"Authorization": "Bearer test-token"}
ROOT = Path(__file__).resolve().parents[2]
REFS = ROOT / "character" / "references"
OTHER = Path(__file__).parent / "fixtures" / "baska-yuz.jpg"

needs_model = pytest.mark.skipif(not face_gate.models_available(),
                                 reason="yüz modeli yok (scripts/get_face_models.sh models)")


@pytest.fixture(scope="module")
def c():
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)
    with TestClient(app) as client:
        yield client
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)


class FakeFal:
    """fal.ai yerine geçer: istenen sırayla görsel 'üretir'."""

    def __init__(self, images: list[Path]):
        self.images = list(images)
        self.calls = []

    def install(self, mp):
        mp.setattr(fal, "configured", lambda: True)
        mp.setattr(fal, "upload", lambda data, ct, name: f"https://fal.test/{name}")
        mp.setattr(fal, "text_to_image", self.t2i)
        mp.setattr(fal, "edit_with_references", self.edit)
        mp.setattr(fal, "download", lambda url: Path(url.removeprefix("file://")).read_bytes())
        mp.setattr(fal, "submit_training", lambda url, trig, steps: "req-123")
        mp.setattr(fal, "training_status", lambda trainer, rid: (
            "done", {"lora_file": {"url": "https://fal.test/yephiel.safetensors"}}))

    def _next(self):
        p = self.images.pop(0) if len(self.images) > 1 else self.images[0]
        return {"images": [{"url": f"file://{p}"}], "has_nsfw_concepts": [False]}

    def t2i(self, prompt, lora_url, seed=None, lora_scale=1.0):
        self.calls.append(("t2i", prompt, lora_url))
        return self._next()

    def edit(self, prompt, urls, seed=None):
        self.calls.append(("edit", prompt, urls))
        return self._next()


@needs_model
def test_face_gate_separates_yephiel_from_other_face():
    refs = sorted(REFS.glob("*.jpg"))
    core = [p for p in refs if not p.name.startswith("ref-04")]
    same = face_gate.face_similarity((REFS / "ref-04-teras-boy.jpg").read_bytes(), core).score
    other = face_gate.face_similarity(OTHER.read_bytes(), refs).score
    assert same >= 0.62, same
    assert other < 0.5, other


@needs_model
def test_no_face_fails_gate():
    import cv2
    import numpy as np
    _, buf = cv2.imencode(".jpg", np.full((400, 400, 3), 200, np.uint8))
    r = face_gate.face_similarity(buf.tobytes(), sorted(REFS.glob("*.jpg")))
    assert r.score is None and face_gate.passes(r.score, 0.6) is False


def test_threshold_suggestion_needs_enough_data():
    assert face_gate.suggest_threshold([(0.8, True)], 0.62)["enough_data"] is False
    samples = [(0.7 + i / 100, True) for i in range(8)] + [(0.3, False), (0.45, False), (0.58, False)]
    r = face_gate.suggest_threshold(samples, 0.62)
    assert r["enough_data"] and 0.58 < r["threshold"] <= 0.7 and r["kept_ratio"] == 1.0


def test_status_and_errors_without_keys(c):
    s = c.get("/api/visual/status", headers=H).json()
    assert s["fal_configured"] is False and s["preset"] == "klein3" and s["base_references"] == 5
    assert s["training_set"] == 4  # ref-01 eğitime girmez
    j = c.post("/api/jobs", json={"topic": "Karaköy"}, headers=H).json()
    r = c.post(f"/api/jobs/{j['id']}/image", headers=H)
    assert r.status_code == 409 and "FAL_KEY" in r.json()["detail"]
    assert c.get("/api/visual/status").status_code == 401


@needs_model
def test_full_pipeline(c, monkeypatch):
    other, good = OTHER, REFS / "ref-04-teras-boy.jpg"
    fake = FakeFal([good, other, good, good, good] * 4)
    fake.install(monkeypatch)

    # LoRA yokken üretim yapılmaz
    j = c.post("/api/jobs", json={"topic": "Boğaz"}, headers=H).json()
    r = c.post(f"/api/jobs/{j['id']}/image", headers=H)
    assert r.status_code == 409 and "LoRA" in r.json()["detail"]

    # 1) adaylar: biri başka yüz -> sana hiç gösterilmez
    r = c.post("/api/references/candidates", json={"count": 3}, headers=H)
    assert r.status_code == 202
    cands = c.get("/api/references", headers=H).json()
    assert [x["status"] for x in cands] == ["candidate", "auto_rejected", "candidate"]
    for x in c.get("/api/references?status=candidate", headers=H).json():
        assert c.post(f"/api/references/{x['id']}/approve", json={"actor": "telegram"},
                      headers=H).json()["status"] == "approved"
    assert c.get("/api/visual/status", headers=H).json()["training_set"] == 6

    # 2) eğitim: set küçükse durur, force ile başlar, kontrolde LoRA kaydedilir
    r = c.post("/api/lora/train", json={}, headers=H)
    assert r.status_code == 409 and "en az" in r.json()["detail"]
    r = c.post("/api/lora/train", json={"force": True, "steps": 1000}, headers=H)
    assert r.status_code == 202 and r.json()["images"] == 6
    assert c.post("/api/lora/check", headers=H).json()["state"] == "done"
    st = c.get("/api/visual/status", headers=H).json()
    assert st["lora"]["url"].endswith(".safetensors") and st["lora_training"] is None

    # 3+4) üretim: ilk deneme başka yüz -> reddedilir, ikincisi geçer, onaya düşer
    fake.images = [other, good]
    r = c.post(f"/api/jobs/{j['id']}/image", json={"actor": "telegram"}, headers=H).json()
    assert r["ok"] and r["attempts"] == 2 and r["face_score"] >= 0.62
    job = c.get(f"/api/jobs/{j['id']}", headers=H).json()
    assert job["status"] == "awaiting_approval" and job["image_url"].startswith("/media/")
    assert c.get(job["image_url"]).status_code == 200
    assert "yphl woman" in fake.calls[-1][1]

    # hep başka yüz -> 3 denemeden sonra hata, onaya gitmez
    fake.images = [other]
    j2 = c.post("/api/jobs", json={"topic": "Kadıköy"}, headers=H).json()
    r = c.post(f"/api/jobs/{j2['id']}/image", headers=H).json()
    assert r["ok"] is False and r["attempts"] == 3
    assert c.get(f"/api/jobs/{j2['id']}", headers=H).json()["status"] == "failed"

    # maliyet kaydı: 3 aday + eğitim + 5 görsel
    with SessionLocal() as db:
        provs = [e.provider for e in db.query(models.CostEntry).all()]
    assert provs.count("fal:nano-banana-edit") == 3 and provs.count("fal:klein3") == 5

    # telefondan elle yüz kontrolü (para harcamaz)
    r = c.post("/api/face/score", content=good.read_bytes(), headers=H).json()
    assert r["passes"] is True and r["faces"] == 1

    # test partisi
    fake.images = [good]
    r = c.post("/api/test-batch", json={"count": 2}, headers=H)
    assert r.status_code == 202
    rep = c.get("/api/test-batch/report", headers=H).json()
    assert rep["total"] == 2 and rep["by_status"] == {"awaiting_approval": 2}


@needs_model
def test_budget_stops_paid_calls(c, monkeypatch):
    FakeFal([REFS / "ref-04-teras-boy.jpg"]).install(monkeypatch)
    c.post("/api/costs", json={"provider": "x", "usd": 39.99}, headers=H)
    j = c.post("/api/jobs", json={"topic": "Moda"}, headers=H).json()
    r = c.post(f"/api/jobs/{j['id']}/image", headers=H)
    assert r.status_code == 402
    assert c.post("/api/references/candidates", json={"count": 5}, headers=H).status_code == 402


def test_calibration_endpoint(c):
    r = c.post("/api/face/calibrate", headers=H).json()
    assert "threshold" in r and "current" in r


def test_media_path_and_state_roundtrip():
    with SessionLocal() as db:
        service.set_state(db, "yephiel", "x", {"a": 1})
        db.commit()
        assert service.get_state(db, "yephiel", "x") == {"a": 1}
        service.set_state(db, "yephiel", "x", None)
        db.commit()
        assert service.get_state(db, "yephiel", "x") is None
    url = service.save_media("yephiel", "t", b"abc")
    assert service.media_path(url).read_bytes() == b"abc"


def test_prepare_without_lora_sends_text_only(c):
    j = c.post("/api/jobs", json={"topic": "Cihangir"}, headers=H).json()
    r = c.post(f"/api/jobs/{j['id']}/prepare", headers=H).json()
    assert r["ok"] and r["image_url"] is None and "Görselsiz" in r["note"]
    assert c.get(f"/api/jobs/{j['id']}", headers=H).json()["status"] == "awaiting_approval"
