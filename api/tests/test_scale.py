"""Faz 6 testleri: yeni karakter, yüz referansı, karakterlere göre ayrım, GPU sırası, gelir, yedek/taşıma."""
import io
import json
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import models
from app.ai import face_gate
from app.ai import text as text_ai
from app.db import SessionLocal, engine
from app.main import app
from app.scale import revenue
from app.visual import kaggle
from app.visual import routes as visual_routes
from app.visual import service as vs

H = {"Authorization": "Bearer test-token"}
ROOT = Path(__file__).resolve().parents[2]
REF = ROOT / "character" / "references" / "ref-03-bogaz-kafe.jpg"
REF2 = ROOT / "character" / "references" / "ref-04-teras-boy.jpg"
OTHER = Path(__file__).parent / "fixtures" / "baska-yuz.jpg"
DESIGN = {"gender_word": "woman", "age_range": "22-26", "location": "Kadıköy", "tone": "neşeli, meraklı",
          "values": ["müzik", "kahve"], "extra_never": ["kumar"], "prompt_en": "a 24 year old woman with short black hair",
          "hair": "kısa siyah", "eyes": "ela", "skin": "açık", "style": "spor şık", "settings": ["Moda sahili"],
          "voice": "enerjik genç kadın sesi", "sample_text": "Selam, ben Mira!"}


@pytest.fixture(scope="module")
def c():
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)
    with TestClient(app) as client:
        yield client
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)


def test_create_character(c, monkeypatch):
    monkeypatch.setattr(text_ai, "providers", lambda: ["gemini:test"])
    monkeypatch.setattr(text_ai, "generate", lambda p, s="": (json.dumps(DESIGN, ensure_ascii=False), "gemini"))
    r = c.post("/api/characters", json={"id": "mira", "name": "Mira", "description": "Kadıköy'de müzisyen"}, headers=H)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["look"]["trigger"] == "mirak woman" and d["location"] == "Kadıköy"
    assert d["disclosure"]["ai_label"] is True and "siyaset" in d["personality"]["never"]
    assert "kumar" in d["personality"]["never"] and d["platforms"]["instagram"]["auto_publish"]
    assert c.post("/api/characters", json={"id": "mira"}, headers=H).status_code == 409
    assert c.post("/api/characters", json={"id": "Bad Id!"}, headers=H).status_code == 409
    ov = {x["id"]: x for x in c.get("/api/characters/overview", headers=H).json()}
    assert set(ov) == {"yephiel", "mira"} and ov["mira"]["references"] == 0
    # sabit kurallar değiştirilemez
    assert c.patch("/api/characters/mira/dna", json={"changes": {"disclosure.ai_label": False}},
                   headers=H).status_code == 409
    d = c.patch("/api/characters/mira/dna", json={"changes": {"personality.never": [], "personality.tone": "sakin"}},
                headers=H).json()
    assert d["personality"]["tone"] == "sakin" and "siyaset" in d["personality"]["never"]


@pytest.mark.skipif(not face_gate.models_available(), reason="yüz modeli yok")
def test_reference_upload(c):
    r = c.post("/api/characters/mira/references", content=REF.read_bytes(), headers=H)
    assert r.status_code == 201 and r.json()["total"] == 1 and not r.json()["ready"]
    r = c.post("/api/characters/mira/references", content=REF2.read_bytes(), headers=H).json()
    assert r["total"] == 2 and r["face_score"] > 0.5 and not r["warning"]
    r = c.post("/api/characters/mira/references", content=OTHER.read_bytes(), headers=H).json()
    assert r["warning"] and r["total"] == 3
    import cv2
    import numpy as np
    ok, buf = cv2.imencode(".jpg", np.full((200, 200, 3), 200, np.uint8))
    assert c.post("/api/characters/mira/references", content=buf.tobytes(), headers=H).status_code == 409
    # yüz ölçümü artık mira'nın referanslarına göre
    s = c.post("/api/face/score?character_id=mira", content=REF.read_bytes(), headers=H).json()
    assert s["score"] > 0.6 and s["passes"] is not None


def test_data_is_separated_per_character(c):
    a = c.post("/api/jobs", json={"character_id": "mira", "topic": "Moda'da gün batımı"}, headers=H).json()
    assert a["character_id"] == "mira"
    assert [j["id"] for j in c.get("/api/jobs?character_id=mira", headers=H).json()] == [a["id"]]
    assert a["id"] not in [j["id"] for j in c.get("/api/jobs", headers=H).json()]
    # durdurulan karakter otomatik işlere girmez
    assert c.post("/api/characters/mira/active", json={"active": False}, headers=H).json()["active"] is False
    r = c.post("/api/autopilot/weekly", json={}, headers=H).json()
    assert [x["character_id"] for x in r] == ["yephiel"]
    c.post("/api/characters/mira/active", json={"active": True}, headers=H)


