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
    # 1: önce bu makinedeki Ollama modeli, bulut sağlayıcıları yedek (kör testte seçtiğin sıra yine önde gelir)
    text_local_first: bool = field(default_factory=lambda: _env("TEXT_LOCAL_FIRST", "0") == "1")
    # Faz 2: görsel üretimi Kaggle'ın ücretsiz GPU'sunda, yüz kontrolü sunucuda (hepsi 0 $)
    kaggle_username: str = field(default_factory=lambda: _env("KAGGLE_USERNAME"))
    kaggle_key: str = field(default_factory=lambda: _env("KAGGLE_KEY"))
    kaggle_api_token: str = field(default_factory=lambda: _env("KAGGLE_API_TOKEN"))
    kaggle_runner: str = field(default_factory=lambda: _env("KAGGLE_RUNNER"))
    # kaggle: ücretsiz bulut GPU'su · local: Apple Silicon Mac'in kendi GPU'su (docs/MAC-MINI.md)
    gpu_backend: str = field(default_factory=lambda: _env("GPU_BACKEND", "kaggle"))
    local_tools_dir: str = field(default_factory=lambda: _env("LOCAL_TOOLS_DIR", "~/YephielData/tools"))
    ltx_model: str = field(default_factory=lambda: _env("LTX_MODEL", "dgrauet/ltx-2.5-mlx-q8"))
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
    # Yerel GPU'da kaç sahnede Yephiel kameraya bakıp dudak eşlemeli konuşsun (0 = hiç)
    video_talk_scenes: int = field(default_factory=lambda: int(_env("VIDEO_TALK_SCENES", "2")))
    video_width: int = field(default_factory=lambda: int(_env("VIDEO_WIDTH", "1080")))
    video_height: int = field(default_factory=lambda: int(_env("VIDEO_HEIGHT", "1920")))
    video_clips_per_short: int = field(default_factory=lambda: int(_env("VIDEO_CLIPS_PER_SHORT", "3")))
    music_dir: str = field(default_factory=lambda: _env("MUSIC_DIR", "../character/music"))
    voice_similarity_min: float = field(default_factory=lambda: float(_env("VOICE_SIMILARITY_MIN", "0.5")))
    # Faz 4: yayın ve analitik (resmi API'ler, hepsi ücretsiz)
    domain: str = field(default_factory=lambda: _env("DOMAIN"))
    public_url_env: str = field(default_factory=lambda: _env("PUBLIC_URL"))
    publish_worker: bool = field(default_factory=lambda: _env("PUBLISH_WORKER", "1") == "1")
    meta_app_id: str = field(default_factory=lambda: _env("META_APP_ID"))
    meta_app_secret: str = field(default_factory=lambda: _env("META_APP_SECRET"))
    meta_page_id: str = field(default_factory=lambda: _env("META_PAGE_ID"))  # birden çok sayfa varsa
    graph_version: str = field(default_factory=lambda: _env("META_GRAPH_VERSION", "v26.0"))
    google_client_id: str = field(default_factory=lambda: _env("GOOGLE_CLIENT_ID"))
    google_client_secret: str = field(default_factory=lambda: _env("GOOGLE_CLIENT_SECRET"))
    # Google denetimi (audit) bitene kadar API ile yüklenen videolar zorunlu olarak "private" kalır
    youtube_privacy: str = field(default_factory=lambda: _env("YOUTUBE_PRIVACY", "private"))
    tiktok_client_key: str = field(default_factory=lambda: _env("TIKTOK_CLIENT_KEY"))
    tiktok_client_secret: str = field(default_factory=lambda: _env("TIKTOK_CLIENT_SECRET"))
    # inbox: video TikTok uygulamana taslak bildirim olarak gelir, sen "Paylaş"a basarsın (denetimsiz çalışır)
    # direct: doğrudan yayın (TikTok denetimi geçince; öncesinde sadece "yalnızca ben" olarak görünür)
    tiktok_mode: str = field(default_factory=lambda: _env("TIKTOK_MODE", "inbox"))
    metrics_every_hours: int = field(default_factory=lambda: int(_env("METRICS_EVERY_HOURS", "6")))
    # Faz 5: trend kaynakları (ikisi de ücretsiz). YouTube anahtarı yoksa bağlı YouTube hesabı kullanılır.
    youtube_api_key: str = field(default_factory=lambda: _env("YOUTUBE_API_KEY"))
    trend_region: str = field(default_factory=lambda: _env("TREND_REGION", "TR"))
    google_trends: bool = field(default_factory=lambda: _env("GOOGLE_TRENDS", "1") == "1")
    autopilot_worker: bool = field(default_factory=lambda: _env("AUTOPILOT_WORKER", "1") == "1")
    monthly_budget_usd: float = field(default_factory=lambda: float(_env("MONTHLY_BUDGET_USD", "40")))

    @property
    def public_url(self) -> str:
        """Platformların görsel/videoyu indireceği ve giriş dönüşlerinin geleceği herkese açık adres."""
        if self.public_url_env:
            return self.public_url_env.rstrip("/")
        return f"https://{self.domain}" if self.domain else "http://localhost:8000"


settings = Settings()
