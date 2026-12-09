"""YEPHIEL GPU işleri — Kaggle'ın ücretsiz GPU'sunda çalışır (sunucu otomatik gönderir).

Sunucu bu dosyanın başındaki TASK satırını doldurup Kaggle'a "kernel" olarak yükler,
Kaggle çalıştırır, sunucu çıktıları (/kaggle/working/out) indirir.

Görevler (TASK["mode"]):
  candidates : referans görsellerle yeni açı/ışıkta aday üretir (FLUX.2 Klein 4B, çoklu referans)
  train      : seçilen setle Yephiel LoRA'sı eğitir (ai-toolkit, FLUX.2 Klein base 4B)
  generate   : LoRA ile içerik görselleri üretir (FLUX.2 Klein 4B, 4 adım)

Modeller Apache 2.0 lisanslı (ticari kullanım serbest). Bu dosya Kaggle'da çalışır;
sunucunun parçası değildir.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import time
import traceback

TASK = json.loads(r"""__TASK_JSON__""")

OUT = "/kaggle/working/out"
# Veri seti (referanslar + LoRA) Kaggle'da /kaggle/input/... altında bir yere bağlanır; "refs" klasörünü bul.
_found = glob.glob("/kaggle/input/**/refs", recursive=True)
ASSETS = os.path.dirname(_found[0]) if _found else "/kaggle/input/yephiel-assets"
GEN_MODEL = "black-forest-labs/FLUX.2-klein-4B"         # damıtılmış, 4 adımda üretir
BASE_MODEL = "black-forest-labs/FLUX.2-klein-base-4B"   # LoRA eğitimi için
WIDTH, HEIGHT = 864, 1088                               # 4:5 dikey, 16'nın katı
os.makedirs(OUT, exist_ok=True)
result = {"mode": TASK.get("mode"), "items": [], "started": time.time()}


def sh(cmd):
    print("+", cmd, flush=True)
    subprocess.run(cmd, shell=True, check=True)


def save_result():
    result["finished"] = time.time()
    with open(os.path.join(OUT, "result.json"), "w") as f:
        json.dump(result, f)


def load_pipeline(with_lora):
    sh(f"{sys.executable} -m pip install -q -U 'diffusers>=0.37' 'transformers>=4.57' accelerate peft "
       "safetensors sentencepiece")
    import torch
    from diffusers import Flux2KleinPipeline
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    pipe = Flux2KleinPipeline.from_pretrained(GEN_MODEL, torch_dtype=dtype)
    if with_lora:
        pipe.load_lora_weights(os.path.join(ASSETS, "lora", "yephiel.safetensors"))
    pipe.enable_model_cpu_offload()  # 16 GB'lık ücretsiz GPU'ya sığması için
    result["dtype"] = str(dtype)
    return pipe, torch


def refs():
    from PIL import Image
    names = TASK.get("edit_references") or sorted(os.listdir(os.path.join(ASSETS, "refs")))
    out = []
    for n in names:
        p = os.path.join(ASSETS, "refs", n)
        if os.path.exists(p):
            out.append(Image.open(p).convert("RGB"))
    return out[:4]


def generate(pipe, torch, prompt, seed, images=None):
    g = torch.Generator("cpu").manual_seed(seed)
    kw = {"image": images} if images else {}
    return pipe(prompt=prompt, num_inference_steps=4, guidance_scale=1.0, width=WIDTH, height=HEIGHT,
                generator=g, **kw).images[0]


def run_candidates():
    pipe, torch = load_pipeline(with_lora=False)
    ref_imgs = refs()
    for i, it in enumerate(TASK["items"]):
        img = generate(pipe, torch, it["prompt"], it["seed"], ref_imgs)
        name = f"cand_{i:03d}.jpg"
        img.save(os.path.join(OUT, name), quality=92)
        result["items"].append({**it, "file": name})
        save_result()


def run_generate():
    pipe, torch = load_pipeline(with_lora=True)
    for it in TASK["items"]:
        for k, seed in enumerate(it["seeds"]):
            img = generate(pipe, torch, it["prompt"], seed)
            name = f"job{it['job_id']}_{k}.jpg"
            img.save(os.path.join(OUT, name), quality=92)
            result["items"].append({"job_id": it["job_id"], "seed": seed, "file": name})
            save_result()


def run_train():
    sh("git clone --depth 1 https://github.com/ostris/ai-toolkit /kaggle/temp/ai-toolkit")
    sh(f"cd /kaggle/temp/ai-toolkit && {sys.executable} -m pip install -q -r requirements.txt")
    data = "/kaggle/temp/dataset"
    os.makedirs(data, exist_ok=True)
    for p in sorted(glob.glob(os.path.join(ASSETS, "refs", "*"))):
        shutil.copy(p, data)
        with open(os.path.join(data, os.path.splitext(os.path.basename(p))[0] + ".txt"), "w") as f:
            f.write(TASK["trigger"] + ", photo of a woman")
    cfg = {
        "job": "extension",
        "config": {"name": "yephiel", "process": [{
            "type": "diffusion_trainer", "training_folder": "/kaggle/temp/output", "device": "cuda",
            "trigger_word": TASK["trigger"],
            "network": {"type": "lora", "linear": 32, "linear_alpha": 32},
            "save": {"dtype": "bf16", "save_every": TASK["steps"], "max_step_saves_to_keep": 1,
                     "save_format": "diffusers"},
            "datasets": [{"folder_path": data, "caption_ext": "txt", "caption_dropout_rate": 0.05,
                          "resolution": [512, 768], "cache_latents_to_disk": True}],
            "train": {"batch_size": 1, "steps": TASK["steps"], "gradient_accumulation": 1,
                      "train_unet": True, "train_text_encoder": False, "gradient_checkpointing": True,
                      "noise_scheduler": "flowmatch", "optimizer": "adamw8bit", "lr": 1e-4,
                      "timestep_type": "weighted", "content_or_style": "balanced",
                      "unload_text_encoder": False, "cache_text_embeddings": True,
                      "disable_sampling": True, "skip_first_sample": True, "dtype": "bf16"},
            "model": {"name_or_path": BASE_MODEL, "arch": "flux2_klein_4b", "quantize": True,
                      "qtype": "qfloat8", "quantize_te": True, "qtype_te": "qfloat8", "low_vram": True},
        }]},
        "meta": {"name": "yephiel", "version": "1.0"},
    }
    import yaml  # ai-toolkit kurulumuyla gelir
    with open("/kaggle/temp/yephiel.yaml", "w") as f:
        yaml.safe_dump(cfg, f)
    sh(f"cd /kaggle/temp/ai-toolkit && {sys.executable} run.py /kaggle/temp/yephiel.yaml")
    files = sorted(glob.glob("/kaggle/temp/output/yephiel/*.safetensors"), key=os.path.getmtime)
    if not files:
        raise RuntimeError("Eğitim bitti ama LoRA dosyası bulunamadı")
    shutil.copy(files[-1], os.path.join(OUT, "yephiel.safetensors"))
    result["items"].append({"file": "yephiel.safetensors", "images": len(glob.glob(data + "/*.txt"))})


if __name__ == "__main__":
    try:
        {"candidates": run_candidates, "generate": run_generate, "train": run_train}[TASK["mode"]]()
        result["ok"] = True
    except Exception as e:  # sunucu hatayı result.json'dan okur
        result["ok"] = False
        result["error"] = f"{type(e).__name__}: {e}"[:1500]
        traceback.print_exc()
    save_result()
