"""Yüz benzerliği kapısı.

Kural: üretilen her görselin yüzü referans setine yeterince benzemeli
(character.look.face_similarity_min). Benzemeyen görsel otomatik reddedilir,
insan onayına bile gitmez.

Model: OpenCV Zoo'daki YuNet (yüz bulma, MIT lisansı) + SFace (yüz tanıma,
Apache 2.0 lisansı). İkisi de ticari kullanıma açık; InsightFace'in hazır
modelleri (ticari kullanıma kapalı) kullanılmaz. Küçük ve CPU'da çalışır
(GPU gerekmez, görsel başına ~0,1 sn).

Skor: üretilen yüzün referans yüzlerle kosinüs benzerliklerinin en yüksek
3 tanesinin ortalaması (0..1). Ölçüm (9 Aralık 2026, 5 referans):
  - Yephiel referansları kendi aralarında: 0,70–0,86 (ref-01 selfie: ~0,49)
  - Farklı yüzlü "Yephiel benzeri" denemeler: 0,28–0,40
Eşik başta 0,62; senin "bu o / değil" seçimlerinle /api/face/calibrate ayarlar.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..config import settings

DETECTOR_FILE = "face_detection_yunet_2023mar.onnx"
RECOGNIZER_FILE = "face_recognition_sface_2021dec.onnx"
TOP_K = 3

_lock = threading.Lock()
_models: tuple | None = None
_ref_cache: dict[tuple, np.ndarray] = {}


class FaceModelMissing(RuntimeError):
    pass


@dataclass
class FaceResult:
    score: float | None  # None: görselde yüz bulunamadı
    faces: int


def models_available() -> bool:
    d = Path(settings.face_model_dir)
    return (d / DETECTOR_FILE).exists() and (d / RECOGNIZER_FILE).exists()


def _load():
    global _models
    if _models is None:
        if not models_available():
            raise FaceModelMissing(
                f"Yüz modeli dosyaları yok: {settings.face_model_dir} (scripts/get_face_models.sh)")
        import cv2
        d = Path(settings.face_model_dir)
        det = cv2.FaceDetectorYN.create(str(d / DETECTOR_FILE), "", (320, 320), 0.8)
        rec = cv2.FaceRecognizerSF.create(str(d / RECOGNIZER_FILE), "")
        _models = (cv2, det, rec)
    return _models


def _decode(data: bytes):
    cv2, _, _ = _load()
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Görsel okunamadı")
    # Çok büyük görselleri küçült (hız); yüz bulma için 1600 px yeterli.
    h, w = img.shape[:2]
    if max(h, w) > 1600:
        k = 1600 / max(h, w)
        img = cv2.resize(img, (int(w * k), int(h * k)))
    return img


def embed(data: bytes) -> tuple[np.ndarray | None, int]:
    """Görseldeki en büyük yüzün 128 boyutlu imzası ve bulunan yüz sayısı."""
    with _lock:
        _, det, rec = _load()
        img = _decode(data)
        h, w = img.shape[:2]
        det.setInputSize((w, h))
        _, faces = det.detect(img)
        if faces is None or len(faces) == 0:
            return None, 0
        face = max(faces, key=lambda f: f[2] * f[3])
        feat = rec.feature(rec.alignCrop(img, face)).flatten().astype(np.float32)
    return feat / (np.linalg.norm(feat) + 1e-9), len(faces)


def reference_matrix(paths: list[Path]) -> np.ndarray:
    key = tuple(sorted((str(p), p.stat().st_mtime) for p in paths))
    if key not in _ref_cache:
        feats = [e for e, _ in (embed(p.read_bytes()) for p in paths) if e is not None]
        if not feats:
            raise ValueError("Referans görsellerde yüz bulunamadı")
        _ref_cache.clear()
        _ref_cache[key] = np.stack(feats)
    return _ref_cache[key]


def score_against(feat: np.ndarray, refs: np.ndarray, exclude_self: bool = False) -> float:
    sims = np.sort(refs @ feat)[::-1]
    if exclude_self:
        sims = sims[1:]  # referansın kendisiyle eşleşmesini (1,0) at
    top = sims[: min(TOP_K, len(sims))]
    return float(np.clip(top.mean(), 0.0, 1.0)) if len(top) else 0.0


def face_similarity(data: bytes, ref_paths: list[Path]) -> FaceResult:
    feat, n = embed(data)
    if feat is None:
        return FaceResult(None, 0)
    return FaceResult(round(score_against(feat, reference_matrix(ref_paths)), 4), n)


def passes(score: float | None, minimum: float) -> bool | None:
    if score is None:
        return False  # yüz yoksa geçmez
    return score >= minimum


def suggest_threshold(samples: list[tuple[float, bool]], default: float) -> dict:
    """Senin "bu o / değil" seçimlerinden eşik önerir.

    Öncelik: yanlış kişiyi asla geçirmemek. Bu yüzden eşik, "değil" dediğin
    en yüksek skorun biraz üstüne, ama "bu o" dediklerinin çoğunu kaçırmayacak
    yere konur.
    """
    yes = sorted(s for s, ok in samples if ok)
    no = sorted(s for s, ok in samples if not ok)
    if len(yes) < 5 or len(no) < 3:
        return {"threshold": default, "enough_data": False, "yes": len(yes), "no": len(no)}
    t = max(no[-1] + 0.01, default * 0.9)
    kept = sum(1 for s in yes if s >= t) / len(yes)
    return {"threshold": round(t, 3), "enough_data": True, "yes": len(yes), "no": len(no),
            "kept_ratio": round(kept, 2)}
