import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["ADMIN_TOKEN"] = "test-token"
os.environ["CHARACTER_DIR"] = str(ROOT / "character")
os.environ["FACE_MODEL_DIR"] = str(ROOT / "models")
os.environ["MEDIA_DIR"] = os.path.join(tempfile.mkdtemp(prefix="yephiel-data-"), "media")
os.environ["GPU_WORKER"] = "0"
os.environ["VIDEO_WIDTH"], os.environ["VIDEO_HEIGHT"] = "270", "480"  # testte küçük video (hız)
os.environ["MUSIC_DIR"] = "/nonexistent"
for k in ("KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_API_TOKEN"):
    os.environ.pop(k, None)
for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OLLAMA_URL", "OPENROUTER_API_KEY", "HF_TOKEN"):
    os.environ.pop(k, None)
