"""Faz 2 testleri: yüz kapısı (gerçek model) ve ücretsiz GPU sırası (Kaggle taklit edilir)."""
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ai import face_gate
from app.db import SessionLocal, engine
from app.main import app
from app.visual import kaggle, service

H = {"Authorization": "Bearer test-token"}
ROOT = Path(__file__).resolve().parents[2]
REFS = ROOT / "character" / "references"
GOOD = REFS / "ref-04-teras-boy.jpg"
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


class FakeKaggle:
    """Kaggle yerine geçer: gönderilen işi 'çalıştırır', istenen görselleri çıktı olarak verir."""

    def __init__(self, images, fail=False):
        self.images = list(images)
        self.fail = fail
        self.tasks, self.uploads = [], []
        self.state = "idle"

    def install(self, mp):
        mp.setattr(kaggle, "configured", lambda: True)
        mp.setattr(kaggle, "upload_assets", lambda paths, lora, first_time, extra=None:
                   self.uploads.append(([p.name for p in paths], lora is not None, first_time)))
        mp.setattr(kaggle, "dataset_ready", lambda: True)
        mp.setattr(kaggle, "push", self.push)
        mp.setattr(kaggle, "status", lambda: self.state)
        mp.setattr(kaggle, "fetch_output", self.fetch)

    def push(self, task):
        self.tasks.append(task)
        self.state = "running"

    def _img(self, i):
        return self.images[i % len(self.images)]

    def fetch(self, dest):
        task = self.tasks[-1]
        res = {"mode": task["mode"], "items": [], "ok": not self.fail}
        if self.fail:
            res["error"] = "CUDA out of memory"
        elif task["mode"] == "candidates":
            for i, it in enumerate(task["items"]):
                shutil.copy(self._img(i), dest / f"cand_{i}.jpg")
                res["items"].append({**it, "file": f"cand_{i}.jpg"})
        elif task["mode"] == "generate":
            n = 0
            for it in task["items"]:
                for k, seed in enumerate(it["seeds"]):
                    name = f"job{it['job_id']}_{k}.jpg"
                    shutil.copy(self._img(n), dest / name)
                    n += 1
                    res["items"].append({"job_id": it["job_id"], "seed": seed, "file": name})
        elif task["mode"] == "train":
            (dest / "yephiel.safetensors").write_bytes(b"lora")
            res["items"].append({"file": "yephiel.safetensors", "images": 6})
        (dest / "result.json").write_text(json.dumps(res))
        res["_dir"] = str(dest)
        return res

    def run(self, c):
        """Bir GPU işini baştan sona yürütür (başlat + bitir)."""
        r1 = c.post("/api/gpu/tick", headers=H).json()
        self.state = "complete"
        r2 = c.post("/api/gpu/tick", headers=H).json()
        return r1, r2


@needs_model
def test_face_gate_separates_yephiel_from_other_face():
    refs = sorted(REFS.glob("*.jpg"))
    core = [p for p in refs if p != GOOD]
    same = face_gate.face_similarity(GOOD.read_bytes(), core).score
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
    assert s["gpu_configured"] is False and s["cost_usd"] == 0 and s["base_references"] == 5
    assert s["training_set"] == 0  # depodaki görseller eğitime girmez; set Mac'teki özel klasörde
    j = c.post("/api/jobs", json={"topic": "Karaköy"}, headers=H).json()
    r = c.post(f"/api/jobs/{j['id']}/image", headers=H)
    assert r.status_code == 409 and "Kaggle" in r.json()["detail"]
    assert c.post("/api/gpu/tick", headers=H).json()["state"] == "not_configured"
    assert c.get("/api/visual/status").status_code == 401


def test_prepare_without_lora_sends_text_only(c):
    j = c.post("/api/jobs", json={"topic": "Cihangir"}, headers=H).json()
    r = c.post(f"/api/jobs/{j['id']}/prepare", headers=H).json()
    assert r["queued"] is False and "Görselsiz" in r["note"]
    assert c.get(f"/api/jobs/{j['id']}", headers=H).json()["status"] == "awaiting_approval"


