"""GPU işlerinin nerede çalışacağını seçer: Kaggle'ın ücretsiz GPU'su veya Mac mini'nin kendisi.

GPU_BACKEND=kaggle : (varsayılan) işler Kaggle'a gönderilir, bkz. kaggle.py
GPU_BACKEND=local  : işler bu makinede, Apple'ın GPU'sunda çalışır, bkz. local.py ve mac/runner.py

İki tarafın da görev (task) ve sonuç (result.json) biçimi aynıdır. Hangi tarafın kullanılacağına her
çağrıda bakılır; hattın geri kalanı farkı bilmez.
"""
from __future__ import annotations

from pathlib import Path

from ..config import settings
from . import kaggle, local

CHARACTER = kaggle.CHARACTER  # hangi karakterin işi: iki taraf da bunu okur


def is_local() -> bool:
    return settings.gpu_backend == "local"


def _backend():
    return local if is_local() else kaggle


def configured() -> bool:
    return _backend().configured()


def label() -> str:
    return "Bu Mac (yerel, sınırsız)" if is_local() else "Kaggle (ücretsiz, haftada ~30 saat)"


def missing_text() -> str:
    """configured() False iken kullanıcıya gösterilecek açıklama."""
    if is_local():
        return f"Yerel modeller kurulu değil ({local.missing()}; bkz. docs/MAC-MINI.md)"
    return "Kaggle anahtarı girilmemiş (ücretsiz GPU için gerekli, bkz. docs/FAZ2.md)"


def failure_text() -> str:
    """İş, sonuç bırakmadan öldüyse gösterilecek neden."""
    if is_local():
        return "Mac'teki iş yarıda kaldı. " + local.log_tail()
    return "Kaggle işi hata verdi (haftalık ücretsiz GPU kotası dolmuş olabilir)"


def upload_assets(ref_paths: list[Path], lora_file: Path | None, first_time: bool,
                  extra: dict[str, list[Path]] | None = None) -> None:
    _backend().upload_assets(ref_paths, lora_file, first_time, extra=extra)


def dataset_ready() -> bool:
    return _backend().dataset_ready()


def push(task: dict) -> None:
    _backend().push(task)


def status() -> str:
    return _backend().status()


def fetch_output(dest: Path) -> dict:
    return _backend().fetch_output(dest)


def cancel() -> None:
    """Süresi dolan işi durdurur. Kaggle kendi oturum sınırında zaten durdurur."""
    if is_local():
        local.cancel()


def busy() -> bool:
    """Bu makinenin belleği şu an bir GPU işiyle dolu mu? (Yerel metin modeli o sırada kullanılmaz.)"""
    return is_local() and local.any_running()
