"""يربط كلش: سنابات ← كلام ← اختيار ← مونتاج ← clip_01.mp4 + clip_01.txt (الوصف)."""
import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .pick import pick_clips
from .render import render_clip
from .snaps import list_snaps, loudness_curve
from .state import State
from .correct import build_context, correct_lines
from .subtitles import build_ass, clip_lines, lines_to_words
from .vision import caption_groups, describe_snaps


@dataclass
class BuiltClip:
    video: Path
    caption_file: Path
    keys: list          # بصمات اللحظات (السجل يستعملهم باش ما يعاودش يبعث)
    title: str
    score: float
    source: str
    length: float


@dataclass
class EngineResult:
    clips: list = field(default_factory=list)
    mode: str = "empty"     # gemini / auto / saved / empty
    snaps: int = 0
    skipped: int = 0
    skipped_keys: list = field(default_factory=list)  # بصمات المقاطع اللي تفاتو (تبعثو من قبل)


def moment_keys(clip, snaps_by_idx):
    return [f"{snaps_by_idx[p.snap].sha}@{p.start:.1f}-{p.end:.1f}" for p in clip.parts]


def caption_text(clip):
    lines = []
    if clip.title:
        lines.append(clip.title)
    if clip.caption:
        lines.append(clip.caption)
    if config.SHOW_CREDIT:
        lines.append(f"📸 من سنابات {config.INFLUENCER_NAME} (سناب: {config.SNAP_HANDLE})")
    # «#مقلب الشطة» → «#مقلب_الشطة»: هاشتاق فيه فراغ يتقسم ويروح نصو
    tags = ["#" + "_".join(t.lstrip("#").split()) for t in config.BASE_HASHTAGS.split() + list(clip.hashtags or [])]
    tags = list(dict.fromkeys(t for t in tags if t != "#"))
    lines.append(" ".join(tags))
    return "\n".join(lines)


def build_clips(raw_dir, out_dir, date_str, log=print, is_sent=None, force=False):
    """يرجّع EngineResult. is_sent(keys) → True إذا المقطع تبعث من قبل (نفوتو المونتاج تاعو)."""
    started = time.time()
    out_dir = Path(out_dir)
    snaps = list_snaps(raw_dir, log)
    if not snaps:
        log("ℹ️ ما كانش سنابات فيديو في هذا النهار.")
        return EngineResult()
    by_idx = {s.idx: s for s in snaps}
    total_min = sum(s.duration for s in snaps) / 60
    log(f"🎞️ {len(snaps)} سنابات فيديو ({total_min:.1f} دقيقة).")

    state = State()

    # 1. قوة الصوت
    curves = {s.idx: loudness_curve(s) for s in snaps}

    # 2. الكلام ← نص (مع الكاش)
    transcripts, whisper_ok, t0 = {}, True, time.time()
    for snap in snaps:
        cached = state.get_transcript(snap.sha)
        if cached is not None:
            transcripts[snap.idx] = cached
            continue
        if not whisper_ok:
            transcripts[snap.idx] = []
            continue
        try:
            from .transcribe import transcribe

            segments = transcribe(snap, log)
            state.save_transcript(snap.sha, segments)
            transcripts[snap.idx] = segments
            log(f"   📝 سناب {snap.idx}/{len(snaps)}: {len(segments)} جمل")
        except Exception as error:
            log(f"⚠️ Whisper طاح ({type(error).__name__}: {error}) — نكملو بلا ترجمة.")
            whisper_ok = False
            transcripts[snap.idx] = []
    log(f"📝 الكلام تكتب في {time.time() - t0:.0f} ثانية.")

    # 3. الاختيار (نفس الاختيارات إذا عاودنا نفس النهار بنفس السنابات)
    clips = None if force else state.get_picks(date_str, snaps)
    if clips:
        mode = "saved"
        log("♻️ نفس سنابات التشغيل اللي فات — نستعملو نفس الاختيارات.")
    else:
        # 3أ. الكتابة اللي فوق كل سناب → السنابات اللي عندهم نفس الكتابة = نفس القصة
        vision, groups = {}, {}
        if config.GEMINI_API_KEY:
            t1 = time.time()
            try:
                vision = describe_snaps(snaps, state, log)
                groups = caption_groups(snaps, vision)
            except Exception as error:
                log(f"⚠️ قراية الكتابة في السنابات طاحت ({type(error).__name__}: {error}).")
            captioned = sum(1 for v in vision.values() if v.get("caption"))
            stories = len({g for g in groups.values() if g is not None})
            log(f"👁️ {captioned} سنابات فيهم كتابة → {stories} قصص ({time.time() - t1:.0f} ثانية).")
        clips, mode = pick_clips(snaps, transcripts, curves, log, vision=vision, groups=groups)
        if mode == "gemini":  # الاختيار الأوتوماتيكي يعطي نفس النتيجة وحدو، ما يحتاجش يتحفظ
            state.save_picks(date_str, clips, snaps)
    state.save()
    if not clips:
        log("ℹ️ ما لقينا حتى لحظة تستاهل مقطع.")
        return EngineResult(mode=mode, snaps=len(snaps))

    # 4. المونتاج
    return render_clips(clips, by_idx, transcripts, state, out_dir, log, is_sent=is_sent,
                        mode=mode, started=started)


