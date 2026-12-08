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
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-2.5-flash"))
    groq_api_key: str = field(default_factory=lambda: _env("GROQ_API_KEY"))
    groq_model: str = field(default_factory=lambda: _env("GROQ_MODEL", "qwen/qwen3-32b"))
    ollama_url: str = field(default_factory=lambda: _env("OLLAMA_URL"))
    ollama_model: str = field(default_factory=lambda: _env("OLLAMA_MODEL", "qwen2.5:3b"))
    monthly_budget_usd: float = field(default_factory=lambda: float(_env("MONTHLY_BUDGET_USD", "40")))


settings = Settings()
