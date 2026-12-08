import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["ADMIN_TOKEN"] = "test-token"
os.environ["CHARACTER_DIR"] = str(ROOT / "character")
for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OLLAMA_URL"):
    os.environ.pop(k, None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

H = {"Authorization": "Bearer test-token"}


@pytest.fixture(scope="module")
def c():
    Path("test.db").unlink(missing_ok=True)
    with TestClient(app) as client:
        yield client
    Path("test.db").unlink(missing_ok=True)


def test_health_is_public(c):
    assert c.get("/health").json()["ok"] is True


def test_auth_required(c):
    assert c.get("/api/jobs").status_code == 401
    assert c.get("/api/jobs", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_character_loaded_from_yaml(c):
    chars = c.get("/api/characters", headers=H).json()
    assert chars[0]["id"] == "yephiel"
    assert chars[0]["dna"]["look"]["face_similarity_min"] == 0.8


def test_job_flow_with_approval(c):
    j = c.post("/api/jobs", json={"topic": "Karaköy kahvesi"}, headers=H).json()
    assert j["status"] == "idea" and j["character_id"] == "yephiel"
    # onay beklemeyen iş onaylanamaz
    assert c.post(f"/api/jobs/{j['id']}/approve", headers=H).status_code == 409
    c.patch(f"/api/jobs/{j['id']}", json={"status": "awaiting_approval", "caption": "Merhaba"}, headers=H)
    assert c.post(f"/api/jobs/{j['id']}/approve", json={"actor": "telegram"}, headers=H).json()["status"] == "approved"
    s = c.get("/api/summary", headers=H).json()
    assert s["counts"]["approved"] == 1
    actions = [e["action"] for e in c.get("/api/events", headers=H).json()]
    assert "approved" in actions and "job_created" in actions


def test_unknown_character_rejected(c):
    assert c.post("/api/jobs", json={"character_id": "bnos"}, headers=H).status_code == 400


def test_invalid_status_rejected(c):
    j = c.post("/api/jobs", json={}, headers=H).json()
    assert c.patch(f"/api/jobs/{j['id']}", json={"status": "uydurma"}, headers=H).status_code == 400


def test_draft_without_provider_returns_503(c):
    j = c.post("/api/jobs", json={}, headers=H).json()
    assert c.post(f"/api/jobs/{j['id']}/draft", headers=H).status_code == 503


def test_budget(c):
    r = c.post("/api/costs", json={"provider": "hf", "usd": 50}, headers=H).json()
    assert r["month_cost_usd"] == 50
    assert c.get("/api/summary", headers=H).json()["budget_ok"] is False


def test_panel_served(c):
    r = c.get("/")
    assert r.status_code == 200 and "Yephiel" in r.text
    assert c.get("/sw.js").status_code == 200
