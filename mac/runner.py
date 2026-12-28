"""YEPHIEL GPU işleri, Mac mini (Apple Silicon) sürümü. kaggle/runner.py'nin yerel karşılığı.

Kullanım: runner.py <çalışma klasörü>   (api/app/visual/local.py başlatır)
Klasörde task.json ve assets/ hazırdır; çıktılar out/ altına, en sonda out/result.json yazılır.

Bu dosya yalnızca sırayı yönetir ve standart Python'dan başka bir şey istemez. Modeller ayrı ortamlarda
($YEPHIEL_TOOLS/image, voice, ltx) sırayla çalışır: paketleri birbiriyle çakışır ve bellek paylaşılamaz.

  candidates, generate, short : image_worker.py  (FLUX.2 Klein 4B, mflux)
  train                       : mflux-train      (FLUX.2 Klein base 4B)
  voice_candidates, short     : voice_worker.py  (VoxCPM2, ECAPA, Whisper; mlx-audio)
  animate                     : ltx-2-mlx        (LTX-2.5; konuşan sahnede ses dosyasıyla dudak eşleme)
"""
import json
import math
import os
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PHOTO_SIZE = (864, 1088)  # 4:5 dikey, 16'nın katı
TRAIN_MODEL = "flux2-klein-base-4b"
LORA_RANK = 32
VIDEO_FPS = 24


def sh(args, **kw):
    print("+", " ".join(map(str, args))[:400], flush=True)
    subprocess.run([str(a) for a in args], check=True, **kw)


