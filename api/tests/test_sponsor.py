"""Sponsorun gerçek ürün fotoğrafı ve kanıtsız iddia denetimi."""
import io
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import models
from app.agents import ads, autopilot, quality
from app.ai import face_gate
from app.ai import text as text_ai
from app.db import SessionLocal, engine
from app.main import app
from app.publish import service as ps
from app.scale import backup
from app.sponsor import product
from app.sponsor import service as sponsors
from app.video import montage, shorts, voice
from app.visual import service as vs

H = {"Authorization": "Bearer test-token"}
ROOT = Path(__file__).resolve().parents[2]
GOOD = ROOT / "character" / "references" / "ref-04-teras-boy.jpg"
RED, BLUE = (200, 30, 40), (20, 60, 200)
needs_face = pytest.mark.skipif(not face_gate.models_available(), reason="yüz modeli yok")
BRAND = "Güzel Krem"


@pytest.fixture()
def c():
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)
    with TestClient(app) as client:
        yield client
    engine.dispose()
    Path("test.db").unlink(missing_ok=True)


def png(color=RED, size=(800, 1000), mode="RGB", **kw) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, "JPEG" if "exif" in kw else "PNG", **kw)
    return out.getvalue()


def upload(c, data, label="", brand=BRAND, status=201):
    r = c.post("/api/sponsors/photos", params={"sponsor": brand, "label": label}, content=data, headers=H)
    assert r.status_code == status, r.text
    return r.json()


def job(sponsor=BRAND, status="image_queued", **kw):
    with SessionLocal() as db:
        j = models.ContentJob(**{"character_id": "yephiel", "format": "photo", "platforms": ["instagram"],
                                 "topic": "Bakım", "sponsor": sponsor, "status": status, **kw})
        db.add(j)
        db.commit()
        return j.id


def near(px, color):
    return all(abs(a - b) < 12 for a, b in zip(px, color, strict=True))


def pixels(url, color) -> float:
    im = Image.open(vs.media_path(url)).convert("RGB").resize((100, 120), Image.Resampling.NEAREST)
    data = [im.getpixel((x, y)) for x in range(100) for y in range(120)]
    return sum(near(p, color) for p in data) / len(data)


# ---------- ürün fotoğrafı ----------
def test_photo_upload_is_cleaned_and_validated(c):
    assert c.post("/api/sponsors/photos", params={"sponsor": "X"}, content=png()).status_code == 401
    upload(c, b"resim degil", status=409)
    assert "küçük" in upload(c, png(size=(200, 200)), status=409)["detail"]
    assert "Marka" in upload(c, png(), brand="  ", status=409)["detail"]
    assert c.get("/api/sponsors", headers=H).json() == []  # hatalı yükleme kart açmaz
    exif = Image.Exif()
    exif[0x0112], exif[0x010E] = 6, "gizli"  # yan yatık çekilmiş + açıklama
    got = upload(c, png(size=(1000, 700), exif=exif), "Gece Kremi")
    path = vs.media_path(got["photos"][0]["url"])
    im = Image.open(path)
    assert im.size == (700, 1000) and not im.getexif()
    got = upload(c, png((0, 0, 0, 0), mode="RGBA"), brand=" GÜZEL  krem")  # aynı marka
    assert len(got["photos"]) == 2 and got["name"] == BRAND
    assert near(Image.open(vs.media_path(got["photos"][1]["url"])).getpixel((5, 5)), (255, 255, 255))
    url = f"/api/sponsors/photos/{got['photos'][0]['id']}"
    assert c.delete(url, params={"character_id": "baska"}, headers=H).status_code == 404
    assert len(c.delete(url, headers=H).json()["photos"]) == 1 and not path.exists()


def test_right_product_is_chosen_and_owner_is_warned(c):
    ids = [job(topic=t, note="⚠️ Kalite: x") for t in ("Gece Kremi tanıtımı", "Bakım")]
    with SessionLocal() as db:
        a, b = (db.get(models.ContentJob, i) for i in ids)

        def note(j):
            product.set_note(db, j)
            assert "⚠️ Kalite: x" in j.note and j.note.count("📦") <= 1
            return j.note
        assert product.pick(db, a) is None and "gösterilmiyor" in note(a)
        upload(c, png(), "Serum")
        assert product.pick(db, b).label == "Serum" and note(b) == "⚠️ Kalite: x"
        upload(c, png(BLUE), "Gece Kremi")
        assert product.pick(db, a).label == "Gece Kremi" and note(a) == "⚠️ Kalite: x"
        assert product.pick(db, b).label == "Serum" and "kontrol" in note(b)
        a.sponsor = ""
        assert product.pick(db, a) is None and note(a) == "⚠️ Kalite: x"


