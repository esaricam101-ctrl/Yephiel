"""Yerel GPU: işler Kaggle yerine bu Mac'te çalışır (Apple Silicon, MLX). Kota ve bekleme yoktur.

kaggle.py ile aynı arayüz. Her karakterin bir çalışma klasörü vardır (<veri>/gpu/<karakter>/):
  assets/   refs/, lora/, voice/, stills/, lines/  (Kaggle'daki veri setinin karşılığı)
  task.json görev · out/ çıktılar + result.json · run.json çalışan sürecin kimliği · runner.log
İşi mac/runner.py yapar. Ayrı süreç olarak başlar: API yeniden başlasa da iş sürer; API süreci run.json'dan
bulur. Süreç, sonuç yazmadan bittiyse (hata, elektrik kesintisi) iş "error" sayılır.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from ..config import settings
from .kaggle import CHARACTER, KaggleError

RUNNER = Path(__file__).resolve().parents[3] / "mac" / "runner.py"
LOG_TAIL = 700
# Model süreçlerine yalnızca bunlar geçer; Telegram, Meta vb. anahtarlar geçmez.
PASS_ENV = ("PATH", "HOME", "LANG", "TMPDIR", "HF_HOME", "HF_TOKEN", "USER")


class LocalError(KaggleError):
    """Yerel GPU hatası. KaggleError'dan türer: hattın hata işleyişi iki tarafta da aynı kalır."""


def tools_dir() -> Path:
    return Path(settings.local_tools_dir).expanduser().resolve()


def _needed() -> dict[str, Path]:
    t = tools_dir()
    return {"görsel modeli": t / "image" / "bin" / "python", "ses modeli": t / "voice" / "bin" / "python"}


def missing() -> str:
    return ", ".join(name for name, p in _needed().items() if not p.exists()) or "eksik yok"


def configured() -> bool:
    return RUNNER.exists() and all(p.exists() for p in _needed().values())


def video_ready() -> bool:
    return (tools_dir() / "ltx" / ".venv" / "bin" / "ltx-2-mlx").exists()


def root() -> Path:
    return Path(settings.media_dir).resolve().parent / "gpu"


def work_dir() -> Path:
    return root() / CHARACTER.get()


def upload_assets(ref_paths: list[Path], lora_file: Path | None, first_time: bool,
                  extra: dict[str, list[Path]] | None = None) -> None:
    assets = work_dir() / "assets"
    shutil.rmtree(assets, ignore_errors=True)
    folders = {"refs": ref_paths, **(extra or {})}
    for folder, paths in folders.items():
        (assets / folder).mkdir(parents=True, exist_ok=True)
        for p in paths:
            shutil.copy(p, assets / folder / p.name)
    if lora_file and lora_file.exists():
        (assets / "lora").mkdir()
        shutil.copy(lora_file, assets / "lora" / "yephiel.safetensors")


def dataset_ready() -> bool:
    return True


def push(task: dict) -> None:
    if not configured():
        raise LocalError(f"Yerel modeller kurulu değil: {missing()}")
    if any_running():
        raise LocalError("Başka bir yerel GPU işi sürüyor")
    work = work_dir()
    shutil.rmtree(work / "out", ignore_errors=True)
    (work / "run.json").unlink(missing_ok=True)
    (work / "out").mkdir(parents=True)
    (work / "task.json").write_text(json.dumps(task, ensure_ascii=False), encoding="utf-8")
    env = {k: os.environ[k] for k in PASS_ENV if k in os.environ}
    env.update(YEPHIEL_TOOLS=str(tools_dir()), LTX_MODEL=settings.ltx_model, OLLAMA_URL=settings.ollama_url,
               OLLAMA_MODEL=settings.ollama_model, PYTHONUNBUFFERED="1")
    with open(work / "runner.log", "wb") as logf:
        p = subprocess.Popen([sys.executable, str(RUNNER), str(work)], stdin=subprocess.DEVNULL, stdout=logf,
                             stderr=subprocess.STDOUT, env=env, start_new_session=True)
    (work / "run.json").write_text(json.dumps({"pid": p.pid, "born": _born(p.pid)}))


def _born(pid: int) -> str:
    """Sürecin başlama anı; süreç yoksa ya da ölüp temizlenmeyi bekliyorsa (zombi) boş."""
    r = subprocess.run(["ps", "-o", "stat=,lstart=", "-p", str(pid)], capture_output=True, text=True,
                       env={**os.environ, "LC_ALL": "C"})
    stat, _, born = r.stdout.strip().partition(" ")
    return "" if not stat or stat.startswith("Z") else " ".join(born.split())


def _running_pid(work: Path) -> int | None:
    """Çalışan işin süreç numarası. Başlama anı da tutmalı: numara başka bir programa geçmiş olabilir."""
    try:
        run = json.loads((work / "run.json").read_text())
    except (OSError, ValueError):
        return None
    return run["pid"] if run.get("born") and _born(run["pid"]) == run["born"] else None


def any_running() -> bool:
    return root().is_dir() and any(_running_pid(d) for d in root().iterdir() if d.is_dir())


def status() -> str:
    """'running' | 'complete' | 'error'"""
    work = work_dir()
    if _running_pid(work):
        return "running"
    return "complete" if (work / "out" / "result.json").exists() else "error"


def log_tail() -> str:
    try:
        return (work_dir() / "runner.log").read_text(errors="ignore").strip()[-LOG_TAIL:]
    except OSError:
        return ""


def fetch_output(dest: Path) -> dict:
    """Dosyalar zaten bu makinede; kopyalanmadan çıktı klasöründen okunur."""
    out = work_dir() / "out"
    try:
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise LocalError("GPU işi sonuç bırakmadı. " + log_tail()) from e
    res["_dir"] = str(out)
    return res


def cancel() -> None:
    """Runner'ı ve başlattığı model sürecini (aynı süreç grubu) durdurur."""
    pid = _running_pid(work_dir())
    if pid:
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
