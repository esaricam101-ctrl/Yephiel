"""FFmpeg montajı: sahneler + seslendirme + altyazı -> dikey Shorts videosu (sunucuda, 0 $).

Hareketsiz sahneler yavaş kaydırma (Ken Burns) ile canlandırılır; hareketli sahnelerde klip
kullanılır. Ses sahne sahne eklenir, altyazı cümle sürelerinden hesaplanır (ses tanıma gerekmez,
çünkü her cümlenin sesi ayrı üretilir ve süresi bellidir). Sonuç: H.264 + AAC, 30 fps, 9:16.
"""
from __future__ import annotations

import random
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..config import settings

FPS = 30
PAD = 0.35            # cümleler arası nefes payı (sn)
MAX_SLOWDOWN = 1.6    # klip seslendirmeden kısaysa en fazla bu kadar yavaşlatılır, kalanı son kare
FONT = "DejaVu Sans"


class MontageError(RuntimeError):
    pass


@dataclass
class Scene:
    duration: float          # sahnenin toplam süresi (ses + PAD)
    image: Path              # her zaman var (klip başarısızsa bu kullanılır)
    clip: Path | None = None
    audio: Path | None = None
    text: str = ""


def run(args: list[str], timeout: int = 900) -> str:
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise MontageError(f"{Path(args[0]).name}: {(r.stderr or r.stdout)[-700:]}")
    return r.stdout


def available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def duration(path: Path) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)])
    return float(out.strip() or 0)


def size() -> tuple[int, int]:
    return settings.video_width, settings.video_height


def _enc(fast: bool = True) -> list[str]:
    return ["-c:v", "libx264", "-preset", "ultrafast" if fast else "veryfast", "-crf", "17" if fast else "21",
            "-pix_fmt", "yuv420p", "-r", str(FPS)]


def still_segment(img: Path, out: Path, dur: float, variant: int) -> None:
    """Görseli hafif yakınlaştırıp yavaşça kaydırır; her sahne farklı yöne."""
    w, h = size()
    sw, sh = int(w * 1.12) // 2 * 2, int(h * 1.12) // 2 * 2
    p = f"(t/{dur:.3f})"
    moves = [(f"(iw-{w})*{p}", f"(ih-{h})/2"), (f"(iw-{w})*(1-{p})", f"(ih-{h})/2"),
             (f"(iw-{w})/2", f"(ih-{h})*{p}"), (f"(iw-{w})/2", f"(ih-{h})*(1-{p})")]
    x, y = moves[variant % len(moves)]
    vf = (f"scale={sw}:{sh}:force_original_aspect_ratio=increase:flags=lanczos,crop={sw}:{sh},"
          f"crop={w}:{h}:x='{x}':y='{y}',setsar=1,format=yuv420p")
    run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(FPS), "-i", str(img), "-t", f"{dur:.3f}",
         "-vf", vf, *_enc(), "-an", str(out)])


def clip_segment(clip: Path, out: Path, dur: float) -> None:
    """Klibi dikey kadraja oturtur; seslendirme daha uzunsa biraz yavaşlatır, gerekirse son kareyi tutar."""
    w, h = size()
    cd = max(duration(clip), 0.1)
    slow = min(max(dur / cd, 1.0), MAX_SLOWDOWN)
    hold = max(0.0, dur - cd * slow) + 0.5
    vf = (f"setpts={slow:.4f}*PTS,scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
          f"crop={w}:{h},fps={FPS},tpad=stop_mode=clone:stop_duration={hold:.3f},setsar=1,format=yuv420p")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-t", f"{dur:.3f}", "-vf", vf, *_enc(), "-an", str(out)])


def concat(parts: list[Path], out: Path) -> None:
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in parts))
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])


def audio_track(scenes: list[Scene], out: Path, music: Path | None = None) -> None:
    """Her sahnenin sesini sahne süresine tamamlar ve uç uca ekler; varsa altına kısık müzik koyar."""
    args, filt, labels = ["ffmpeg", "-y", "-v", "error"], [], []
    for i, sc in enumerate(scenes):
        if sc.audio:
            args += ["-i", str(sc.audio)]
        else:
            args += ["-f", "lavfi", "-t", f"{sc.duration:.3f}", "-i", "anullsrc=r=48000:cl=mono"]
        filt.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=mono,apad=whole_dur={sc.duration:.3f},"
                    f"atrim=0:{sc.duration:.3f}[a{i}]")
        labels.append(f"[a{i}]")
    filt.append(f"{''.join(labels)}concat=n={len(scenes)}:v=0:a=1[voice]")
    final = "[voice]"
    if music:
        total = sum(s.duration for s in scenes)
        args += ["-stream_loop", "-1", "-i", str(music)]
        m = len(scenes)
        filt.append(f"[{m}:a]aresample=48000,aformat=channel_layouts=mono,volume=0.12,atrim=0:{total:.3f},"
                    f"afade=t=out:st={max(total - 2, 0):.3f}:d=2[bg]")
        filt.append("[voice][bg]amix=inputs=2:duration=first:normalize=0[mix]")
        final = "[mix]"
    args += ["-filter_complex", ";".join(filt), "-map", final, "-c:a", "pcm_s16le", str(out)]
    run(args)


