"""Ses işçisi: VoxCPM2 ile seslendirme, ECAPA ile ses kimliği kontrolü, Whisper ile kelime zamanları.

mac/runner.py kendi ortamında çalıştırır (mlx-audio). Girdi (spec.json):
  {out, report, mode: "design", lines: [{file, text, description, seed}]}
  {out, report, mode: "clone", ref, prompt_text, tries, min, lines: [{file, text, seed}]}
Rapor: {dosya: {duration, voice_score, words: [[kelime, başlangıç, bitiş], ...]}}

"clone" modunda her cümle en fazla `tries` kez okunur; hem sesi Yephiel'e benzeyen hem de metni doğru
okuyan ilk deneme alınır, hiçbiri tutmazsa en iyisi kalır.
"""
import difflib
import json
import re
import sys
import traceback
from pathlib import Path

TTS = "mlx-community/VoxCPM2-bf16"
STT = "mlx-community/whisper-large-v3-turbo"
TEXT_MATCH_MIN = 0.7  # Whisper'ın duyduğu ile senaryo arasında aranan en düşük benzerlik


def norm(text):
    return re.sub(r"[^\w ]", "", text.replace("I", "ı").replace("İ", "i").lower())


def text_match(wanted, heard):
    return difflib.SequenceMatcher(None, norm(wanted), norm(heard), autojunk=False).ratio()


class Voice:
    def __init__(self, spec):
        from mlx_audio.stt.utils import load as load_stt
        from mlx_audio.tts.utils import load as load_tts
        self.spec, self.out = spec, Path(spec["out"])
        self.tts, self.stt = load_tts(TTS), None
        if spec["mode"] == "clone":
            from mlx_audio.codec.models.ecapa_tdnn import EcapaSpeakerEmbeddingExtractor
            self.stt = load_stt(STT)
            self.speaker = EcapaSpeakerEmbeddingExtractor.from_pretrained()
            self.ref = self.embed(spec["ref"])

    def embed(self, path):
        from mlx_audio.audio_io import read
        audio, _ = read(str(path), dtype="float32", sample_rate=16000, nchannels=1)
        return self.speaker.encode(audio.reshape(-1))

    def speak(self, text, seed, dest, **how):
        """Bir cümleyi okur, dosyaya yazar, süresini (sn) döner."""
        import mlx.core as mx
        import numpy as np
        from mlx_audio.audio_io import write
        mx.random.seed(seed)
        r = next(self.tts.generate(text=text, inference_timesteps=10, cfg_value=2.0, **how))
        audio = np.array(r.audio, dtype=np.float32).reshape(-1)
        write(str(dest), audio, r.sample_rate, format="wav")
        return round(len(audio) / r.sample_rate, 3)

    def listen(self, path):
        """Whisper'ın duyduğu metin ve kelime zamanları."""
        r = self.stt.generate(str(path), language="tr", word_timestamps=True)
        words = [[w["word"].strip(), round(float(w["start"]), 3), round(float(w["end"]), 3)]
                 for s in r.segments or [] for w in s.get("words") or []]
        return r.text, words

    def design(self, ln):
        return {"duration": self.speak(ln["text"], ln["seed"], self.out / ln["file"],
                                       instruct=ln["description"])}

    def clone(self, ln):
        import mlx.core as mx
        s, best = self.spec, None
        dest = self.out / ln["file"]
        for k in range(s["tries"]):
            tmp = dest.with_suffix(f".{k}.wav")
            dur = self.speak(ln["text"], ln["seed"] + k, tmp, ref_audio=s["ref"], prompt_audio=s["ref"],
                             prompt_text=s["prompt_text"])
            score = float(mx.sum(self.embed(tmp) * self.ref).item())
            heard, words = self.listen(tmp)
            match = text_match(ln["text"], heard)
            good = score >= s["min"] and match >= TEXT_MATCH_MIN
            print(f"{ln['file']} deneme {k + 1}: ses {score:.2f}, metin {match:.2f}", flush=True)
            if best is None or (good, score + match) > best[0]:
                best = ((good, score + match), tmp, {"duration": dur, "voice_score": round(score, 3),
                                                     "text_match": round(match, 3), "words": words})
            if good:
                break
        best[1].replace(dest)
        for old in self.out.glob(f"{dest.stem}.*.wav"):
            old.unlink()
        return best[2]


def main(spec):
    v, report = Voice(spec), {}
    for ln in spec["lines"]:
        try:
            report[ln["file"]] = v.design(ln) if spec["mode"] == "design" else v.clone(ln)
        except Exception:
            traceback.print_exc()
    return report


if __name__ == "__main__":
    s = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    Path(s["report"]).write_text(json.dumps(main(s), ensure_ascii=False), encoding="utf-8")