def render_clips(clips, by_idx, transcripts, state, out_dir, log=print, is_sent=None,
                 mode="gemini", started=None):
    """المونتاج: لكل مقطع ترجمة مصححة + ASS + ffmpeg ← clip_NN.mp4 + clip_NN.txt + clips.json.

    يستعملوه build_clips (سنابات الليل) و build_single_clip (فيديو من عندك).
    """
    started = started or time.time()
    out_dir = Path(out_dir)
    snaps = list(by_idx.values())
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in list(out_dir.glob("clip_*.mp4")) + list(out_dir.glob("clip_*.txt")):
        old.unlink()
    work = out_dir / "_work"
    work.mkdir(exist_ok=True)

    result = EngineResult(mode=mode, snaps=len(snaps))
    summary = []
    for number, clip in enumerate(clips, start=1):
        keys = moment_keys(clip, by_idx)
        if is_sent and is_sent(keys):
            result.skipped += 1
            log(f"⏭️ المقطع {number} تبعث من قبل، نفوتوه.")
            continue
        episode = state.episode_for("|".join(keys))

        segments = []
        if clip.hook:
            segments.append((by_idx[clip.hook.snap], clip.hook.start, clip.hook.end, True))
        segments += [(by_idx[p.snap], p.start, p.end, False) for p in clip.parts]
        timeline, offset = [], 0.0
        for snap, start, end, _hook in segments:
            timeline.append((snap.idx, start, end, offset))
            offset += end - start

        # الترجمة: Whisper (التوقيت) + Gemini يسمع الصوت ويصحح الكلمات
        lines = clip_lines(timeline, transcripts)
        lines = correct_lines(segments, lines, state, "|".join(keys) + ("#hook" if clip.hook else ""),
                              work, log, context=build_context(clip, by_idx, transcripts, state),
                              duration=offset)
        ass = work / f"clip_{number:02d}.ass"
        ass.write_text(
            build_ass(offset, clip.title, f"{config.SERIES_NAME} • الحلقة {episode}",
                      f"Snapchat: {config.SNAP_HANDLE}" if config.SHOW_CREDIT else "",
                      lines_to_words(lines)),
            encoding="utf-8",
        )
        video = out_dir / f"clip_{number:02d}.mp4"
        t1 = time.time()
        try:
            render_clip(segments, ass, video, log)
        except Exception as error:
            log(f"❌ المقطع {number}: {error}")
            continue
        caption_file = video.with_suffix(".txt")
        caption_file.write_text(caption_text(clip), encoding="utf-8")
        result.clips.append(BuiltClip(video, caption_file, keys, clip.title, clip.score, clip.source, offset))
        log(f"🎬 مقطع {number}: «{clip.title or 'بلا عنوان'}» — {offset:.0f} ثانية، نقطة {clip.score:g} "
            f"({time.time() - t1:.0f}ث مونتاج)")
        summary.append({"file": video.name, "episode": episode, **clip.to_dict()})

    state.save()
    (out_dir / "clips.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    if os.environ.get("KEEP_WORK") != "1":
        shutil.rmtree(work, ignore_errors=True)
    log(f"✅ المونتاج الذكي: {len(result.clips)} مقاطع في {(time.time() - started) / 60:.1f} دقيقة "
        f"({'Gemini' if mode == 'gemini' else 'محفوظة' if mode == 'saved' else 'أوتوماتيكي'}).")
    return result
