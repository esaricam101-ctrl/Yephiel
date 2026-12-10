"""Faz 5 testleri: kalite kontrol, öğrenme, trend, strateji, oto pilot ve bekçi.
Metin modeli ve internet kaynakları taklit edilir (gerçek bir servise istek gitmez)."""
import dataclasses
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import models
from app.agents import autopilot, learning, quality, strategy, trend
from app.ai import text as text_ai
from app.db import SessionLocal, engine
from app.main import app
from app.visual import service as vs

H = {"Authorization": "Bearer test-token"}
GOOD = "SENARYO: Karaköy'de sabah, elinde kahve.\nAÇIKLAMA: Günaydın İstanbul ☕ #karaköy #istanbul #sabah"


@pytest.fixture(scope="module")
def c():
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)
    with TestClient(app) as client:
        yield client
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)


class FakeAI:
    """Editör (kalite) çağrılarına puan, diğerlerine sıradaki cevabı verir."""

    def __init__(self, drafts, score=8):
        self.drafts, self.score, self.prompts = list(drafts), score, []

    def __call__(self, prompt, system=""):
        self.prompts.append(prompt)
        if "editör" in system.lower() or "Titiz" in system:
            return json.dumps({"score": self.score, "issues": [] if self.score >= 6 else ["Türkçe bozuk"]}), "groq"
        return (self.drafts.pop(0) if len(self.drafts) > 1 else self.drafts[0]), "gemini"


def use_ai(monkeypatch, fake):
    monkeypatch.setattr(text_ai, "providers", lambda: ["gemini:test"])
    monkeypatch.setattr(text_ai, "generate", fake)


def test_quality_rules():
    d = {"personality": {"never": ["siyaset", "sağlık tavsiyesi", "sahte ürün iddiası"]}}
    assert quality.rule_issues(d, "", "Güzel bir gün #istanbul #kahve") == []
    issues = quality.rule_issues(d, "Seçim günü herkes oy versin", "Ben gerçek bir insanım")
    text = " ".join(issues)
    assert "siyaset" in text and "inkâr" in text and "hashtag" in text
    assert "Açıklama boş" in quality.rule_issues(d, "x", "")
    assert any("Çok fazla" in i for i in quality.rule_issues(d, "", " ".join(f"#t{i}" for i in range(12))))


def test_draft_is_rewritten_until_quality_passes(c, monkeypatch):
    fake = FakeAI(["SENARYO: Seçim sabahı.\nAÇIKLAMA: Sandığa gidin", GOOD])
    use_ai(monkeypatch, fake)
    j = c.post("/api/jobs", json={"topic": "Karaköy kahvesi"}, headers=H).json()
    out = c.post(f"/api/jobs/{j['id']}/draft", headers=H).json()
    assert out["status"] == "scripted" and "#karaköy" in out["caption"] and not out["note"]
    # 2. yazımda geri bildirim verildi
    assert any("sorunlar vardı" in p for p in fake.prompts)
    with SessionLocal() as db:
        revs = db.query(models.QualityReview).filter_by(job_id=j["id"]).order_by(models.QualityReview.id).all()
        assert [r.ok for r in revs] == [False, True] and revs[1].score == 8
    assert c.get(f"/api/quality/{j['id']}", headers=H).json()["last"]["ok"] is True
    # hep kötü: 3 denemeden sonra uyarıyla onaya gider
    use_ai(monkeypatch, FakeAI([GOOD], score=3))
    j2 = c.post("/api/jobs", json={"topic": "x"}, headers=H).json()
    out = c.post(f"/api/jobs/{j2['id']}/draft", headers=H).json()
    assert out["status"] == "scripted" and out["note"].startswith("⚠️ Kalite")
    r = c.post(f"/api/jobs/{j2['id']}/review", headers=H).json()
    assert r["ok"] is False and r["score"] == 3


