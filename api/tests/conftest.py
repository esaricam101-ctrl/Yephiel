import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["ADMIN_TOKEN"] = "test-token"
os.environ["CHARACTER_DIR"] = str(ROOT / "character")
os.environ["FACE_MODEL_DIR"] = str(ROOT / "models")
os.environ["MEDIA_DIR"] = tempfile.mkdtemp(prefix="yephiel-media-")
os.environ["FAL_KEY"] = ""
for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OLLAMA_URL"):
    os.environ.pop(k, None)
