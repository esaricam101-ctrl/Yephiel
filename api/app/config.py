"""Ayarlar: hepsi ortam değişkenlerinden (.env) okunur."""
import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "sqlite:///./yephiel.db"))
    admin_token: str = field(default_factory=lambda: _env("ADMIN_TOKEN", "change-me"))
    character_dir: str = field(default_factory=lambda: _env("CHARACTER_DIR", "../character"))
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    # "gemini-flash-latest": Google'ın her zaman güncel ücretsiz Flash modeline giden takma adı
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-flash-latest"))
    groq_api_key: str = field(default_factory=lambda: _env("GROQ_API_KEY"))
    groq_model: str = field(default_factory=lambda: _env("GROQ_MODEL", "openai/gpt-oss-120b"))
    openrouter_api_key: str = field(default_factory=lambda: _env("OPENROUTER_API_KEY"))
    openrouter_model: str = field(default_factory=lambda: _env("OPENROUTER_MODEL", "openrouter/free"))
    # Kör Türkçe testte yarışan modeller (sağlayıcı:model). Anahtarı olmayan atlanır.
    text_test_candidates: str = field(default_factory=lambda: _env(
        "TEXT_TEST_CANDIDATES",
        "gemini:gemini-flash-latest,groq:openai/gpt-oss-120b,groq:llama-3.3-70b-versatile,"
        "groq:qwen/qwen3.8-27b,openrouter:openrouter/free"))
    ollama_url: str = field(default_factory=lambda: _env("OLLAMA_URL"))
    ollama_model: str = field(default_factory=lambda: _env("OLLAMA_MODEL", "qwen2.5:3b"))
    # Faz 2: görsel üretimi Kaggle'ın ücretsiz GPU'sunda, yüz kontrolü sunucuda (hepsi 0 $)
    kaggle_username: str = field(default_factory=lambda: _env("KAGGLE_USERNAME"))
    kaggle_key: str = field(default_factory=lambda: _env("KAGGLE_KEY"))
    kaggle_api_token: str = field(default_factory=lambda: _env("KAGGLE_API_TOKEN"))
    kaggle_runner: str = field(default_factory=lambda: _env("KAGGLE_RUNNER"))
    gpu_worker: bool = field(default_factory=lambda: _env("GPU_WORKER", "1") == "1")
    images_per_job: int = field(default_factory=lambda: int(_env("IMAGES_PER_JOB", "4")))
    media_dir: str = field(default_factory=lambda: _env("MEDIA_DIR", "./media"))
    face_model_dir: str = field(default_factory=lambda: _env("FACE_MODEL_DIR", "../models"))
    # Faz 3: video ve ses (hepsi 0 $)
    hf_token: str = field(default_factory=lambda: _env("HF_TOKEN"))
    # Hızlı klip: Hugging Face ZeroGPU'daki herkese açık Wan 2.2 alanı (ücretsiz hesap: günde ~5 dk GPU)
    hf_video_space: str = field(default_factory=lambda: _env("HF_VIDEO_SPACE",
                                                             "zerogpu-aoti/wan2-2-fp8da-aoti-faster"))
    video_kaggle_fallback: bool = field(default_factory=lambda: _env("VIDEO_KAGGLE_FALLBACK", "1") == "1")
    video_width: int = field(default_factory=lambda: int(_env("VIDEO_WIDTH", "1080")))
    video_height: int = field(default_factory=lambda: int(_env("VIDEO_HEIGHT", "1920")))
    video_clips_per_short: int = field(default_factory=lambda: int(_env("VIDEO_CLIPS_PER_SHORT", "3")))
    music_dir: str = field(default_factory=lambda: _env("MUSIC_DIR", "../character/music"))
    voice_similarity_min: float = field(default_factory=lambda: float(_env("VOICE_SIMILARITY_MIN", "0.5")))
    monthly_budget_usd: float = field(default_factory=lambda: float(_env("MONTHLY_BUDGET_USD", "40")))


settings = Settings()