class Runner:
    def __init__(self, work):
        self.work = Path(work)
        self.assets, self.out = self.work / "assets", self.work / "out"
        self.tools = Path(os.environ["YEPHIEL_TOOLS"])
        self.task = json.loads((self.work / "task.json").read_text(encoding="utf-8"))
        self.items = []

    # ---------- model süreçleri ----------
    def worker(self, env_name, script, spec):
        """İşçiyi kendi ortamında çalıştırır. İşçi yaptıklarının listesini spec["report"] dosyasına yazar."""
        spec_file, report = self.work / f"{env_name}.json", self.work / f"{env_name}.report.json"
        report.unlink(missing_ok=True)
        spec_file.write_text(json.dumps({**spec, "report": str(report)}, ensure_ascii=False), encoding="utf-8")
        sh([self.tools / env_name / "bin" / "python", HERE / script, spec_file])
        return json.loads(report.read_text(encoding="utf-8"))

    def images(self, wanted, lora, refs=()):
        """wanted: [{file, prompt, seed, size}] -> üretilebilen dosya adları."""
        done = self.worker("image", "image_worker.py", {
            "out": str(self.out), "images": wanted, "refs": [str(r) for r in refs],
            "lora": str(self.assets / "lora" / "yephiel.safetensors") if lora else None})
        if not done:
            raise RuntimeError("Hiç görsel üretilemedi")
        return set(done)

    # ---------- görevler ----------
    def candidates(self):
        names = self.task.get("edit_references") or sorted(p.name for p in (self.assets / "refs").iterdir())
        refs = [p for p in (self.assets / "refs" / n for n in names) if p.exists()][:4]
        items = [{**it, "file": f"cand_{i:03d}.jpg"} for i, it in enumerate(self.task["items"])]
        done = self.images([{"file": it["file"], "prompt": it["prompt"], "seed": it["seed"], "size": PHOTO_SIZE}
                            for it in items], lora=False, refs=refs)
        self.items = [it for it in items if it["file"] in done]

    def generate(self):
        wanted, items = [], []
        for it in self.task["items"]:
            for k, seed in enumerate(it["seeds"]):
                name = f"job{it['job_id']}_{k}.jpg"
                wanted.append({"file": name, "prompt": it["prompt"], "seed": seed, "size": PHOTO_SIZE})
                items.append({"job_id": it["job_id"], "seed": seed, "file": name})
        done = self.images(wanted, lora=True)
        self.items = [it for it in items if it["file"] in done]

    def voice_candidates(self):
        items = [{**it, "file": f"voice_{i:02d}.wav"} for i, it in enumerate(self.task["items"])]
        done = self.worker("voice", "voice_worker.py", {"out": str(self.out), "mode": "design", "lines": items})
        self.items = [{**it, **done[it["file"]]} for it in items if it["file"] in done]
        if not self.items:
            raise RuntimeError("Hiç ses üretilemedi")

    def short(self):
        wanted, images, lines = [], [], []
        for it in self.task["items"]:
            jid = it["job_id"]
            for sc in it["scenes"]:
                for k, seed in enumerate(sc["seeds"]):
                    name = f"j{jid}_s{sc['idx']:02d}_{k}.jpg"
                    wanted.append({"file": name, "prompt": sc["prompt"], "seed": seed, "size": self.task["size"]})
                    images.append({"kind": "image", "job_id": jid, "scene": sc["idx"], "seed": seed, "file": name})
            lines += [{"job_id": jid, "line": ln["idx"], "text": ln["text"], "seed": ln["seed"],
                       "file": f"j{jid}_l{ln['idx']:02d}.wav"} for ln in it["lines"]]
        v = self.task["voice"]
        # Ses önce: kısa sürer ve eksik seslendirme videoyu zaten durdurur.
        spoken = self.worker("voice", "voice_worker.py", {
            "out": str(self.out), "mode": "clone", "lines": lines, "ref": str(self.assets / v["ref"]),
            "prompt_text": v["prompt_text"], "tries": v["tries"], "min": v["min"]})
        done = self.images(wanted, lora=True)
        self.items = [it for it in images if it["file"] in done]
        self.items += [{"kind": "audio", "job_id": ln["job_id"], "line": ln["line"], "file": ln["file"],
                        **spoken[ln["file"]]} for ln in lines if ln["file"] in spoken]

    def animate(self):
        w, h = self.task["size"]
        errors = []
        for it in self.task["items"]:
            name = f"j{it['job_id']}_c{it['scene']:02d}.mp4"
            cmd = [self.tools / "ltx" / ".venv" / "bin" / "ltx-2-mlx"]
            if it.get("audio"):
                # Ses klip boyunca sürmeli; kısa kalan kısım sessizlikle dolar (ağız kapanır).
                wav = self.work / "padded.wav"
                sh(["ffmpeg", "-y", "-v", "error", "-i", self.assets / it["audio"], "-af",
                    f"apad=whole_dur={it['frames'] / VIDEO_FPS:.3f}", "-ar", "48000", wav])
                cmd += ["a2v", "--audio", wav]
            else:
                cmd += ["generate"]
            cmd += ["--distilled", "--model", os.environ["LTX_MODEL"], "--prompt", it["prompt"],
                    "--image", self.assets / it["still"], "-H", h, "-W", w, "-f", it["frames"],
                    "--frame-rate", VIDEO_FPS, "--seed", it["seed"] % 2**31, "-o", self.out / name]
            try:
                sh(cmd)
                self.items.append({"kind": "clip", "job_id": it["job_id"], "scene": it["scene"], "file": name})
            except subprocess.CalledProcessError as e:  # bir klip olmazsa ötekiler yine denenir
                errors.append(str(e.returncode))
        if errors and not self.items:
            raise RuntimeError("Hiç klip üretilemedi (LTX hatası; runner.log dosyasına bak)")

    def train(self):
        data = self.work / "train" / "images"
        shutil.rmtree(data.parent, ignore_errors=True)
        shutil.copytree(self.assets / "refs", data)
        photos = sorted(data.iterdir())
        for p in photos:
            what = self.task.get("captions", {}).get(p.name, "photo of a woman")
            p.with_suffix(".txt").write_text(f"{self.task['trigger']}, {what}", encoding="utf-8")
        cfg = data.parent / "train.json"
        cfg.write_text(json.dumps(train_config(data, len(photos), self.task["steps"], data.parent / "run")))
        sh([self.tools / "image" / "bin" / "mflux-train", "--config", cfg])
        extract_lora(data.parent / "run", self.out / "yephiel.safetensors")
        self.items = [{"file": "yephiel.safetensors", "images": len(photos)}]
        shutil.rmtree(data.parent, ignore_errors=True)

    MODES = {"candidates": candidates, "generate": generate, "train": train, "short": short,
             "voice_candidates": voice_candidates, "animate": animate}

    def log_tail(self):
        log = self.work / "runner.log"
        return log.read_text(errors="ignore").strip()[-500:] if log.exists() else ""

    def run(self):
        started = time.time()
        res = {"mode": self.task.get("mode"), "started": started, "ok": False}
        try:
            free_text_model()
            self.MODES[self.task["mode"]](self)
            res["ok"] = True
        except subprocess.CalledProcessError as e:  # asıl hatayı model süreci günlüğe yazdı; onu göster
            res["error"] = f"{Path(e.cmd[0]).name} hata verdi (kod {e.returncode}): {self.log_tail()}"
        except Exception as e:  # hata sunucuya result.json ile döner
            traceback.print_exc()
            res["error"] = str(e)[:600]
        res.update(items=self.items, finished=time.time())
        tmp = self.out / "result.json.tmp"
        tmp.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.out / "result.json")  # yarım yazılmış sonuç hiç görünmesin


