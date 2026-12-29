"""Reklam güvenliği: ibare, yasaklı ürün, kişisel deneyim iddiası, platform işaretleri."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import models
from app.agents import ads, quality
from app.db import SessionLocal, engine
from app.main import app
from app.publish import service as publish_service

H = {"Authorization": "Bearer test-token"}


@pytest.fixture()
def c():
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)
    with TestClient(app) as client:
        yield client
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)


def test_rules():
    assert ads.issues("", "denedim, bira") == []
    assert ads.issues("Kahve Dükkanı", "Biraz mola: kumaş, kumaral saç, birazdan, 50 metre rakım.") == []
    assert "deneyim" in ads.issues("Marka", "Bu kremi DENEDİM")[0]
    assert "ürün" in ads.issues("Süper Bahis", "Hemen katıl")[0]
    assert "ürün" in ads.issues("Marka", "Soğuk biralar")[0]
    assert ads.with_label("X", "Merhaba").startswith("Reklam · X\n\n")
    assert ads.with_label("X", ads.with_label("X", "Merhaba")).count("Reklam") == 1
    assert ads.prompt_rules("") == "" and "X" in ads.prompt_rules("X")
    assert any("deneyim" in i for i in quality.rule_issues({}, "bizzat kullandım", "a #b", "Marka"))


def _job(status, caption, sponsor="", video_meta=None):
    with SessionLocal() as db:
        j = models.ContentJob(character_id="yephiel", format="short" if video_meta is not None else "photo",
                              platforms=["instagram"], topic="t", caption=caption, sponsor=sponsor, status=status)
        db.add(j)
        db.flush()
        db.add(models.Asset(character_id="yephiel", job_id=j.id, kind="video" if video_meta is not None else "image",
                            url="/media/x", meta=video_meta or {}))
        if video_meta is not None:
            db.add(models.VideoPlan(job_id=j.id, character_id="yephiel", stage="done", title="t", scenes=[], info={}))
        db.commit()
        return j.id


def test_bad_ad_cannot_be_approved_into_publishing(c):
    jid = _job("awaiting_approval", "Bu çayı denedim, harika #çay", "Çay Evi")
    r = c.post(f"/api/jobs/{jid}/approve", json={}, headers=H).json()
    assert r["status"] == "awaiting_approval" and "deneyim" in r["note"]


def test_good_ad_is_scheduled_with_label(c):
    jid = _job("awaiting_approval", "Yeni sezon çayları geldi #çay")
    r = c.post(f"/api/jobs/{jid}/sponsor", json={"sponsor": " Çay  Evi "}, headers=H).json()
    assert r["sponsor"] == "Çay Evi" and r["ad_issues"] == [] and r["remaking_video"] is False
    assert c.post(f"/api/jobs/{jid}/approve", json={}, headers=H).json()["status"] == "scheduled"
    with SessionLocal() as db:
        job = db.get(models.ContentJob, jid)
        cap = publish_service.caption_for(db, job)
        assert cap.startswith("Reklam · Çay Evi\n\n") and "Yapay zekâ" in cap
        assert publish_service.media_for(db, job).sponsored
    assert c.post(f"/api/jobs/{jid}/sponsor", json={"sponsor": "B"}, headers=H).status_code == 409


def test_finished_video_is_remade_with_the_label(c):
    jid = _job("awaiting_approval", "Yeni #çay", video_meta={})
    r = c.post(f"/api/jobs/{jid}/sponsor", json={"sponsor": "Çay Evi"}, headers=H).json()
    assert r["remaking_video"] and r["status"] == "video_queued"


def test_video_without_current_label_is_blocked(c):
    jid = _job("awaiting_approval", "Yeni #çay", "Çay Evi", video_meta={"sponsor": ""})
    r = c.post(f"/api/jobs/{jid}/approve", json={}, headers=H).json()
    assert r["status"] == "awaiting_approval" and "ibaresi" in r["note"]
