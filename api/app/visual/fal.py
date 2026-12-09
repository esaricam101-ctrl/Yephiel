"""fal.ai bağlantısı (kullandıkça öde). Fiyatlar Aralık 2026, fal.ai model sayfalarından.

Üç hazır ayar (IMAGE_PRESET). Bir LoRA yalnızca eğitildiği modelle çalışır;
ayar değişirse LoRA yeniden eğitilir.
  klein3   : FLUX 3 Klein. Eğitim ~4,30 $ (1000 adım), görsel 0,012 $  <- varsayılan, en ucuz
  flux2dev : FLUX.2 [dev]. Eğitim ~6,40 $, görsel ~0,021 $ (Klein yüzü tutturamazsa)
  flux1dev : FLUX.1 [dev]. Eğitim ~2 $, görsel ~0,035 $ (yedek)
Referans setini büyütmek için: Nano Banana edit, ~0,04 $/görsel (eğitimsiz, referans görselle).
"""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from ..config import settings


class FalNotConfigured(RuntimeError):
    pass


@dataclass(frozen=True)
class Preset:
    trainer: str
    trainer_data_field: str
    trainer_trigger_field: str
    train_usd_per_step: float
    t2i: str
    usd_per_image: float
    extra: dict


PRESETS: dict[str, Preset] = {
    "klein3": Preset(
        trainer="blackforestlabs/flux-3/klein/base/trainer",
        trainer_data_field="images_data_url", trainer_trigger_field="trigger_phrase",
        train_usd_per_step=0.0043,
        t2i="blackforestlabs/flux-3/klein/text-to-image/lora", usd_per_image=0.012,
        extra={"enable_prompt_expansion": False},
    ),
    "flux2dev": Preset(
        trainer="fal-ai/flux-2-trainer-v2",
        trainer_data_field="image_data_url", trainer_trigger_field="default_caption",
        train_usd_per_step=0.0064,
        t2i="fal-ai/flux-2/lora", usd_per_image=0.021,
        extra={"num_inference_steps": 28},
    ),
    "flux1dev": Preset(
        trainer="fal-ai/flux-lora-fast-training",
        trainer_data_field="images_data_url", trainer_trigger_field="trigger_word",
        train_usd_per_step=0.002,
        t2i="fal-ai/flux-lora", usd_per_image=0.035,
        extra={"num_inference_steps": 28},
    ),
}
EDIT_MODEL = "fal-ai/nano-banana/edit"
EDIT_USD = 0.0398
# 4:5 dikey (Instagram), 1 megapikselin altında kalır -> görsel başına tek ücret
IMAGE_SIZE = {"width": 864, "height": 1080}


def preset() -> Preset:
    return PRESETS.get(settings.image_preset, PRESETS["klein3"])


def configured() -> bool:
    return bool(settings.fal_key)


def _client():
    if not settings.fal_key:
        raise FalNotConfigured("FAL_KEY girilmemiş (GitHub Secrets > FAL_KEY)")
    import fal_client
    return fal_client.SyncClient(key=settings.fal_key, default_timeout=300)


def upload(data: bytes, content_type: str, name: str) -> str:
    return _client().upload(data, content_type, name)


def download(url: str) -> bytes:
    r = httpx.get(url, timeout=120, follow_redirects=True)
    r.raise_for_status()
    return r.content


def text_to_image(prompt: str, lora_url: str, seed: int | None = None, lora_scale: float = 1.0) -> dict:
    p = preset()
    args = {"prompt": prompt, "loras": [{"path": lora_url, "scale": lora_scale}],
            "image_size": IMAGE_SIZE, "num_images": 1, "output_format": "jpeg", **p.extra}
    if seed is not None:
        args["seed"] = seed
    return _client().subscribe(p.t2i, args)


def edit_with_references(prompt: str, image_urls: list[str], seed: int | None = None) -> dict:
    args = {"prompt": prompt, "image_urls": image_urls, "num_images": 1,
            "aspect_ratio": "4:5", "output_format": "jpeg"}
    if seed is not None:
        args["seed"] = seed
    return _client().subscribe(EDIT_MODEL, args)


def submit_training(zip_url: str, trigger: str, steps: int) -> str:
    p = preset()
    args = {p.trainer_data_field: zip_url, p.trainer_trigger_field: trigger, "steps": steps}
    if settings.image_preset == "flux1dev":
        args["create_masks"] = True  # yüz bölgesine ağırlık ver
    return _client().submit(p.trainer, args).request_id


def training_status(trainer: str, request_id: str) -> tuple[str, dict | None]:
    """('running'|'done', sonuç). fal.ai hata verirse istisna fırlatır."""
    import fal_client
    c = _client()
    if isinstance(c.status(trainer, request_id), fal_client.Completed):
        return "done", c.result(trainer, request_id)
    return "running", None


def lora_url_from(result: dict) -> str:
    f = result.get("lora_file") or result.get("diffusers_lora_file") or {}
    url = f.get("url") if isinstance(f, dict) else f
    if not url:
        raise ValueError(f"Eğitim sonucunda LoRA dosyası yok: {list(result)}")
    return url


def first_image_url(result: dict) -> str:
    imgs = result.get("images") or []
    if not imgs:
        raise ValueError("fal.ai görsel döndürmedi")
    if (result.get("has_nsfw_concepts") or [False])[0]:
        raise ValueError("Güvenlik filtresi görseli engelledi")
    return imgs[0]["url"]
