"""Hızlı klip yolu: Hugging Face ZeroGPU'daki Wan 2.2 (14B, görselden video) alanı. 0 $.

Ücretsiz Hugging Face hesabına günde ~5 dk GPU veriliyor (Aralık 2026). Bir 5 sn'lik klip
yaklaşık 1-1,5 dk GPU tutar; yani günde 2-3 klip. Kota bitince klipler Kaggle'daki yavaş yola
(veya hareketsiz sahneye) düşer. Sunucu alanı HF_TOKEN ile çağırır (ücretsiz "read" anahtar yeter).

Alan herkese açık bir demo; kapanır veya değişirse HF_VIDEO_SPACE ile başkası seçilir ya da
kendi hesabına kopyalanır (ücretsiz hesap 2 ZeroGPU alanı barındırabilir).
"""
from __future__ import annotations

import shutil
from pathlib import Path

from ..config import settings

NEGATIVE = ("blurry, distorted face, deformed, extra fingers, bad hands, text, subtitles, watermark, logo, "
            "static frame, low quality, jpeg artifacts, face morphing, different person")


class SpaceError(RuntimeError):
    pass


class QuotaExceeded(SpaceError):
    pass


def configured() -> bool:
    return bool(settings.hf_token and settings.hf_video_space)


def make_clip(image: Path, prompt: str, seed: int, seconds: float, dest: Path) -> Path:
    """Görseli canlandırır, mp4'ü dest'e yazar. Kota dolduysa QuotaExceeded."""
    if not configured():
        raise SpaceError("HF_TOKEN girilmemiş")
    try:
        from gradio_client import Client, handle_file
        client = Client(settings.hf_video_space, token=settings.hf_token, verbose=False)
        res = client.predict(
            input_image=handle_file(str(image)), prompt=prompt, steps=6, negative_prompt=NEGATIVE,
            duration_seconds=float(seconds), guidance_scale=1, guidance_scale_2=1, seed=int(seed),
            randomize_seed=False, api_name="/generate_video")
    except Exception as e:  # kota, kuyruk, alan kapalı...
        msg = str(e)
        if "quota" in msg.lower() or "exceeded" in msg.lower():
            raise QuotaExceeded("Hugging Face günlük ücretsiz GPU kotası doldu") from e
        raise SpaceError(f"Video alanı: {msg[:300]}") from e
    video = res[0] if isinstance(res, (list, tuple)) else res
    if isinstance(video, dict):
        video = video.get("video") or video.get("path") or video.get("value")
    if not video or not Path(str(video)).exists():
        raise SpaceError(f"Video alanı dosya döndürmedi: {str(res)[:200]}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(str(video), dest)
    return dest
