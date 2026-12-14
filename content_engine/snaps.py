"""السنابات الخام: نلقاوهم بالترتيب، نعرفو المدة والصوت، ونقيسو قوة الصوت كل نص ثانية."""
import hashlib
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

LOUD_STEP = 0.5  # ثانية: دقة منحنى الصوت


@dataclass
class Snap:
    idx: int            # رقم السناب في النهار (1، 2، 3...) — هذا اللي يشوفو Gemini
    path: Path
    duration: float
    has_audio: bool
    sha: str            # بصمة الملف (تفرّق السنابات حتى إذا تبدّل الترقيم)


def ffmpeg_bin():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise RuntimeError("FFmpeg ماهوش مثبّت (ولا imageio-ffmpeg).") from None


def ffprobe_bin():
    exe = shutil.which("ffprobe")
    if not exe:
        raise RuntimeError("ffprobe ماهوش مثبّت (يجي مع FFmpeg).")
    return exe


def file_sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()[:20]


def probe(path):
    """يرجّع (المدة بالثواني، فيه صوت ولا لا)."""
    result = subprocess.run(
        [ffprobe_bin(), "-v", "error", "-show_entries", "format=duration:stream=codec_type",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe ما قدرش يقرا {Path(path).name}")
    data = json.loads(result.stdout or "{}")
    duration = float(data.get("format", {}).get("duration") or 0)
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams", []))
    return duration, has_audio


def _order_key(path):
    match = re.match(r"^(\d+)", path.name)
    return (int(match.group(1)) if match else 999999, path.name)


def list_snaps(raw_dir, log=print):
    """كل ملفات .mp4 في المجلد بالترتيب (1.mp4، 2.mp4...). التصاور (.jpeg) نفوتوهم."""
    raw_dir = Path(raw_dir)
    if not raw_dir.is_dir():
        return []
    snaps = []
    files = sorted((p for p in raw_dir.iterdir() if p.is_file() and p.suffix.lower() == ".mp4"), key=_order_key)
    for path in files:
        try:
            duration, has_audio = probe(path)
        except Exception as error:
            log(f"⚠️ {path.name}: {error} — نفوتوه.")
            continue
        if duration < 1:
            continue
        snaps.append(Snap(len(snaps) + 1, path, duration, has_audio, file_sha(path)))
    return snaps


def loudness_curve(snap):
    """قوة الصوت (dB) كل LOUD_STEP ثانية. الضحك والصياح يبانو فيها كقمم."""
    if not snap.has_audio:
        return []
    rate = 8000
    proc = subprocess.run(
        [ffmpeg_bin(), "-v", "error", "-i", str(snap.path), "-vn", "-ac", "1", "-ar", str(rate),
         "-f", "s16le", "-"],
        capture_output=True, timeout=300,
    )
    if proc.returncode != 0 or not proc.stdout:
        return []
    samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    hop = int(rate * LOUD_STEP)
    count = len(samples) // hop
    if count == 0:
        return []
    frames = samples[: count * hop].reshape(count, hop)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-10)
    return [round(float(v), 1) for v in 20 * np.log10(rms)]


def loud_peaks(curve, top=3, min_gap=4.0):
    """أعلى لحظات الصوت (بالثواني)، متباعدة على الأقل min_gap ثانية."""
    if not curve:
        return []
    order = sorted(range(len(curve)), key=lambda i: curve[i], reverse=True)
    peaks = []
    for i in order:
        t = i * LOUD_STEP
        if all(abs(t - p) >= min_gap for p in peaks):
            peaks.append(t)
        if len(peaks) >= top:
            break
    return sorted(peaks)
