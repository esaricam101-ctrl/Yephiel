"""YEPHIEL GPU işleri — Kaggle'ın ücretsiz GPU'sunda çalışır (sunucu otomatik gönderir).

Sunucu bu dosyanın başındaki TASK satırını doldurup Kaggle'a "kernel" olarak yükler,
Kaggle çalıştırır, sunucu çıktıları (/kaggle/working/out) indirir.

Görevler (TASK["mode"]):
  candidates       : referans görsellerle yeni açı/ışıkta aday üretir (FLUX.2 Klein 4B, çoklu referans)
  train            : seçilen setle Yephiel LoRA'sı eğitir (ai-toolkit, FLUX.2 Klein base 4B)
  generate         : LoRA ile içerik görselleri üretir (FLUX.2 Klein 4B, 4 adım)
  voice_candidates : yazılı tariften aday sesler üretir (VoxCPM2 ses tasarımı)            [Faz 3]
  short            : Shorts sahne görselleri (LoRA, dikey) + seçilen sesle seslendirme    [Faz 3]
  animate          : yedek yol; görselden 5 sn'lik klip (Wan 2.2 TI2V-5B)                  [Faz 3]

Lisanslar (hepsi ticari kullanıma açık): FLUX.2 Klein 4B Apache 2.0, VoxCPM2 Apache 2.0,
Wan 2.2 Apache 2.0, SpeechBrain ECAPA (ses benzerliği) Apache 2.0.
Bu dosya Kaggle'da çalışır; sunucunun parçası değildir.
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


def generate(pipe, torch, prompt, seed, images=None, size=None):
    g = torch.Generator("cpu").manual_seed(seed)
    kw = {"image": images} if images else {}
    w, h = size or (WIDTH, HEIGHT)
    return pipe(prompt=prompt, num_inference_steps=4, guidance_scale=1.0, width=w, height=h,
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
            f.write(TASK["trigger"] + ", " + TASK.get("captions", {}).get(os.path.basename(p), "photo of a woman"))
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


# ---------------- Faz 3: ses ve video ----------------
VOICE_MODEL = "openbmb/VoxCPM2"                    # Apache 2.0, Türkçe dahil 30 dil, ses tasarımı + klon
VIDEO_MODEL = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"    # Apache 2.0


def free_gpu():
    import gc
    gc.collect()
    try:
        import torch
        torch.cuda.empty_cache()
    except Exception:
        pass


def load_voice():
    sh(f"{sys.executable} -m pip install -q voxcpm soundfile")
    from voxcpm import VoxCPM
    return VoxCPM.from_pretrained(VOICE_MODEL, load_denoiser=False)


def tts(model, text, seed, **kw):
    import numpy as np
    try:
        wav = model.generate(text=text, cfg_value=2.0, inference_timesteps=10, seed=seed, **kw)
    except TypeError:  # seed desteklemeyen sürüm
        wav = model.generate(text=text, cfg_value=2.0, inference_timesteps=10, **kw)
    return np.asarray(wav, dtype="float32").reshape(-1), model.tts_model.sample_rate


def save_wav(path, wav, sr):
    import soundfile as sf
    sf.write(path, wav, sr)
    return round(len(wav) / sr, 3)


class VoiceMatcher:
    """Ses benzerliği: SpeechBrain ECAPA (Apache 2.0). Kurulamazsa skor None döner."""

    def __init__(self, ref_path):
        self.ok = False
        try:
            sh(f"{sys.executable} -m pip install -q speechbrain")
            from speechbrain.inference.speaker import EncoderClassifier
            self.enc = EncoderClassifier.from_hparams("speechbrain/spkrec-ecapa-voxceleb",
                                                      savedir="/kaggle/temp/ecapa")
            self.ref = self.embed(ref_path)
            self.ok = True
        except Exception as e:
            result.setdefault("warnings", []).append(f"ses benzerliği ölçülemedi: {e}"[:300])

    def embed(self, path):
        import torch
        import torchaudio
        wav, sr = torchaudio.load(path)
        wav = torchaudio.functional.resample(wav.mean(0, keepdim=True), sr, 16000)
        e = self.enc.encode_batch(wav).reshape(-1)
        return e / (torch.linalg.norm(e) + 1e-9)

    def score(self, path):
        if not self.ok:
            return None
        return round(float((self.embed(path) * self.ref).sum()), 4)


def run_voice_candidates():
    model = load_voice()
    for i, it in enumerate(TASK["items"]):
        wav, sr = tts(model, f"({it['description']}){it['text']}", it["seed"])
        name = f"voice_{i:02d}.wav"
        dur = save_wav(os.path.join(OUT, name), wav, sr)
        result["items"].append({**it, "file": name, "duration": dur})
        save_result()


def run_short():
    """Önce tüm sahne görselleri (FLUX + LoRA), sonra tüm seslendirme (VoxCPM2, aynı ses)."""
    pipe, torch = load_pipeline(with_lora=True)
    size = tuple(TASK.get("size") or (720, 1280))
    for it in TASK["items"]:
        for sc in it["scenes"]:
            for k, seed in enumerate(sc["seeds"]):
                img = generate(pipe, torch, sc["prompt"], seed, size=size)
                name = f"job{it['job_id']}_s{sc['idx']}_{k}.jpg"
                img.save(os.path.join(OUT, name), quality=92)
                result["items"].append({"kind": "image", "job_id": it["job_id"], "scene": sc["idx"],
                                        "seed": seed, "file": name})
        save_result()
    del pipe
    free_gpu()
    voice = TASK["voice"]
    ref = os.path.join(ASSETS, voice["ref"])
    model = load_voice()
    matcher = VoiceMatcher(ref)
    clone = {"prompt_wav_path": ref, "prompt_text": voice["prompt_text"], "reference_wav_path": ref}
    for it in TASK["items"]:
        for ln in it["lines"]:
            best = None
            for t in range(int(voice.get("tries", 3))):
                seed = int(ln.get("seed", 1)) + t
                tmp = os.path.join(OUT, f"_try_{it['job_id']}_{ln['idx']}_{t}.wav")
                wav, sr = tts(model, ln["text"], seed, **clone)
                dur = save_wav(tmp, wav, sr)
                score = matcher.score(tmp)
                if best is None or (score or 0) > (best[1] or 0):
                    if best:
                        os.remove(best[0])
                    best = (tmp, score, dur)
                else:
                    os.remove(tmp)
                if score is None or score >= float(voice.get("min", 0.5)):
                    break
            name = f"job{it['job_id']}_l{ln['idx']}.wav"
            os.replace(best[0], os.path.join(OUT, name))
            result["items"].append({"kind": "audio", "job_id": it["job_id"], "line": ln["idx"],
                                    "file": name, "duration": best[2], "voice_score": best[1]})
        save_result()


def run_animate():
    """Yedek klip yolu (yavaş): Wan 2.2 TI2V-5B, 16 GB'a sığsın diye 480p ve CPU'ya boşaltma."""
    sh(f"{sys.executable} -m pip install -q -U 'diffusers>=0.37' 'transformers>=4.57' accelerate ftfy "
       "imageio imageio-ffmpeg")
    import torch
    from diffusers import AutoencoderKLWan, WanImageToVideoPipeline
    from diffusers.utils import export_to_video
    from PIL import Image
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    vae = AutoencoderKLWan.from_pretrained(VIDEO_MODEL, subfolder="vae", torch_dtype=torch.float32)
    pipe = WanImageToVideoPipeline.from_pretrained(VIDEO_MODEL, vae=vae, torch_dtype=dtype)
    pipe.enable_model_cpu_offload()
    w, h = TASK.get("size") or (480, 832)
    for it in TASK["items"]:
        img = Image.open(os.path.join(ASSETS, it["still"])).convert("RGB").resize((w, h))
        g = torch.Generator("cpu").manual_seed(int(it["seed"]))
        frames = pipe(image=img, prompt=it["prompt"], negative_prompt=it.get("negative", ""), height=h,
                      width=w, num_frames=int(it.get("frames", 121)), guidance_scale=5.0,
                      num_inference_steps=int(it.get("steps", 30)), generator=g).frames[0]
        name = f"clip_job{it['job_id']}_s{it['scene']}.mp4"
        export_to_video(frames, os.path.join(OUT, name), fps=24)
        result["items"].append({"kind": "clip", "job_id": it["job_id"], "scene": it["scene"], "file": name})
        save_result()


if __name__ == "__main__":
    try:
        {"candidates": run_candidates, "generate": run_generate, "train": run_train,
         "voice_candidates": run_voice_candidates, "short": run_short,
         "animate": run_animate}[TASK["mode"]]()
        result["ok"] = True
    except Exception as e:  # sunucu hatayı result.json'dan okur
        result["ok"] = False
        result["error"] = f"{type(e).__name__}: {e}"[:1500]
        traceback.print_exc()
    save_result()
