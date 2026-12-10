"""Kaggle bağlantısı: ücretsiz GPU (haftada ~30 saat, T4 16 GB).

Sunucu GPU işini Kaggle'a "kernel" olarak gönderir, bitince çıktıyı indirir.
Kaggle'ın resmi komut satırı aracı (kaggle, Apache 2.0) kullanılır; anahtarlar
ortam değişkeninden okunur: KAGGLE_USERNAME + KAGGLE_KEY (veya KAGGLE_API_TOKEN).

İki Kaggle nesnesi kullanılır (ikisi de gizli):
  <kullanıcı>/yephiel-assets : veri seti (refs/ eğitim seti, lora/ eğitilmiş model)
  <kullanıcı>/yephiel-gpu    : GPU işi (kaggle/runner.py, görevi gömülü)
"""
from __future__ import annotations

import json
import os
from contextvars import ContextVar
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..config import settings

DATASET_SLUG = "yephiel-assets"
KERNEL_SLUG = "yephiel-gpu"
# Faz 6: her karakterin kendi gizli veri seti ve GPU işi var (yephiel: eski adlar korunur).
CHARACTER: ContextVar[str] = ContextVar("kaggle_character", default="yephiel")


def dataset_slug() -> str:
    c = CHARACTER.get()
    return DATASET_SLUG if c == "yephiel" else f"{c}-assets"


def kernel_slug() -> str:
    c = CHARACTER.get()
    return KERNEL_SLUG if c == "yephiel" else f"{c}-gpu"
RUNNER = Path(__file__).resolve().parents[3] / "kaggle" / "runner.py"


class KaggleNotConfigured(RuntimeError):
    pass


class KaggleError(RuntimeError):
    pass


def configured() -> bool:
    return bool(settings.kaggle_username and (settings.kaggle_key or settings.kaggle_api_token))


def runner_path() -> Path:
    p = Path(settings.kaggle_runner) if settings.kaggle_runner else RUNNER
    if not p.exists():
        raise KaggleError(f"runner.py bulunamadı: {p}")
    return p


def _env() -> dict:
    if not configured():
        raise KaggleNotConfigured("Kaggle anahtarı girilmemiş (GitHub Secrets > KAGGLE_USERNAME, KAGGLE_KEY)")
    env = dict(os.environ, KAGGLE_USERNAME=settings.kaggle_username)
    if settings.kaggle_key:
        env["KAGGLE_KEY"] = settings.kaggle_key
    if settings.kaggle_api_token:
        env["KAGGLE_API_TOKEN"] = settings.kaggle_api_token
    return env


def _cli(*args: str, timeout: int = 900) -> str:
    r = subprocess.run(["kaggle", *args], env=_env(), capture_output=True, text=True, timeout=timeout)
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        raise KaggleError(f"kaggle {args[0]} {args[1]}: {out.strip()[-600:]}")
    return out


def dataset_id() -> str:
    return f"{settings.kaggle_username}/{dataset_slug()}"


def kernel_id() -> str:
    return f"{settings.kaggle_username}/{kernel_slug()}"


def upload_assets(ref_paths: list[Path], lora_file: Path | None, first_time: bool,
                  extra: dict[str, list[Path]] | None = None) -> None:
    """Eğitim setini, varsa LoRA'yı ve Faz 3 dosyalarını (voice/: ses kimliği, stills/: canlandırılacak
    görseller) gizli Kaggle veri setine yükler."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "refs").mkdir()
        for p in ref_paths:
            shutil.copy(p, root / "refs" / p.name)
        for folder, paths in (extra or {}).items():
            (root / folder).mkdir(exist_ok=True)
            for p in paths:
                shutil.copy(p, root / folder / p.name)
        if lora_file and lora_file.exists():
            (root / "lora").mkdir()
            shutil.copy(lora_file, root / "lora" / "yephiel.safetensors")
        (root / "dataset-metadata.json").write_text(json.dumps({
            "title": dataset_slug(), "id": dataset_id(), "licenses": [{"name": "other"}]}))
        if first_time:
            _cli("datasets", "create", "-p", d, "-r", "tar", "-q")
        else:
            _cli("datasets", "version", "-p", d, "-m", "yephiel", "-r", "tar", "-d", "-q")


def dataset_ready() -> bool:
    out = _cli("datasets", "status", dataset_id(), timeout=120).lower()
    return "ready" in out


def push(task: dict) -> None:
    """GPU işini başlatır. Görev JSON'u runner.py'nin içine gömülür."""
    code = runner_path().read_text(encoding="utf-8")
    code = code.replace("__TASK_JSON__", json.dumps(task, ensure_ascii=False).replace('"""', ""))
    with tempfile.TemporaryDirectory() as d:
        Path(d, "runner.py").write_text(code, encoding="utf-8")
        Path(d, "kernel-metadata.json").write_text(json.dumps({
            "id": kernel_id(), "title": kernel_slug(), "code_file": "runner.py", "language": "python",
            "kernel_type": "script", "is_private": True, "enable_gpu": True, "enable_internet": True,
            "dataset_sources": [dataset_id()], "competition_sources": [], "kernel_sources": [],
            "model_sources": []}))
        _cli("kernels", "push", "-p", d, "--accelerator", "NvidiaTeslaT4", timeout=300)


def status() -> str:
    """'running' | 'complete' | 'error'"""
    out = _cli("kernels", "status", kernel_id(), timeout=120).lower()
    if "complete" in out:
        return "complete"
    if "error" in out or "cancel" in out:
        return "error"
    return "running"


def fetch_output(dest: Path) -> dict:
    """Çıktıları indirir; result.json içeriğini döner."""
    dest.mkdir(parents=True, exist_ok=True)
    _cli("kernels", "output", kernel_id(), "-p", str(dest), "-o", "-q", timeout=1800)
    found = list(dest.rglob("result.json"))
    if not found:
        log = next(iter(dest.rglob("*.log")), None)
        tail = log.read_text(errors="ignore")[-800:] if log else ""
        raise KaggleError("GPU işi sonuç bırakmadı. " + tail)
    res = json.loads(found[0].read_text())
    res["_dir"] = str(found[0].parent)
    return res
