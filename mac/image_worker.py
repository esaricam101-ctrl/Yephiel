"""Görsel işçisi: FLUX.2 Klein 4B (Apache 2.0), mflux ile. mac/runner.py kendi ortamında çalıştırır.

Girdi (spec.json): {out, report, lora, refs: [yol], images: [{file, prompt, seed, size}]}
Rapor: üretilen dosya adları. Bir görsel hata verirse atlanır, ötekiler üretilir.
"""
import json
import sys
import tempfile
import traceback
from pathlib import Path


def main(spec):
    from mflux.models.common.config import ModelConfig
    from mflux.models.flux2.variants import Flux2Klein, Flux2KleinEdit
    from PIL import Image

    lora = {"lora_paths": [spec["lora"]], "lora_scales": [1.0]} if spec["lora"] else {}
    cls = Flux2KleinEdit if spec["refs"] else Flux2Klein
    model = cls(quantize=None, model_config=ModelConfig.flux2_klein_4b(), **lora)
    extra = {"image_paths": spec["refs"]} if spec["refs"] else {}
    done = []
    with tempfile.TemporaryDirectory() as tmp:
        for im in spec["images"]:
            try:
                w, h = im["size"]
                png = Path(tmp) / "image.png"
                png.unlink(missing_ok=True)
                model.generate_image(seed=im["seed"], prompt=im["prompt"], num_inference_steps=4, width=w,
                                     height=h, **extra).save(str(png))
                Image.open(png).convert("RGB").save(Path(spec["out"]) / im["file"], quality=93)
                done.append(im["file"])
                print("tamam", im["file"], flush=True)
            except Exception:
                traceback.print_exc()
    return done


if __name__ == "__main__":
    s = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    Path(s["report"]).write_text(json.dumps(main(s)))