def test_model_is_told_not_to_draw_the_product(c, monkeypatch):
    assert "no product" in vs.full_prompt({}, "a cafe.", ad=True) and "no product" not in vs.full_prompt({}, "a cafe.")
    monkeypatch.setattr(voice, "current", lambda db, cid: {"text": "Merhaba"})
    ids = [job(format="short", status="video_queued"), job(sponsor="", format="short", status="video_queued")]
    with SessionLocal() as db:
        for i in ids:
            db.add(models.VideoPlan(job_id=i, character_id="yephiel", stage="assets", title="t", info={},
                                    scenes=[{"say": "a", "visual": "b", "motion": False}] * 3))
        db.commit()
        ad, plain = (i["scenes"][0]["prompt"] for i in shorts.next_assets_task(db, "yephiel")["items"])
    assert "no product" in ad and "no product" not in plain


def _generate(tmp_path, jid):
    shutil.copy(GOOD, tmp_path / "a.jpg")
    with SessionLocal() as db:
        vs._process_generate(db, "yephiel", {"items": [{"job_id": jid, "seed": 1, "file": "a.jpg"}]}, tmp_path,
                             {"job_ids": [jid]})
        db.commit()


@needs_face
def test_photo_post_shows_the_real_product_and_keeps_the_face(c, tmp_path):
    upload(c, png(), "Serum")
    upload(c, png(BLUE), brand="Öteki")
    jid = job(caption="Sakin bir akşam #akşam")
    _generate(tmp_path, jid)
    j = c.get(f"/api/jobs/{jid}", headers=H).json()
    assert j["status"] == "awaiting_approval" and j["note"] == ""
    assert pixels(j["image_url"], RED) > 0.05
    with SessionLocal() as db:
        assert vs.score_image(db, "yephiel", vs.media_path(j["image_url"]).read_bytes()).score >= \
            vs.threshold(db, "yephiel")
    # marka değişince ürün de değişir, reklam olmaktan çıkınca kalkar
    for sponsor, red, blue in (("Öteki", False, True), ("", False, False), ("Fotoğrafsız", False, False),
                               (BRAND, True, False)):
        r = c.post(f"/api/jobs/{jid}/sponsor", json={"sponsor": sponsor}, headers=H).json()
        assert r["ad_issues"] == [] and ("📦" in r["note"]) is (sponsor == "Fotoğrafsız")
        assert (pixels(r["image_url"], RED) > 0.05, pixels(r["image_url"], BLUE) > 0.05) == (red, blue)
    assert c.post(f"/api/jobs/{jid}/approve", json={}, headers=H).json()["status"] == "scheduled"


@needs_face
def test_covered_face_never_reaches_approval(c, tmp_path, monkeypatch):
    upload(c, png(size=(560, 1000)))  # görselle aynı oranda: kart yüzün üstüne gelir
    monkeypatch.setattr(product, "CARD_WIDTH", 0.93)
    monkeypatch.setattr(product, "CARD_HEIGHT", 0.96)
    jid = job()
    _generate(tmp_path, jid)
    j = c.get(f"/api/jobs/{jid}", headers=H).json()
    assert j["status"] == "failed" and "yüzü kapatmadan" in j["note"] and j["image_url"] is None


def test_image_with_another_brands_product_is_blocked(c):
    jid = job(status="awaiting_approval", caption="Yeni #x")
    with SessionLocal() as db:
        db.add(models.Asset(character_id="yephiel", job_id=jid, kind="image", url="/media/x.jpg",
                            meta={"product": {"url": "/media/p.jpg", "label": "", "sponsor": "öteki"}}))
        db.commit()
    r = c.post(f"/api/jobs/{jid}/approve", json={}, headers=H).json()
    assert r["status"] == "awaiting_approval" and "başka bir markanın" in r["note"]


@pytest.mark.skipif(not montage.available(), reason="ffmpeg yok")
def test_video_shows_the_real_product_in_one_scene(c, tmp_path):
    upload(c, png(), "Serum")
    jid = job(format="short", status="video_queued", topic="Serum")
    face = vs.save_media("yephiel", "shorts", png(BLUE, (720, 1280)))
    says = ["Merhaba", "Bugün yeni bir şey var", "Güzel Krem'den serum", "Sen ne dersin?"]
    with SessionLocal() as db:
        db.add(models.VideoPlan(job_id=jid, character_id="yephiel", stage="montage", title="t", info={}, scenes=[
            {"say": s, "visual": "x", "motion": False, "image": face, "duration": 0.7, "face_score": 0.8} for s in says]))
        db.commit()
        shorts.step_montage(db, db.get(models.VideoPlan, jid))
        db.commit()
        asset = ps.job_media(db, db.get(models.ContentJob, jid))[1]
        assert asset.meta["product"]["label"] == "Serum"
        frames = montage.frames(vs.media_path(asset.url), tmp_path / "f", per_second=4)
        reds = [Image.open(p).convert("RGB").getpixel((135, 170))[0] > 150 for p in frames]
    third = [i for i, r in enumerate(reds) if r]
    assert third and 2.0 <= third[0] / 4 <= 2.4 and third[-1] / 4 < 3.2  # yalnızca üçüncü sahne


