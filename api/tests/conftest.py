import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["ADMIN_TOKEN"] = "test-token"
os.environ["CHARACTER_DIR"] = str(ROOT / "character")
os.environ["FACE_MODEL_DIR"] = str(ROOT / "models")
os.environ["MEDIA_DIR"] = os.path.join(tempfile.mkdtemp(prefix="yephiel-data-"), "media")
os.environ["GPU_WORKER"] = "0"
os.environ["PUBLISH_WORKER"] = "0"
os.environ["DOMAIN"] = "yephiel.test"
os.environ["VIDEO_WIDTH"], os.environ["VIDEO_HEIGHT"] = "270", "480"  # testte küçük video (hız)
os.environ["MUSIC_DIR"] = "/nonexistent"
os.environ["GOOGLE_TRENDS"] = "0"  # testte internete çıkılmaz
os.environ.pop("YOUTUBE_API_KEY", None)
for k in ("KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_API_TOKEN"):
    os.environ.pop(k, None)
for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OLLAMA_URL", "OPENROUTER_API_KEY", "HF_TOKEN", "PUBLIC_URL",
          "META_APP_ID", "META_APP_SECRET", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "TIKTOK_CLIENT_KEY",
          "TIKTOK_CLIENT_SECRET", "TIKTOK_MODE", "YOUTUBE_PRIVACY"):
    os.environ.pop(k, None)


@pytest.fixture
def private_refs():
    """Mac'teki özel eğitim seti (depoda yok); yerine depodaki örnek yüzler konur."""
    from app.visual import service

    folder = service.private_reference_dir("yephiel")
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    refs = Path(__file__).resolve().parents[2] / "character" / "references"
    names = ["yeni-01-on-yuz.jpg", "yeni-02-topuz.jpg", "yeni-03-ofis.jpg", "yeni-04-gulus.jpg"]
    for src, name in zip(sorted(refs.glob("*.jpg"))[1:], names, strict=True):
        shutil.copy(src, folder / name)
    (folder / "captions.json").write_text(json.dumps({"yeni-02-topuz.jpg": "hair tied in a low bun"}))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)