def _published(db, cid, fmt, hour, views, days_ago=3, platform="instagram", topic="kahve"):
    when = datetime.now(timezone.utc) - timedelta(days=days_ago)
    local = when.astimezone(learning.TZ).replace(hour=hour, minute=0)
    job = models.ContentJob(character_id=cid, format=fmt, topic=topic, status="published", platforms=[platform])
    db.add(job)
    db.flush()
    p = models.Post(character_id=cid, job_id=job.id, platform=platform, status="published", external_id=f"x{job.id}",
                    published_at=local.astimezone(timezone.utc))
    db.add(p)
    db.flush()
    db.add(models.Metric(character_id=cid, platform=platform, kind="post", post_id=p.id, views=views, likes=views // 10))
    return job


def test_learning_moves_schedule_to_best_hour(c, monkeypatch):
    with SessionLocal() as db:
        for i in range(4):
            _published(db, "yephiel", "short", 20, 5000, topic="balat sokakları")
            _published(db, "yephiel", "short", 18, 1000, topic="kadıköy pazarı")
            _published(db, "yephiel", "photo", 9, 800, topic="sabah kahvesi")
        db.commit()
    r = c.post("/api/learning/run", json={"actor": "telegram"}, headers=H).json()
    assert r["samples"] >= 12 and r["hours"]["short"] == 20 and r["hours"]["photo"] == 9
    assert "balat" in r["strong_words"] and "kahvesi" in r["weak_words"] and "pazarı" not in r["strong_words"]
    assert "en iyi gün" in r["text"]
    # takvim: öğrenilen saat (keşif kapalıyken)
    monkeypatch.setattr(learning, "EXPLORE", 0.0)
    with SessionLocal() as db:
        assert learning.hour_for(db, "yephiel", "short") == (20, False)
    monkeypatch.setattr(learning, "EXPLORE", 1.0)
    with SessionLocal() as db:
        h, explore = learning.hour_for(db, "yephiel", "short", random.Random(1))
        assert explore and h in (17, 18, 22, 23) and h in learning.ALLOWED_HOURS


def test_trend_selection_filters_unsuitable(c, monkeypatch):
    rss = ("<rss><channel><title>Trends</title><item><title>Seçim sonuçları</title></item>"
           "<item><title>İlk kar yağdı</title></item><item><title><![CDATA[Simit &amp; çay]]></title></item>"
           "</channel></rss>")

    def handler(req):
        assert req.url.host == "trends.google.com" and req.url.params["geo"] == "TR"
        return httpx.Response(200, text=rss)

    pick = [{"n": 2, "topic": "İlk kar", "angle": "karlı Galata'da sıcak çikolata", "format": "short", "fit": 9},
            {"n": 1, "topic": "Seçim", "angle": "-", "format": "photo", "fit": 2},
            {"n": 4, "topic": "Benim trendim", "angle": "vapurda", "format": "photo", "fit": 8}]
    use_ai(monkeypatch, lambda p, s="": (json.dumps(pick, ensure_ascii=False), "groq"))
    monkeypatch.setattr(trend, "settings", dataclasses.replace(trend.settings, google_trends=True))
    assert c.post("/api/trends", json={"text": "Vapur sefası"}, headers=H).status_code == 201
    with SessionLocal() as db, httpx.Client(transport=httpx.MockTransport(handler)) as client:
        raw, status = trend.gather(db, "yephiel", client)
        assert [r["text"] for r in raw] == ["Vapur sefası", "Seçim sonuçları", "İlk kar yağdı", "Simit & çay"]
        assert status["google"] == 3 and "kapalı" in status["youtube"]
        res = trend.refresh(db, "yephiel", "test", client)
    assert [i["topic"] for i in res["items"]] == ["İlk kar", "Benim trendim"]
    assert res["items"][1]["source"] == "google"  # n=4 -> ham listedeki 4. konu
    t = c.get("/api/trends", headers=H).json()
    assert t["manual"][0]["text"] == "Vapur sefası" and len(t["selected"]["items"]) == 2
    # model yoksa: sadece senin girdiklerin
    monkeypatch.setattr(text_ai, "providers", lambda: [])
    with SessionLocal() as db, httpx.Client(transport=httpx.MockTransport(handler)) as client:
        res = trend.refresh(db, "yephiel", "test", client)
    assert [i["topic"] for i in res["items"]] == ["Vapur sefası"]


def test_strategy_note_and_plan_use_it(c, monkeypatch):
    note = {"summary": "Balat videoları iyi gidiyor.", "goal": "Video izlenmesini artırmak",
            "focus": ["Balat", "akşam videoları"], "avoid": ["pazar"], "experiments": ["soru ile başla", "a", "b"],
            "mix": {"short": 20, "photo": 1, "carousel": 2}}
    use_ai(monkeypatch, lambda p, s="": (json.dumps(note, ensure_ascii=False), "gemini"))
    st = c.post("/api/strategy", json={"actor": "telegram"}, headers=H).json()
    assert st["mix"] == {"short": 7, "photo": 3, "carousel": 2} and len(st["experiments"]) == 2
    assert c.get("/api/strategy", headers=H).json()["strategy"]["goal"] == "Video izlenmesini artırmak"
    assert strategy.clean_mix({"short": 7, "photo": 7, "carousel": 3}) == {"short": 7, "photo": 7, "carousel": 0}
    # İçerik ajanı: strateji + öğrenilen saat plana girer
    seen = {}
    items = [{"day": d, "format": "short", "topic": f"Gün {d}"} for d in range(1, 8)] + \
            [{"day": d, "format": "photo", "topic": f"Foto {d}"} for d in range(1, 4)]

    def plan_ai(p, s=""):
        seen["prompt"] = p
        return json.dumps(items), "groq"

    use_ai(monkeypatch, plan_ai)
    monkeypatch.setattr(learning, "EXPLORE", 0.0)
    plan = c.post("/api/plan/week", json={"actor": "test"}, headers=H).json()
    assert "7 'short', 3 'photo', 2 'carousel'" in seen["prompt"] and "Video izlenmesini artırmak" in seen["prompt"]
    assert "Vapur sefası" in seen["prompt"]  # trend ipucu (son seçim)
    shorts = [p for p in plan if p["format"] == "short"]
    assert all(datetime.fromisoformat(p["scheduled_at"]).hour == 20 for p in shorts)
    # model yoksa kurallarla
    monkeypatch.setattr(text_ai, "providers", lambda: [])
    with SessionLocal() as db:
        st = strategy.weekly(db, "yephiel", "test")
    assert st["provider"] == "kurallar" and st["mix"]["short"] == 7


def test_autopilot_daily_weekly_and_toggle(c, monkeypatch):
    use_ai(monkeypatch, FakeAI([GOOD]))
    r = c.post("/api/autopilot/daily/photo", json={"actor": "n8n"}, headers=H).json()
    assert len(r) == 1 and r[0]["character_id"] == "yephiel" and r[0]["quality"]["ok"]
    job = c.get(f"/api/jobs/{r[0]['job_id']}", headers=H).json()
    assert job["status"] == "awaiting_approval" and "Görselsiz" in job["note"]  # LoRA/GPU yok: metin onaya
    again = c.post("/api/autopilot/daily/photo", json={}, headers=H).json()
    assert again[0]["skipped"] == "bugün zaten yapıldı"
    # video: hazır değil (GPU/ses yok) -> hata kaydedilir, sunucu düşmez
    v = c.post("/api/autopilot/daily/short", json={}, headers=H).json()[0]
    assert "error" in v
    st = c.get("/api/autopilot", headers=H).json()
    assert st["enabled"] and st["daily_runs"]["short"]["result"]["error"]
    # kapat: günlük adımlar atlanır
    c.post("/api/autopilot/toggle", json={"on": False}, headers=H)
    assert c.post("/api/autopilot/weekly", json={}, headers=H).json()[0]["skipped"] == "oto pilot kapalı"
    c.post("/api/autopilot/toggle", json={"on": True}, headers=H)
    # haftalık döngü: her adım çalışır, biri düşse de diğerleri devam eder
    items = [{"day": d, "format": f, "topic": f"Gün {d} {f}"} for d in range(1, 8) for f in ("short", "photo")]
    use_ai(monkeypatch, lambda p, s="": (json.dumps(items), "groq"))
    w = c.post("/api/autopilot/weekly", json={"actor": "n8n"}, headers=H).json()[0]
    assert list(w["steps"]) == ["istatistik", "rapor", "öğrenme", "trend", "strateji", "plan"]
    assert w["steps"]["plan"].endswith("içerik") and w["steps"]["strateji"] == "kurallar"
    assert c.post("/api/autopilot/weekly", json={}, headers=H).json()[0]["skipped"] == "bu hafta zaten yapıldı"
    ev = [e["action"] for e in c.get("/api/events?limit=200", headers=H).json()]
    assert "weekly_loop" in ev and "strategy_ready" in ev and "learned" in ev


def test_watchdog(c, monkeypatch):
    old = datetime.now(timezone.utc) - timedelta(days=3)
    with SessionLocal() as db:
        waiting = models.ContentJob(character_id="yephiel", format="photo", status="awaiting_approval",
                                    platforms=["instagram"], updated_at=old, created_at=old)
        stuck = models.ContentJob(character_id="yephiel", format="photo", status="image_queued",
                                  platforms=["instagram"], updated_at=old, created_at=old)
        scripted = models.ContentJob(character_id="yephiel", format="photo", status="scripted", caption="a #b",
                                     platforms=["instagram"], updated_at=old, created_at=old)
        db.add_all([waiting, stuck, scripted])
        db.commit()
        ids = waiting.id, stuck.id, scripted.id
    # ertesi gün 13:00: günlük adımlar n8n'den gelmemiş -> bekçi telafi eder
    tomorrow = datetime.now(autopilot.TZ).replace(hour=13, minute=0) + timedelta(days=1)
    if tomorrow.weekday() == 6:
        tomorrow += timedelta(days=1)
    monkeypatch.setattr(autopilot, "local_now", lambda: tomorrow)
    use_ai(monkeypatch, FakeAI([GOOD]))
    r = c.post("/api/autopilot/watchdog", json={"character_id": "yephiel"}, headers=H).json()[0]
    acts = " | ".join(r["actions"])
    assert "görsel kapatıldı" in acts and "görsel adımına itildi" in acts and "onay hatırlatması" in acts
    assert "günlük photo telafi" in acts and "günlük short telafi" in acts
    assert c.get(f"/api/jobs/{ids[1]}", headers=H).json()["status"] == "failed"
    assert c.get(f"/api/jobs/{ids[2]}", headers=H).json()["status"] == "awaiting_approval"
    # ikinci tur: hatırlatma ve telafi tekrar etmez
    r2 = c.post("/api/autopilot/watchdog", json={"character_id": "yephiel"}, headers=H).json()[0]
    assert "onay hatırlatması" not in r2["actions"] and not any("telafi" in a for a in r2["actions"])
    ev = [e["action"] for e in c.get("/api/events?limit=200", headers=H).json()]
    assert "approval_reminder" in ev and "autopilot_catchup" in ev
    with SessionLocal() as db:
        assert vs.get_state(db, "yephiel", "daily_runs")["photo"]["date"] == tomorrow.date().isoformat()