@needs_model
def test_full_free_pipeline(c, monkeypatch, private_refs):
    fake = FakeKaggle([GOOD, OTHER])
    fake.install(monkeypatch)

    # LoRA yokken görsel sıraya girmez
    j = c.post("/api/jobs", json={"topic": "Boğaz"}, headers=H).json()
    r = c.post(f"/api/jobs/{j['id']}/image", headers=H)
    assert r.status_code == 409 and "LoRA" in r.json()["detail"]

    # 1) adaylar: önce veri seti yüklenir, sonra GPU işi; başka yüz sana hiç gösterilmez
    assert c.post("/api/references/candidates", json={"count": 4}, headers=H).status_code == 202
    assert c.post("/api/gpu/tick", headers=H).json()["state"] == "uploading_assets"
    assert fake.uploads[-1][2] is True  # ilk yükleme: veri seti oluşturulur
    r1, r2 = fake.run(c)
    assert r1 == {"state": "started", "mode": "candidates"} and r2["state"] == "finished"
    assert not [n for n in fake.uploads[-1][0] if n.startswith("ref-")]
    assert fake.tasks[-1]["edit_references"] == []  # adlar sette yoksa runner ilk 4 görseli kullanır
    cands = c.get("/api/references", headers=H).json()
    assert [x["status"] for x in cands] == ["candidate", "auto_rejected", "candidate", "auto_rejected"]
    for x in c.get("/api/references?status=candidate", headers=H).json():
        c.post(f"/api/references/{x['id']}/approve", json={"actor": "telegram"}, headers=H)
    assert c.get("/api/visual/status", headers=H).json()["training_set"] == 6

    # 2) eğitim: set küçükse durur; force ile sıraya girer; set değiştiği için veri seti güncellenir
    r = c.post("/api/lora/train", json={}, headers=H)
    assert r.status_code == 409 and "en az" in r.json()["detail"]
    assert c.post("/api/lora/train", json={"force": True}, headers=H).json()["images"] == 6
    assert c.post("/api/gpu/tick", headers=H).json()["state"] == "uploading_assets"
    names, has_lora, first = fake.uploads[-1]
    assert len(names) == 6 and not [x for x in names if x.startswith("ref-")] and not has_lora and not first
    fake.run(c)
    assert fake.tasks[-1]["mode"] == "train" and fake.tasks[-1]["trigger"] == "yphl woman"
    assert fake.tasks[-1]["captions"] == {"yeni-02-topuz.jpg": "hair tied in a low bun"}
    st = c.get("/api/visual/status", headers=H).json()
    assert st["lora"]["images"] == 6 and st["gpu_run"] is None
    assert service.lora_file("yephiel").read_bytes() == b"lora"
    assert c.get("/media/../private/yephiel/yephiel.safetensors").status_code == 404

    # 3+4) üretim: 4 görselden yüzü tutanların en iyisi onaya gider
    assert c.post(f"/api/jobs/{j['id']}/image", json={"actor": "telegram"}, headers=H).json()["queued"]
    assert c.post("/api/gpu/tick", headers=H).json()["state"] == "uploading_assets"  # LoRA yüklenir
    assert fake.uploads[-1][1] is True
    fake.run(c)
    gen = fake.tasks[-1]
    assert gen["mode"] == "generate" and len(gen["items"][0]["seeds"]) == 4
    assert "yphl woman" in gen["items"][0]["prompt"]
    job = c.get(f"/api/jobs/{j['id']}", headers=H).json()
    assert job["status"] == "awaiting_approval" and job["face_score"] >= 0.62
    assert c.get(job["image_url"]).status_code == 200

    # hiç tutmazsa onaya gitmez
    fake.images = [OTHER]
    j2 = c.post("/api/jobs", json={"topic": "Kadıköy"}, headers=H).json()
    c.post(f"/api/jobs/{j2['id']}/image", headers=H)
    fake.run(c)
    j2 = c.get(f"/api/jobs/{j2['id']}", headers=H).json()
    assert j2["status"] == "failed" and "Yüz eşleşmedi" in j2["note"]

    # GPU işi çökerse iş "failed" olur ve hata geçmişe yazılır (bot sana iletir)
    fake.fail, fake.images = True, [GOOD]
    j3 = c.post("/api/jobs", json={"topic": "Moda"}, headers=H).json()
    c.post(f"/api/jobs/{j3['id']}/image", headers=H)
    fake.run(c)
    assert c.get(f"/api/jobs/{j3['id']}", headers=H).json()["status"] == "failed"
    errs = [e for e in c.get("/api/events", headers=H).json() if e["action"] == "visual_error"]
    assert "CUDA out of memory" in errs[0]["detail"]
    fake.fail = False

    # telefondan elle yüz kontrolü
    r = c.post("/api/face/score", content=GOOD.read_bytes(), headers=H).json()
    assert r["passes"] is True and r["faces"] == 1

    # günlük akış: LoRA varken görsel sıraya girer
    j4 = c.post("/api/jobs", json={"topic": "Bebek"}, headers=H).json()
    assert c.post(f"/api/jobs/{j4['id']}/prepare", headers=H).json()["queued"] is True

    # test partisi (j4 ile aynı GPU işinde üretilir)
    r = c.post("/api/test-batch", json={"count": 2}, headers=H)
    assert r.status_code == 202
    fake.run(c)
    assert len(fake.tasks[-1]["items"]) == 3
    rep = c.get("/api/test-batch/report", headers=H).json()
    assert rep["total"] == 2 and rep["by_status"] == {"awaiting_approval": 2}

    # maliyet yok
    assert c.get("/api/summary", headers=H).json()["month_cost_usd"] == 0


def test_calibration_endpoint(c):
    r = c.post("/api/face/calibrate", headers=H).json()
    assert "threshold" in r and "current" in r


def test_runner_task_is_embedded(tmp_path):
    code = kaggle.runner_path().read_text()
    assert "__TASK_JSON__" in code
    filled = code.replace("__TASK_JSON__", json.dumps({"mode": "generate", "items": []}))
    compile(filled, "runner.py", "exec")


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


def test_private_set_replaces_public_references(c, monkeypatch, private_refs):
    monkeypatch.setattr(service.gpu, "configured", lambda: True)
    with SessionLocal() as db:
        own = service.private_reference_paths("yephiel")
        assert len(own) == 4 and service.training_paths(db, "yephiel")[:4] == own
        assert service.gate_reference_paths(db, "yephiel")[:4] == own
        shutil.rmtree(private_refs)
        assert len(service.own_reference_paths(db, "yephiel")) == 5  # set yoksa kapı eski görsellerle çalışır
        monkeypatch.setattr(service, "approved_reference_assets", lambda *a: [])
        for ask in (lambda: service.request_candidates(db, "yephiel", 4, "t"),
                    lambda: service.request_training(db, "yephiel", 100, True, "t")):
            with pytest.raises(service.VisualError, match="Eğitim seti boş"):
                ask()