# ---------- altyazı ----------
def chunks(text: str, max_words: int = 4, max_chars: int = 24) -> list[str]:
    out, cur = [], []
    for w in text.split():
        if cur and (len(cur) >= max_words or len(" ".join(cur + [w])) > max_chars):
            out.append(" ".join(cur))
            cur = []
        cur.append(w)
    if cur:
        out.append(" ".join(cur))
    return out


def cues(scenes: list[Scene]) -> list[tuple[float, float, str]]:
    """Her cümleyi 2-4 kelimelik parçalara böler, sesin süresine harf sayısıyla orantılı dağıtır."""
    res, t = [], 0.0
    for sc in scenes:
        speech = max(sc.duration - PAD, 0.3)
        parts = chunks(sc.text)
        total = sum(len(p) for p in parts) or 1
        s = t
        for p in parts:
            d = speech * len(p) / total
            res.append((s, s + d, p))
            s += d
        t += sc.duration
    return res


def _ts(sec: float) -> str:
    cs = int(round(sec * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _esc(s: str) -> str:
    return s.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def ass(cue_list: list[tuple[float, float, str]], out: Path, label: str = "") -> None:
    w, h = size()
    k = h / 1920
    head = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {w}\nPlayResY: {h}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Sub,{FONT},{int(78 * k)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,"
        f"{max(1, int(6 * k))},{max(1, int(2 * k))},2,60,60,{int(560 * k)},1\n"
        f"Style: Label,{FONT},{int(34 * k)},&H40FFFFFF,&H40FFFFFF,&H80000000,&H00000000,0,0,0,0,100,100,0,0,1,"
        f"{max(1, int(2 * k))},0,7,40,40,{int(120 * k)},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines = [f"Dialogue: 0,{_ts(a)},{_ts(b)},Sub,,0,0,0,,{_esc(t)}" for a, b, t in cue_list]
    if label:
        lines.append(f"Dialogue: 1,{_ts(0)},{_ts(4)},Label,,0,0,0,,{_esc(label)}")
    out.write_text(head + "\n".join(lines) + "\n", encoding="utf-8")


def pick_music() -> Path | None:
    d = Path(settings.music_dir)
    files = [p for p in d.glob("*") if p.suffix.lower() in (".mp3", ".m4a", ".wav", ".ogg")] if d.is_dir() else []
    return random.choice(files) if files else None


def render(scenes: list[Scene], out: Path, work: Path, label: str = "") -> dict:
    """Tüm videoyu üretir. Dönen bilgi: süre, sahne sayısı, kullanılan klip sayısı, müzik."""
    if not available():
        raise MontageError("Sunucuda ffmpeg yok")
    work.mkdir(parents=True, exist_ok=True)
    parts = []
    for i, sc in enumerate(scenes):
        seg = work / f"seg_{i:02d}.mp4"
        if sc.clip:
            clip_segment(sc.clip, seg, sc.duration)
        else:
            still_segment(sc.image, seg, sc.duration, i)
        parts.append(seg)
    video = work / "video.mp4"
    concat(parts, video)
    audio = work / "audio.wav"
    music = pick_music()
    audio_track(scenes, audio, music)
    subs = work / "subs.ass"
    ass(cues(scenes), subs, label)
    sub_path = subs.resolve().as_posix().replace(":", r"\:")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-i", str(audio), "-vf", f"ass='{sub_path}'",
         *_enc(fast=False), "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-shortest",
         "-movflags", "+faststart", str(out)], timeout=1800)
    return {"duration": round(duration(out), 2), "scenes": len(scenes),
            "clips": sum(1 for s in scenes if s.clip), "music": music.name if music else None}


def frames(video: Path, dest: Path, per_second: float = 2.0) -> list[Path]:
    """Klipten yüz kontrolü için kareler çıkarır."""
    dest.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vf", f"fps={per_second}", "-q:v", "3",
         str(dest / "f_%03d.jpg")])
    return sorted(dest.glob("f_*.jpg"))