def train_config(data, images, steps, output):
    """mflux'un FLUX.2 Klein kılavuzundaki ayarlar; 64 GB belleğe göre quantize + gradient checkpointing."""
    def targets(prefix, end, names):
        return [{"module_path": f"{prefix}.{{block}}.{n}", "blocks": {"start": 0, "end": end}, "rank": LORA_RANK,
                 "alpha": LORA_RANK} for n in names]

    epochs = max(1, math.ceil(steps / images))
    return {
        "model": TRAIN_MODEL, "data": str(data), "seed": 42, "steps": 40, "guidance": 1.0, "quantize": 8,
        "max_resolution": 768, "low_ram": False, "gradient_checkpointing": True,
        "training_loop": {"num_epochs": epochs, "batch_size": 1, "timestep_low": 25, "timestep_high": 40},
        "optimizer": {"name": "AdamW", "learning_rate": 1e-4},
        "checkpoint": {"output_path": str(output), "save_frequency": min(250, epochs * images)},
        "lora_layers": {"targets":
            targets("transformer_blocks", 5, [
                "attn.to_q", "attn.to_k", "attn.to_v", "attn.to_out", "attn.add_q_proj", "attn.add_k_proj",
                "attn.add_v_proj", "attn.to_add_out", "ff.linear_in", "ff.linear_out", "ff_context.linear_in",
                "ff_context.linear_out"])
            + targets("single_transformer_blocks", 20, ["attn.to_qkv_mlp_proj", "attn.to_out"])},
    }


def extract_lora(run_dir, dest):
    """Son kontrol noktasının (zip) içindeki LoRA dosyasını çıkarır."""
    zips = sorted(Path(run_dir).rglob("*checkpoint*.zip"))
    if not zips:
        raise RuntimeError("Eğitim kontrol noktası bırakmadı")
    with zipfile.ZipFile(zips[-1]) as z:
        names = [n for n in z.namelist() if "adapter" in n and n.endswith(".safetensors")]
        if not names:
            raise RuntimeError("Kontrol noktasında LoRA dosyası yok")
        with z.open(names[0]) as src, open(dest, "wb") as dst:
            shutil.copyfileobj(src, dst)


def free_text_model():
    """Ollama'daki metin modeli ~37 GB tutar; GPU işi başlamadan bellekten çıkarılır."""
    url, model = os.environ.get("OLLAMA_URL"), os.environ.get("OLLAMA_MODEL")
    if not url or not model:
        return
    req = urllib.request.Request(url.rstrip("/") + "/api/generate", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"model": model, "keep_alive": 0}).encode())
    try:
        urllib.request.urlopen(req, timeout=60).read()
    except OSError as e:
        print("metin modeli boşaltılamadı:", e, flush=True)


if __name__ == "__main__":
    Runner(sys.argv[1]).run()
