"""Ücretsiz metin yapay zekâsı: Gemini -> Groq (Qwen) -> Ollama sırasıyla dener.
Anahtarı olmayan sağlayıcı atlanır. Ücretli API kullanılmaz."""
import httpx

from ..config import settings


class NoProviderError(RuntimeError):
    pass


def _gemini(prompt: str, system: str) -> str:
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{settings.gemini_model}:generateContent")
    body = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
    }
    r = httpx.post(url, json=body, headers={"x-goog-api-key": settings.gemini_api_key}, timeout=60)
    r.raise_for_status()
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]


def _openai_compatible(base: str, key: str, model: str, prompt: str, system: str) -> str:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    body = {"model": model, "messages": [
        {"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    r = httpx.post(f"{base}/chat/completions", json=body, headers=headers, timeout=120)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def providers() -> list[str]:
    out = []
    if settings.gemini_api_key:
        out.append("gemini")
    if settings.groq_api_key:
        out.append("groq")
    if settings.ollama_url:
        out.append("ollama")
    return out


def generate(prompt: str, system: str = "") -> tuple[str, str]:
    """(metin, sağlayıcı) döner. Hepsi başarısızsa NoProviderError."""
    errors = []
    for name in providers():
        try:
            if name == "gemini":
                return _gemini(prompt, system), name
            if name == "groq":
                return _openai_compatible("https://api.groq.com/openai/v1", settings.groq_api_key,
                                          settings.groq_model, prompt, system), name
            if name == "ollama":
                return _openai_compatible(settings.ollama_url.rstrip("/") + "/v1", "",
                                          settings.ollama_model, prompt, system), name
        except Exception as e:  # bir sağlayıcı düşerse sıradakine geç
            errors.append(f"{name}: {e}")
    raise NoProviderError("; ".join(errors) or "Hiç metin sağlayıcısı ayarlı değil (.env)")
