"""FFmpeg: يقص الأجزاء، يركّبهم، يحرق العنوان والترجمة، ويطلّع mp4 جاهز لتيك توك.

كلش في أمر FFmpeg واحد (ترميز واحد برك) باش الجودة ما تنقصش والوقت يكون قصير.
"""
import subprocess
from pathlib import Path

from . import config
from .snaps import ffmpeg_bin

W, H, FPS = config.WIDTH, config.HEIGHT, config.FPS


def _video_chain(index, label, length, zoom=False):
    # trim: كل جزء ياخذ المدة اللي حسبنا بيها وقت الترجمة بالضبط. بلا هذا، كل سناب يزيد
    # صورة (0.03ث) والفرق يتجمّع في المقاطع اللي فيها بزاف سنابات → الترجمة تتأخر
    chain = (
        f"[{index}:v:0]scale={W}:{H}:force_original_aspect_ratio=decrease,"
        f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,fps={FPS},"
        f"trim=end={length:.3f},setpts=PTS-STARTPTS"
    )
    if zoom:
        # الذروة اللي في البداية: زوم خفيف باش يبان بلي هو "تشويق"
        zw, zh = int(W * 1.12) // 2 * 2, int(H * 1.12) // 2 * 2
        chain += f",scale={zw}:{zh},crop={W}:{H}"
    # setsar في الآخر: الزوم يبدّل نسبة البيكسل والـ concat يطيح إذا ما تساواوش
    return chain + f",setsar=1,format=yuv420p[{label}]"


def render_clip(segments, ass_path, out_path, log=print):
    """segments: [(snap, start, end, is_hook)] بالترتيب. ass_path: ملف الترجمة (نفس المجلد تاع الخدمة)."""
    out_path = Path(out_path)
    ass_path = Path(ass_path)
    cmd = [ffmpeg_bin(), "-y", "-v", "error"]
    filters, concat_in = [], []
    index = 0
    for k, (snap, start, end, is_hook) in enumerate(segments):
        length = end - start
        cmd += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(snap.path)]
        video_index = index
        index += 1
        filters.append(_video_chain(video_index, f"v{k}", length, zoom=is_hook))
        if snap.has_audio:
            audio_index = video_index
        else:
            # سناب بلا صوت: نزيدو سكات باش الـ concat ما يطيحش
            cmd += ["-f", "lavfi", "-t", f"{length:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
            audio_index = index
            index += 1
        filters.append(
            f"[{audio_index}:a:0]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"atrim=0:{length:.3f},asetpts=PTS-STARTPTS[a{k}]"
        )
        concat_in.append(f"[v{k}][a{k}]")

    n = len(segments)
    # مقطع طويل → جودة أقل شوية + سقف للـ bitrate باش يبقى تحت 50MB (حد تيليغرام)
    total = sum(end - start for _snap, start, end, _hook in segments)
    crf = config.VIDEO_CRF + (2 if total > 60 else 0)
    # 0.8 = هامش: x264 ساعات يفوت الـ maxrate شوية
    maxrate = int(config.MAX_FILE_MB * 8 * 1000 * 0.8 / max(total, 1.0)) - 160  # kbit/s للفيديو
    maxrate = max(800, min(maxrate, 8000))
    # الترجمة: نستعملو اسم الملف برك (FFmpeg يخدم من نفس المجلد) باش مسارات ويندوز ما تخربش الفلتر
    ass_arg = f"ass={ass_path.name}"
    if config.FONTS_DIR:
        ass_arg += f":fontsdir={Path(config.FONTS_DIR).as_posix()}"
    filters.append(f"{''.join(concat_in)}concat=n={n}:v=1:a=1[vc][ac]")
    filters.append(f"[vc]{ass_arg}[vout]")
    # صوت متوازن (-14 LUFS = مستوى تيك توك)
    filters.append("[ac]loudnorm=I=-14:TP=-1.5:LRA=11[aout]")

    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", config.VIDEO_PRESET, "-crf", str(crf),
        "-maxrate", f"{maxrate}k", "-bufsize", f"{maxrate * 2}k",
        "-threads", str(config.FFMPEG_THREADS),
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
        "-movflags", "+faststart", str(out_path.resolve()),
    ]
    result = subprocess.run(cmd, cwd=str(ass_path.parent), capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    if result.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"FFmpeg طاح في {out_path.name}: {result.stderr.strip()[-600:]}")
    return out_path


def extract_audio(segments, out_path):
    """صوت المقطع برك (WAV مونو 16kHz) باش Gemini يسمعو ويصحح الترجمة."""
    out_path = Path(out_path)
    cmd = [ffmpeg_bin(), "-y", "-v", "error"]
    filters, concat_in, index = [], [], 0
    for k, (snap, start, end, _hook) in enumerate(segments):
        length = end - start
        if snap.has_audio:
            cmd += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(snap.path)]
        else:
            cmd += ["-f", "lavfi", "-t", f"{length:.3f}", "-i", "anullsrc=r=16000:cl=mono"]
        filters.append(
            f"[{index}:a:0]aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono,"
            f"atrim=0:{length:.3f},asetpts=PTS-STARTPTS[a{k}]"
        )
        concat_in.append(f"[a{k}]")
        index += 1
    filters.append(f"{''.join(concat_in)}concat=n={len(segments)}:v=0:a=1[aout]")
    cmd += ["-filter_complex", ";".join(filters), "-map", "[aout]", "-c:a", "pcm_s16le", str(out_path)]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"ما قدرناش نخرّجو الصوت: {result.stderr.strip()[-300:]}")
    return out_path
