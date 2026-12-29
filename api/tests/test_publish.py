"""Faz 4 testleri: hesap bağlama, onay -> yayın, 4 platformun resmi API akışı, hatalar, analitik.
Platformların sunucuları sahte bir HTTP aktarımıyla taklit edilir (gerçek hesaba bir şey gönderilmez)."""
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app import models
from app.ai import text as text_ai
from app.config import settings
from app.db import SessionLocal, engine
from app.main import app
from app.publish import accounts, http
from app.publish import service as ps
from app.visual import service as vs

H = {"Authorization": "Bearer test-token"}
APP_KEYS = {"meta_app_id": "111", "meta_app_secret": "s1", "google_client_id": "g1", "google_client_secret": "g2",
            "tiktok_client_key": "t1", "tiktok_client_secret": "t2"}


class FakePlatforms:
    """Meta Graph, rupload, Google OAuth/YouTube ve TikTok uçlarını taklit eder."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.ig_status = ["IN_PROGRESS", "FINISHED"]
        self.fb_video_status = ["processing", "ready"]
        self.tt_status = ["PROCESSING_UPLOAD", "SEND_TO_USER_INBOX"]
        self.uploaded: dict[str, int] = {}
        self.fail_ig = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        host, path = req.url.host, req.url.path
        self.calls.append((req.method, f"{host}{path}"))
        q = dict(req.url.params)
        body = {}
        if req.content and req.headers.get("content-type", "").startswith("application/x-www-form"):
            body = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
        elif req.content and "json" in req.headers.get("content-type", ""):
            body = json.loads(req.content)
        j = httpx.Response
        if host == "graph.facebook.com":
            p = path.split("/", 2)[2]  # sürüm numarasını at
            if p == "oauth/access_token":
                return j(200, json={"access_token": "LONG" if "fb_exchange_token" in q else "SHORT"})
            if p == "me/accounts":
                assert q["access_token"] == "LONG"
                return j(200, json={"data": [
                    {"id": "P0", "name": "Başka sayfa", "access_token": "x"},
                    {"id": "P1", "name": "Yephiel", "access_token": "PAGETOK",
                     "instagram_business_account": {"id": "IG1", "username": "yephiel"}}]})
            if p == "IG1/media":
                assert body["is_ai_generated"] == "true" and "is_paid_partnership" not in body
                assert body["access_token"] == "PAGETOK" and "yephiel.test/media/" in (
                    body.get("image_url") or body.get("video_url"))
                assert "Yapay zekâ ile üretildi" in body["caption"]
                return j(200, json={"id": f"C{len(self.calls)}"})
            if p.startswith("C"):
                if self.fail_ig:
                    return j(200, json={"status_code": "ERROR", "status": "bozuk dosya"})
                return j(200, json={"status_code": self.ig_status.pop(0) if self.ig_status else "FINISHED"})
            if p == "IG1/media_publish":
                return j(200, json={"id": "IGM1"})
            if p == "IGM1":
                return j(200, json={"permalink": "https://www.instagram.com/p/abc/"})
            if p == "P1/photos":
                return j(200, json={"id": "PH1", "post_id": "P1_99"})
            if p == "P1/video_reels":
                if body["upload_phase"] == "start":
                    return j(200, json={"video_id": "V1"})
                assert body["video_state"] == "PUBLISHED" and body["video_id"] == "V1"
                return j(200, json={"success": True})
            if p == "V1":
                st = self.fb_video_status.pop(0) if self.fb_video_status else "ready"
                return j(200, json={"status": {"video_status": st}, "permalink_url": "/reel/V1"})
            if p == "IGM1/insights":
                return j(200, json={"data": [{"name": n, "values": [{"value": v}]} for n, v in
                                             [("views", 1200), ("reach", 900), ("likes", 80), ("comments", 7),
                                              ("shares", 5), ("saved", 11)]]})
            if p == "P1_99":
                return j(200, json={"reactions": {"summary": {"total_count": 30}},
                                    "comments": {"summary": {"total_count": 2}}, "shares": {"count": 1}})
            if p == "V1/video_insights":
                return j(200, json={"data": [{"name": "blue_reels_play_count", "values": [{"value": 450}]},
                                             {"name": "post_impressions_unique", "values": [{"value": 300}]}]})
            if p == "IG1":
                return j(200, json={"followers_count": 1500})
            if p == "P1":
                return j(200, json={"followers_count": 210})
            return j(400, json={"error": {"message": f"bilinmeyen {p}", "code": 100}})
        if host == "rupload.facebook.com":
            assert req.headers["file_url"].startswith("https://yephiel.test/media/")
            return j(200, json={"success": True})
        if host == "oauth2.googleapis.com":
            if body.get("grant_type") == "authorization_code":
                return j(200, json={"access_token": "YA", "expires_in": 3599, "refresh_token": "YR"})
            return j(200, json={"access_token": "YA2", "expires_in": 3599})
        if host == "www.googleapis.com":
            if path == "/youtube/v3/channels":
                return j(200, json={"items": [{"id": "UC1", "snippet": {"title": "Yephiel"},
                                               "statistics": {"subscriberCount": "40"}}]})
            if path == "/upload/youtube/v3/videos":
                meta = json.loads(req.content)
                assert meta["status"]["privacyStatus"] == "private"
                assert meta["status"]["containsSyntheticMedia"] is True
                assert meta["snippet"]["title"].endswith("#Shorts")
                return j(200, headers={"location": "https://www.googleapis.com/upload/session/1"})
            if path == "/upload/session/1":
                self.uploaded["youtube"] = len(req.content)
                return j(200, json={"id": "YT1", "status": {"privacyStatus": "private"}})
            if path == "/youtube/v3/videos":
                return j(200, json={"items": [{"id": "YT1", "statistics": {"viewCount": "300", "likeCount": "20",
                                                                           "commentCount": "3"}}]})
        if host == "open.tiktokapis.com":
            if path == "/v2/oauth/token/":
                return j(200, json={"access_token": "TA", "expires_in": 86400, "refresh_token": "TR",
                                    "open_id": "OID", "scope": "video.upload"})
            if path == "/v2/user/info/":
                return j(200, json={"data": {"user": {"username": "yephiel", "display_name": "Yephiel",
                                                      "follower_count": 77}}, "error": {"code": "ok"}})
            if path == "/v2/post/publish/inbox/video/init/":
                assert body["source_info"]["source"] == "FILE_UPLOAD"
                return j(200, json={"data": {"publish_id": "PUB1", "upload_url": "https://up.tiktok.test/u?x=1"},
                                    "error": {"code": "ok"}})
            if path == "/v2/post/publish/status/fetch/":
                st = self.tt_status.pop(0) if self.tt_status else "SEND_TO_USER_INBOX"
                return j(200, json={"data": {"status": st}, "error": {"code": "ok"}})
            if path == "/v2/video/list/":
                return j(200, json={"data": {"videos": [{"id": "TT9", "title": "Karaköy sabahı ☕",
                                                         "create_time": int(time.time()), "view_count": 2000,
                                                         "like_count": 150, "comment_count": 9,
                                                         "share_count": 4,
                                                         "share_url": "https://www.tiktok.com/@yephiel/video/TT9"}]},
                                    "error": {"code": "ok"}})
        if host == "up.tiktok.test":
            self.uploaded["tiktok"] = len(req.content)
            assert req.headers["content-range"].startswith("bytes 0-")
            return j(201)
        return j(404, json={"error": {"message": f"{host}{path} yok"}})


@pytest.fixture
def fake(monkeypatch):
    f = FakePlatforms()
    monkeypatch.setattr(http, "transport", httpx.MockTransport(f))
    old = {k: getattr(settings, k) for k in APP_KEYS}
    for k, v in APP_KEYS.items():
        object.__setattr__(settings, k, v)
    yield f
    for k, v in old.items():
        object.__setattr__(settings, k, v)


@pytest.fixture
def c():
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)
    with TestClient(app) as client:
        yield client
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)


def connect(c, provider):
    link = next(a for a in c.get("/api/accounts", headers=H).json() if a["provider"] == provider)["connect_url"]
    assert link.startswith("https://yephiel.test/connect/")
    r = c.get(link.removeprefix("https://yephiel.test"), follow_redirects=False)
    assert r.status_code == 302
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    r = c.get(f"/oauth/{provider}/callback", params={"code": "CODE", "state": state})
    assert r.status_code == 200 and "Bağlandı" in r.text, r.text
    return r


def make_job(fmt, platforms, kind, caption="Karaköy sabahı ☕ #istanbul", scheduled_at=None):
    with SessionLocal() as db:
        j = models.ContentJob(character_id="yephiel", format=fmt, platforms=platforms, topic="Karaköy sabahı",
                              caption=caption, status="awaiting_approval", scheduled_at=scheduled_at)
        db.add(j)
        db.flush()
        data = b"\x00" * 2048 if kind == "video" else b"\xff\xd8jpeg"
        url = vs.save_media("yephiel", "videos" if kind == "video" else "images", data,
                            "mp4" if kind == "video" else "jpg")
        db.add(models.Asset(character_id="yephiel", job_id=j.id, kind=kind, url=url, meta={}))
        db.commit()
        return j.id


def tick(c, n=1):
    for _ in range(n):
        c.post("/api/publish/tick", headers=H)
    with SessionLocal() as db:  # zamanı ileri alınmış denemeleri hemen çalıştır
        for p in db.query(models.Post).filter(models.Post.status.in_(("queued", "processing"))):
            p.due_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()


def posts(c, jid):
    return {p["platform"]: p for p in c.get("/api/posts", params={"job_id": jid}, headers=H).json()}


def actions(c):
    return [e["action"] for e in c.get("/api/events", params={"limit": 200}, headers=H).json()]


def test_public_pages_and_links(c):
    for path in ("/gizlilik", "/kosullar", "/veri-silme"):
        assert c.get(path).status_code == 200
    accs = c.get("/api/accounts", headers=H).json()
    assert {a["provider"] for a in accs} == {"meta", "youtube", "tiktok"}
    assert all(not a["configured"] and a["connect_url"] is None for a in accs)
    assert accs[0]["redirect_uri"] == "https://yephiel.test/oauth/meta/callback"
    assert c.get("/api/accounts").status_code == 401
    assert c.get("/oauth/meta/callback", params={"code": "x", "state": "sahte.imza"}).status_code == 400
    assert c.get("/connect/meta", params={"t": accounts.sign("meta", "yephiel", ttl=-5)}).status_code == 400


def test_connect_all(c, fake):
    connect(c, "meta")
    connect(c, "youtube")
    connect(c, "tiktok")
    accs = {a["provider"]: a for a in c.get("/api/accounts", headers=H).json()}
    assert accs["meta"]["name"] == "Instagram @yephiel · Facebook: Yephiel"
    assert accs["youtube"]["name"] == "YouTube: Yephiel" and accs["tiktok"]["name"] == "TikTok: @yephiel"
    assert "PAGETOK" not in json.dumps(accs) and "YR" not in json.dumps(accs)  # anahtarlar dışarı çıkmaz
    assert actions(c).count("account_connected") == 3


def test_photo_publishes_to_instagram_and_facebook(c, fake):
    connect(c, "meta")
    jid = make_job("photo", ["instagram", "facebook", "youtube"], "image")
    r = c.post(f"/api/jobs/{jid}/approve", json={"actor": "telegram"}, headers=H).json()
    assert r["status"] == "scheduled"
    ps_ = posts(c, jid)
    assert set(ps_) == {"instagram", "facebook"}  # fotoğraf YouTube'a gitmez
    tick(c)
    ps_ = posts(c, jid)
    assert ps_["facebook"]["status"] == "published" and ps_["facebook"]["url"].endswith("P1_99")
    assert ps_["instagram"]["status"] == "processing"
    tick(c)
    tick(c)
    ps_ = posts(c, jid)
    assert ps_["instagram"]["status"] == "published"
    assert ps_["instagram"]["url"] == "https://www.instagram.com/p/abc/"
    assert c.get(f"/api/jobs/{jid}", headers=H).json()["status"] == "published"
    assert actions(c).count("published") == 2


def test_short_to_all_platforms_with_manual_tiktok(c, fake):
    connect(c, "meta")
    connect(c, "youtube")
    jid = make_job("short", ["instagram", "facebook", "youtube", "tiktok"], "video")
    c.post(f"/api/jobs/{jid}/approve", json={}, headers=H)
    for _ in range(5):
        tick(c)
    ps_ = posts(c, jid)
    assert ps_["instagram"]["status"] == "published"
    assert ps_["facebook"]["status"] == "published" and ps_["facebook"]["url"] == "https://www.facebook.com/reel/V1"
    assert ps_["youtube"]["status"] == "private" and ps_["youtube"]["url"] == "https://youtube.com/shorts/YT1"
    assert fake.uploaded["youtube"] == 2048
    assert ps_["tiktok"]["status"] == "manual"  # TikTok bağlı değil: dosya Telegram'a gelir
    assert c.get(f"/api/jobs/{jid}", headers=H).json()["status"] == "published"
    ev = c.get("/api/events", params={"limit": 50}, headers=H).json()
    manual = [e for e in ev if e["action"] == "publish_manual"]
    assert len(manual) == 1 and manual[0]["detail"] == "TikTok" and manual[0]["job_id"] == jid


def test_tiktok_inbox_and_analytics(c, fake, monkeypatch):
    connect(c, "meta")
    connect(c, "tiktok")
    jid = make_job("short", ["instagram", "facebook", "tiktok"], "video")
    c.post(f"/api/jobs/{jid}/approve", json={}, headers=H)
    for _ in range(5):
        tick(c)
    ps_ = posts(c, jid)
    assert ps_["tiktok"]["status"] == "inbox" and fake.uploaded["tiktok"] == 2048
    r = c.post("/api/analytics/collect", headers=H).json()
    assert r == {"meta": 2, "tiktok": 1}, r
    ps_ = posts(c, jid)
    assert ps_["tiktok"]["status"] == "published" and ps_["tiktok"]["external_id"] == "TT9"  # taslaktan eşleşti
    ov = c.get("/api/analytics", headers=H).json()
    assert ov["totals"]["instagram"]["views"] == 1200 and ov["totals"]["instagram"]["saves"] == 11
    assert ov["totals"]["facebook"]["views"] == 450 and ov["totals"]["tiktok"]["views"] == 2000
    assert ov["followers"]["instagram"]["now"] == 1500 and ov["followers"]["tiktok"]["now"] == 77
    assert ov["top"][0]["platform"] == "tiktok"
    seen = {}

    def fake_gen(prompt, system=""):
        seen["prompt"] = prompt
        return "Videolar fotoğraflardan iyi gitti. Öneri: akşam 18:00 videoları sürsün.", "groq"
    monkeypatch.setattr(text_ai, "generate", fake_gen)
    rep = c.post("/api/analytics/report", json={"actor": "telegram"}, headers=H).json()
    assert "1200 görüntülenme" in seen["prompt"] and rep["provider"] == "groq"
    assert c.get("/api/analytics/report", headers=H).json()["text"].startswith("Videolar")
    assert "analytics_report" in actions(c)


def test_retry_then_fail_then_publish_again(c, fake):
    connect(c, "meta")
    fake.fail_ig = True
    jid = make_job("photo", ["instagram"], "image")
    c.post(f"/api/jobs/{jid}/approve", json={}, headers=H)
    for _ in range(8):
        tick(c)
    p = posts(c, jid)["instagram"]
    assert p["status"] == "failed" and "3 denemede" in p["error"], p
    assert c.get(f"/api/jobs/{jid}", headers=H).json()["status"] == "failed"
    assert "publish_failed" in actions(c)
    fake.fail_ig = False
    r = c.post(f"/api/jobs/{jid}/publish", json={"actor": "telegram"}, headers=H)
    assert r.status_code == 200
    for _ in range(3):
        tick(c)
    assert posts(c, jid)["instagram"]["status"] == "published"
    assert c.get(f"/api/jobs/{jid}", headers=H).json()["status"] == "published"


def test_future_schedule_and_cancel(c, fake):
    connect(c, "meta")
    later = datetime.now(timezone.utc) + timedelta(hours=5)
    jid = make_job("photo", ["instagram", "facebook"], "image", scheduled_at=later)
    c.post(f"/api/jobs/{jid}/approve", json={}, headers=H)
    c.post("/api/publish/tick", headers=H)
    assert {p["status"] for p in posts(c, jid).values()} == {"queued"}  # saati gelmedi
    st = c.get("/api/publish/status", headers=H).json()
    assert len(st["upcoming"]) == 2
    r = c.post(f"/api/jobs/{jid}/unschedule", json={}, headers=H).json()
    assert r == {"cancelled": 2, "status": "approved"}
    # tekrar planla ve hemen yayınla
    assert c.post(f"/api/jobs/{jid}/publish", json={}, headers=H).status_code == 200
    tick(c, 3)
    assert {p["status"] for p in posts(c, jid).values()} == {"published"}


def test_nothing_to_publish(c, fake):
    with SessionLocal() as db:  # görselsiz içerik ve test görseli (platform listesi boş)
        a = models.ContentJob(character_id="yephiel", format="photo", platforms=["instagram"], topic="metin",
                              status="awaiting_approval")
        b = models.ContentJob(character_id="yephiel", format="photo", platforms=[], topic="test",
                              status="awaiting_approval")
        db.add_all([a, b])
        db.commit()
        ids = a.id, b.id
    for jid in ids:
        assert c.post(f"/api/jobs/{jid}/approve", json={}, headers=H).json()["status"] == "approved"
    assert c.get("/api/posts", headers=H).json() == []
    assert c.post(f"/api/jobs/{ids[0]}/publish", json={}, headers=H).status_code == 409


def test_expired_meta_token_marks_account(c, fake, monkeypatch):
    connect(c, "meta")
    jid = make_job("photo", ["facebook"], "image")

    def expired(req):
        return httpx.Response(400, json={"error": {"message": "Session has expired", "code": 190}})
    c.post(f"/api/jobs/{jid}/approve", json={}, headers=H)
    monkeypatch.setattr(http, "transport", httpx.MockTransport(expired))
    tick(c)
    p = posts(c, jid)["facebook"]
    assert p["status"] == "failed" and "/baglan" in p["error"]
    acc = next(a for a in c.get("/api/accounts", headers=H).json() if a["provider"] == "meta")
    assert "/baglan" in acc["problem"]


def test_tiktok_chunks():
    from app.publish.platforms import _chunks
    assert _chunks(5_000_000) == (5_000_000, 1)
    size = 150 * 1024 * 1024
    chunk, n = _chunks(size)
    assert chunk == 10 * 1024 * 1024 and n == 15 and size - chunk * (n - 1) < 2 * chunk


def test_token_refresh(c, fake):
    connect(c, "youtube")
    with SessionLocal() as db:
        acc = accounts.get(db, "yephiel", "youtube")
        accounts.update_data(acc, expires_at=0)
        assert accounts.youtube_token(acc) == "YA2"
        db.commit()
    ps.utcnow()  # içe aktarma kontrolü
