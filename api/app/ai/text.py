"""Ücretsiz metin yapay zekâsı. Ücretli API kullanılmaz.

Sağlayıcılar (anahtarı olmayan atlanır): Gemini (Google AI Studio ücretsiz katmanı),
Groq (ücretsiz katman), OpenRouter (":free" modeller), Ollama (kendi makinende).

Sıra: kör Türkçe testi (Faz 3) yaptıysan senin seçtiğin sıra; yoksa Gemini -> Groq ->
OpenRouter -> Ollama. Biri hata verirse (kota, kesinti) sıradakine geçilir.
Bir "aday" sağlayıcı:model biçimindedir, ör. "groq:openai/gpt-oss-120b".
"""
from __future__ import annotations

import re

import httpx

from ..config import settings


class NoProviderError(RuntimeError):
    pass


# Kör testin sonucu (sunucu açılışında ve test bitince veritabanından yüklenir)
_preferred: list[str] = []


def set_preferred(order: list[str]) -> None:
    _preferred[:] = [o for o in order if o]


def preferred() -> list[str]:
    return list(_preferred)


def _gemini(model: str, prompt: str, system: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "system_instruction": {"parts": [{"text": system or " "}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
    }
    r = httpx.post(url, json=body, headers={"x-goog-api-key": settings.gemini_api_key}, timeout=90)
    r.raise_for_status()
    return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])


def _openai_compatible(base: str, key: str, model: str, prompt: str, system: str) -> str:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    r = httpx.post(f"{base}/chat/completions", json={"model": model, "messages": msgs},
                   headers=headers, timeout=180)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"] or ""


def has_key(provider: str) -> bool:
    return bool({"gemini": settings.gemini_api_key, "groq": settings.groq_api_key,
                 "openrouter": settings.openrouter_api_key, "ollama": settings.ollama_url}.get(provider))


def default_candidates() -> list[str]:
    out = [f"gemini:{settings.gemini_model}", f"groq:{settings.groq_model}",
           f"openrouter:{settings.openrouter_model}", f"ollama:{settings.ollama_model}"]
    return [c for c in out if has_key(c.split(":", 1)[0])]


def providers() -> list[str]:
    """Kullanılabilir adaylar, kullanılacağı sırayla."""
    usable = [c for c in _preferred if has_key(c.split(":", 1)[0])]
    return usable + [c for c in default_candidates() if c not in usable]


def clean(text: str) -> str:
    """Düşünen modellerin <think> bölümünü ve fazla boşlukları atar."""
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


def call(candidate: str, prompt: str, system: str = "") -> str:
    provider, _, model = candidate.partition(":")
    if provider == "gemini":
        return clean(_gemini(model, prompt, system))
    if provider == "groq":
        return clean(_openai_compatible("https://api.groq.com/openai/v1", settings.groq_api_key,
                                        model, prompt, system))
    if provider == "openrouter":
        return clean(_openai_compatible("https://openrouter.ai/api/v1", settings.openrouter_api_key,
                                        model, prompt, system))
    if provider == "ollama":
        return clean(_openai_compatible(settings.ollama_url.rstrip("/") + "/v1", "", model, prompt, system))
    raise NoProviderError(f"Bilinmeyen sağlayıcı: {provider}")


def generate(prompt: str, system: str = "") -> tuple[str, str]:
    """(metin, sağlayıcı) döner. Hepsi başarısızsa NoProviderError."""
    errors = []
    for cand in providers():
        try:
            out = call(cand, prompt, system)
            if out:
                return out, cand.split(":", 1)[0]
            errors.append(f"{cand}: boş cevap")
        except Exception as e:  # bir sağlayıcı düşerse sıradakine geç
            errors.append(f"{cand}: {e}")
    raise NoProviderError("; ".join(errors) or "Hiç metin sağlayıcısı ayarlı değil (.env)")