# ---------- iddialar ----------
@pytest.mark.parametrize("text", [
    "Bu krem kırışıklığı giderir", "KIRIŞIKLIKLARI görünür şekilde azaltır", "Lekelere son!", "Sivilceleri yok eder",
    "Yaşlanma karşıtı bakım", "Klinik olarak kanıtlanmış", "Cildi onarır", "Dermatologlar tarafından öneriliyor",
    "Kırışıklık karşıtı krem", "Lekelerden kurtul", "Saç dökülmesini durdurur", "Gözenekleri küçültür",
    "Sivilceye birebir", "Etkisi kanıtlandı", "Bağışıklığı güçlendirir", "Yağ yakar", "Cildini gençleştirir",
    "Reduces fine lines", "REDUCES WRINKLES", "Say goodbye to acne", "Anti-aging serum", "Clinically proven formula",
    "Look 10 years younger", "Fades dark spots", "Önce / sonra", "ÖNCESİ VE SONRASI", "Before & after"])
def test_unproven_claims_are_caught(text):
    assert ads.claims(text), text
    assert ads.issues("Marka", text) and ads.issues("", text) == []


@pytest.mark.parametrize("text", [
    "Hafif dokulu, gül kokulu bir krem. Sabah rutinine ekle.", "Yeni sezon ruj tonları, %20 indirim.",
    "Çamurda tutunan, 24 ay garantili traktör lastiği.", "Tarlada önce toprağı düşün, sonra lastiği.",
    "Saç rengi bakır, ceket yeşil.", "Zeytinyağlı sabun, yağmurlu bir gün, kiloyla satılır.",
    "A light rose cream for your morning routine.", "Clear glass bottle, soft texture, 50 ml.",
    "Read this before you go, and call me after."])
def test_normal_ad_text_passes(text):
    assert ads.issues("Marka", text) == [], text


def test_claims_block_publishing_until_proven(c):
    jid = job(status="awaiting_approval", caption="Kırışıklığı azaltır #x")
    with SessionLocal() as db:
        db.add(models.Asset(character_id="yephiel", job_id=jid, kind="image", url="/media/x.jpg", meta={}))
        db.commit()
    r = c.post(f"/api/jobs/{jid}/approve", json={}, headers=H).json()
    assert r["status"] == "awaiting_approval" and "Kanıtsız" in r["note"]

    def claim(text):
        return c.post("/api/sponsors/claims", json={"sponsor": BRAND, "claims": text}, headers=H)
    assert "tam yaz" in claim("kırışıklık").json()["detail"]  # tek kelime bütün iddiaları açmasın
    assert claim("önce ve sonra").status_code == 409
    assert claim("KIRIŞIKLIĞI azaltır, lekelere son").json()["proven_claims"] == ["KIRIŞIKLIĞI azaltır", "lekelere son"]
    assert c.post(f"/api/jobs/{jid}/approve", json={}, headers=H).json()["status"] == "scheduled"
    assert "gider" in ads.claims("Kırışıklığı azaltır. Lekeleri giderir", ["kırışıklığı azaltır"])[0]
    assert ads.claims("Önce ve sonra", ["önce ve sonra"])


def test_everything_that_is_published_is_checked(c):
    topic, title = job(topic="Lekelere son", caption=""), job(caption="Yeni krem #x", format="short")
    with SessionLocal() as db:
        db.add(models.VideoPlan(job_id=title, character_id="yephiel", stage="done", title="Sivilceleri yok eder",
                                scenes=[], info={}))
        db.commit()
        for i in (topic, title):  # boş açıklamada konu, videoda başlık yayınlanır
            assert "Kanıtsız" in sponsors.issues(db, db.get(models.ContentJob, i))[0]


def test_writer_and_quality_know_the_proven_claims(c, monkeypatch):
    c.post("/api/sponsors/claims", json={"sponsor": BRAND, "claims": "Kırışıklığı azaltır"}, headers=H)
    asked = []
    monkeypatch.setattr(text_ai, "generate", lambda p, s="", **kw: (asked.append(p) or
                                                                   "SENARYO: x AÇIKLAMA: Kırışıklığı azaltır #a", "groq"))
    monkeypatch.setattr(quality, "judge", lambda *a: (None, [], ""))
    with SessionLocal() as db:
        assert autopilot.write_photo_draft(db, db.get(models.ContentJob, job())).ok
        assert "Kırışıklığı azaltır" in asked[0] and len(asked) == 1
        assert not autopilot.write_photo_draft(db, db.get(models.ContentJob, job(sponsor="Başka"))).ok
        db.rollback()


def test_backup_moves_sponsors(c):
    c.post("/api/sponsors/claims", json={"sponsor": BRAND, "claims": "lekelere son"}, headers=H)
    upload(c, png(), "Serum")
    with SessionLocal() as db:
        blob = backup.build_archive(db, "yephiel", media=True).read_bytes()
        shutil.rmtree(vs.media_root() / "yephiel" / "products")
        backup.import_archive(db, blob, overwrite=True, actor="test")
        got = sponsors.find(db, "yephiel", BRAND)
        photo = sponsors.photos(db, got)
        assert got.proven_claims == ["lekelere son"] and [p.label for p in photo] == ["Serum"]
        assert vs.media_path(photo[0].url).exists()
