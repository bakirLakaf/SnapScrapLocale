"""FFmpeg: يقص الأجزاء، يركّبهم، يحرق العنوان والترجمة، ويطلّع mp4 جاهز لتيك توك.

كلش في أمر FFmpeg واحد (ترميز واحد برك) باش الجودة ما تنقصش والوقت يكون قصير.
"""
import subprocess
from pathlib import Path

from . import config
from .snaps import ffmpeg_bin

W, H, FPS = config.WIDTH, config.HEIGHT, config.FPS


def _video_chain(index, label, zoom=False):
    chain = (
        f"[{index}:v:0]scale={W}:{H}:force_original_aspect_ratio=decrease,"
        f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,fps={FPS}"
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
        filters.append(_video_chain(video_index, f"v{k}", zoom=is_hook))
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
        "-c:v", "libx264", "-preset", config.VIDEO_PRESET, "-crf", str(config.VIDEO_CRF),
        "-threads", str(config.FFMPEG_THREADS),
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
        "-movflags", "+faststart", str(out_path.resolve()),
    ]
    result = subprocess.run(cmd, cwd=str(ass_path.parent), capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    if result.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"FFmpeg طاح في {out_path.name}: {result.stderr.strip()[-600:]}")
    return out_path