def test_gpu_round_one_character_at_a_time(c, monkeypatch):
    calls = []

    def fake_tick(cid):
        calls.append((cid, kaggle.kernel_slug(), kaggle.dataset_slug()))
        return {"state": "started"} if cid == "mira" else {"state": "idle"}

    monkeypatch.setattr(visual_routes, "tick_once", fake_tick)
    monkeypatch.setattr(visual_routes, "AFTER_TICK", [])
    visual_routes._rr["i"] = 1  # sıra mira'dan başlasın
    visual_routes.gpu_round(["yephiel", "mira"])
    assert calls == [("mira", "mira-gpu", "mira-assets")]  # başladı -> bu tur başka karakter yok
    with SessionLocal() as db:
        vs.set_state(db, "mira", "gpu_run", {"mode": "generate", "started": vs.now_iso()})
        db.commit()
    calls.clear()
    visual_routes.gpu_round(["yephiel", "mira"])
    assert [x[0] for x in calls] == ["mira"]  # mira'nın işi sürerken yephiel bekler
    with SessionLocal() as db:
        vs.set_state(db, "mira", "gpu_run", None)
        db.commit()
    calls.clear()
    visual_routes._rr["i"] = 0
    visual_routes.gpu_round(["yephiel", "mira"])
    assert calls[0] == ("yephiel", "yephiel-gpu", "yephiel-assets")  # eski adlar korunur
    assert kaggle.CHARACTER.get() == "yephiel"


def test_revenue(c):
    assert revenue.parse("1500 TL sponsor Kahve markası") == {
        "amount": 1500.0, "currency": "TRY", "source": "sponsor", "note": "Kahve markası"}
    assert revenue.parse("12,5 $ youtube") == {"amount": 12.5, "currency": "USD", "source": "platform", "note": ""}
    assert revenue.parse("300 hediye çeki")["currency"] == "TRY"
    r = c.post("/api/revenue/text", json={"text": "1500 TL sponsor Kahve markası"}, headers=H)
    assert r.status_code == 201 and r.json()["source_tr"] == "Sponsorluk"
    c.post("/api/revenue", json={"amount": 20, "currency": "usd", "source": "platform"}, headers=H)
    c.post("/api/revenue?character_id=mira", json={"amount": 700, "source": "ortaklik"}, headers=H)
    s = c.get("/api/revenue", headers=H).json()
    assert s["month"]["TRY"]["total"] == 1500 and s["month"]["USD"]["by_source"] == {"platform": 20}
    assert "1500 TRY" in s["text"]
    allc = c.get("/api/revenue?all_characters=true", headers=H).json()
    assert allc["by_character"]["mira"]["TRY"]["total"] == 700
    assert c.post("/api/revenue/text", json={"text": "bedava"}, headers=H).status_code == 409
    rid = s["recent"][0]["id"]
    assert c.delete(f"/api/revenue/{rid}", headers=H).status_code == 200


def test_export_import_roundtrip(c):
    with SessionLocal() as db:
        job = models.ContentJob(character_id="mira", format="photo", topic="taşınacak", status="published",
                                platforms=["instagram"])
        db.add(job)
        db.flush()
        url = vs.save_media("mira", "images", b"fake-jpg")
        db.add(models.Asset(character_id="mira", job_id=job.id, kind="image", url=url))
        p = models.Post(character_id="mira", job_id=job.id, platform="instagram", status="published",
                        external_id="IGX", published_at=datetime.now(timezone.utc) - timedelta(days=2))
        db.add(p)
        db.flush()
        db.add(models.Metric(character_id="mira", platform="instagram", post_id=p.id, views=123))
        db.add(models.Account(character_id="mira", provider="meta", name="gizli", data={"page_token": "SECRET"}))
        vs.set_state(db, "mira", "gpu_run", {"mode": "x"})
        vs.set_state(db, "mira", "learned", {"hours": {"photo": 11}})
        db.commit()
    r = c.get("/api/export?character_id=mira&media=true", headers=H)
    assert r.status_code == 200 and r.headers["content-type"] == "application/gzip"
    pkg = r.content
    with tarfile.open(fileobj=io.BytesIO(pkg), mode="r:gz") as t:
        names = t.getnames()
        data = json.loads(t.extractfile("data.json").read())
    assert "SECRET" not in json.dumps(data) and "accounts" not in data["tables"]
    assert any(n.startswith("media/mira/images/") for n in names)
    assert not any(s["key"] == "gpu_run" for s in data["tables"]["character_state"])
    # aynı sunucuda: üzerine yazmadan olmaz
    assert c.post("/api/import", content=pkg, headers=H).status_code == 409
    # dosyayı sil, paketten geri gelsin
    vs.media_path(url).unlink()
    res = c.post("/api/import?overwrite=true", content=pkg, headers=H).json()
    assert res["character_id"] == "mira" and res["files"] >= 1 and vs.media_path(url).read_bytes() == b"fake-jpg"
    with SessionLocal() as db:
        jobs = db.query(models.ContentJob).filter_by(character_id="mira", topic="taşınacak").all()
        assert len(jobs) == 1
        post = db.query(models.Post).filter_by(job_id=jobs[0].id).one()
        assert db.query(models.Metric).filter_by(post_id=post.id).one().views == 123
        assert vs.get_state(db, "mira", "learned")["hours"]["photo"] == 11
        # bu sunucudaki hesap bağlantısı korunur (paket hesap taşımaz)
        assert db.query(models.Account).filter_by(character_id="mira").one().data["page_token"] == "SECRET"
    # bozuk paket
    assert c.post("/api/import", content=b"not a tar", headers=H).status_code == 409
    # yol kaçırma denemesi (../) dosya yazdırmaz
    bad = io.BytesIO()
    with tarfile.open(fileobj=bad, mode="w:gz") as t:
        for name, body in (("data.json", json.dumps({**data, "character": {**data["character"], "id": "evil"}})),
                           ("media/evil/../../../x.txt", "x"), ("media/other/y.txt", "y")):
            b = body.encode()
            info = tarfile.TarInfo(name)
            info.size = len(b)
            t.addfile(info, io.BytesIO(b))
    res = c.post("/api/import", content=bad.getvalue(), headers=H).json()
    assert res["character_id"] == "evil" and res["files"] == 0
