#!/usr/bin/env bash
# Yüz kontrol modellerini indirir ve doğrular (OpenCV Zoo; YuNet: MIT, SFace: Apache 2.0).
# Kullanım: scripts/get_face_models.sh <klasör>
set -euo pipefail
DIR="${1:-models}"
mkdir -p "$DIR"
BASE=https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models
sha() { if command -v sha256sum >/dev/null; then sha256sum -c --quiet -; else shasum -a 256 -c --quiet -; fi; }  # macOS: shasum
fetch() {
  local path="$1" sha="$2" out="$DIR/$(basename "$1")"
  if [ -f "$out" ] && echo "$sha  $out" | sha 2>/dev/null; then return; fi
  curl -fsSL --retry 4 -o "$out" "$BASE/$path"
  echo "$sha  $out" | sha
}
fetch face_detection_yunet/face_detection_yunet_2023mar.onnx 8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4
fetch face_recognition_sface/face_recognition_sface_2021dec.onnx 0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79
echo "Yüz modelleri hazır: $DIR"
