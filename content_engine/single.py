"""فيديو واحد من عندك (تاع ضاري): نخدمو عليه كامل، بلا ما نقصّو منو حتى ثانية.

نفس خدمة الليل: الكلام ← Gemini يكتب العنوان والوصف والهاشتاغات ويختار «البداية القوية»
(2-3 ثواني من وسط الفيديو نعرضوها في الأول كتشويق، الفيديو يبقى كامل من بعدها) ←
ترجمة مصححة ← مونتاج ← clip_01.mp4 + clip_01.txt.
"""
import os
import subprocess
import tempfile
import time
from pathlib import Path

from . import config
from .gemini import GeminiError, generate, media_part, model_name, text_part
from .pick import Clip, Part, _parse_hook, clean_title
from .pipeline import EngineResult, moment_keys, render_clips
from .snaps import LOUD_STEP, ffmpeg_bin, list_snaps, loudness_curve
from .state import State

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "caption": {"type": "STRING"},
        "hashtags": {"type": "ARRAY", "items": {"type": "STRING"}},
        "score": {"type": "NUMBER"},
        "reason": {"type": "STRING"},
        "overlay": {"type": "STRING", "nullable": True},
        "hook": {
            "type": "OBJECT",
            "nullable": True,
            "properties": {"start": {"type": "NUMBER"}, "end": {"type": "NUMBER"}},
        },
    },
    "required": ["title", "caption", "hashtags", "score"],
}


def dialect():
    return getattr(config, "DIALECT", "السعودية")


def build_prompt(snap, segments, info, note, with_video=False):
    lines = [f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in segments] or ["(بدون كلام مفهوم)"]
    extra = []
    if info.get("caption"):
        extra.append(f"الكتابة فوق الفيديو: «{info['caption']}»")
    if info.get("scene") and not with_video:
        extra.append(f"المشهد (من صورة وحدة): {info['scene']}")
    if note:
        extra.append(f"ملاحظة من صاحب الحساب: {note}")
    names = f"\n{config.people_hint()}" if config.people_hint() else ""
    seen = ("الفيديو نفسو معاك: شوفو كامل واسمع الصوت قبل ما تكتب. "
            "الحدث اللي يصير قدام الكاميرا أهم من الكلام الجانبي."
            if with_video else "ما عندكش الفيديو، عندك الكلام والكتابة برك.")
    return f"""أنت مونتير محترف لمقاطع تيك توك القصيرة.
عندك فيديو واحد كامل ({snap.duration:.0f} ثانية) من سنابات {config.INFLUENCER_NAME}.
{seen}
الفيديو راح ينشر كامل كيما هو، بلا قص. المطلوب تكتب له المعلومات:

1. title: عنوان باللهجة {dialect()} من 3 إلى 9 كلمات يحكي **الحدث الأساسي** في الفيديو (مقلب، تحدي، موقف، ردة فعل...)
   ماشي كلمة جانبية من السوالف. يشوّق بصدق. بالحروف العربية فقط (بدون كلمات إنجليزية) وبدون إيموجي.
   بدون كذب أو مبالغة ما صارت. بدون إساءة أو سخرية جارحة من أحد.
2. caption: وصف تيك توك سطر أو سطرين باللهجة {dialect()}، تقدر تحط فيه إيموجي.
3. hashtags: من 3 إلى 5 هاشتاقات عربية مرتبطة بالموقف (بدون #fyp).
4. hook (اختياري): أقوى 1.5 إلى 3 ثواني في الفيديو (الضحكة أو اللحظة الأقوى): start + end بالثواني من بداية الفيديو. نعرضها في البداية كتشويق.
5. score: قوة الفيديو من 1 إلى 10 بصراحة.
6. reason: سطر قصير يشرح وش صاير في الفيديو.
7. overlay: الكتابة اللي فوق الفيديو (إذا كاينة) حرف بحرف، وإلا فارغ.

الأسماء: ما تذكر حتى اسم (حتى {config.INFLUENCER_NAME}) إلا إذا تسمعو في الفيديو ولا يبان مكتوب.
{config.INFLUENCER_NAME} يقدر ما يكونش في الفيديو. إذا ما عرفتش شكون، قول «الشباب» ولا «الربع».{names}

{chr(10).join(extra)}

الكلام مكتوب آلياً (فيه أخطاء، افهم المعنى العام):
{chr(10).join(lines)}
"""


def video_for_gemini(snap, log=print):
    """نسخة صغيرة من الفيديو (480p، صورتين في الثانية، صوت خفيف) باش Gemini يشوف ويسمع. None إذا ما صلحتش."""
    if not config.GEMINI_VIDEO or snap.duration > 300:
        return None
    handle, name = tempfile.mkstemp(suffix=".mp4")
    out = Path(name)
    try:
        os.close(handle)
        cmd = [ffmpeg_bin(), "-y", "-v", "error", "-i", str(snap.path),
               "-vf", "scale=-2:480,fps=2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "32",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "1", "-b:a", "48k", "-movflags", "+faststart", str(out)]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        size = out.stat().st_size if out.exists() else 0
        if result.returncode or not size:
            log(f"⚠️ نسخة Gemini تاع الفيديو ما خرجتش: {result.stderr.strip()[-160:]}")
            return None
        if size > config.GEMINI_VIDEO_MAX_MB * 1e6:
            log(f"ℹ️ الفيديو كبير على Gemini ({size / 1e6:.1f} MB): نكملو بالكلام والصورة برك.")
            return None
        return out.read_bytes()
    except (OSError, subprocess.TimeoutExpired) as error:
        log(f"⚠️ نسخة Gemini تاع الفيديو ما خرجتش ({type(error).__name__}).")
        return None
    finally:
        out.unlink(missing_ok=True)


def _fallback_hook(snap, curve):
    """بلا Gemini: الذروة هي أعلى صوت (ضحكة/صياح)."""
    if not curve or snap.duration < 8:
        return None
    t = max(range(len(curve)), key=curve.__getitem__) * LOUD_STEP
    return {"start": max(0.0, t - 1.0), "end": min(snap.duration, t + 1.5)}


def describe(snap, segments, curve, state, log, note=""):
    """يرجّع Clip واحد يغطي الفيديو كامل."""
    parts = [Part(snap.idx, 0.0, round(snap.duration, 2))]
    by_idx = {snap.idx: snap}
    raw, source = {}, "auto"
    if config.GEMINI_API_KEY:
        info = {}
        video = video_for_gemini(snap, log)
        # كي Gemini يشوف الفيديو كامل، ما نحتاجوش طلب «الصور» (صورة وحدة): يقرا الكتابة من الفيديو
        if not video:
            try:
                from .vision import describe_snaps

                info = describe_snaps([snap], state, log).get(snap.idx) or {}
            except Exception as error:
                log(f"⚠️ قراية الصورة طاحت ({type(error).__name__}: {error}).")
        attempts = []
        if video:
            attempts.append(("الفيديو", [media_part(video, "video/mp4"),
                                         text_part(build_prompt(snap, segments, info, note, with_video=True))]))
        attempts.append(("الكلام", [text_part(build_prompt(snap, segments, info, note))]))
        # «request» ماشي «parts»: parts هي أجزاء المقطع (Part) وتلزمنا من بعد للـ hook
        for what, request in attempts:
            try:
                raw = generate(request, SCHEMA, log, label=f"Gemini (العنوان من {what})", sticky=False,
                               timeout=config.GEMINI_TITLE_TIMEOUT)
                source = "gemini"
                log(f"🧠 Gemini ({model_name()}) شاف {what} وكتب العنوان: «{clean_title(raw.get('title', ''))}»")
                if what == "الفيديو":
                    # نفس الشكل تاع «الصور»: الترجمة تستعمل الكتابة فوق الفيديو كسياق
                    overlay = str(raw.get("overlay") or "").strip()
                    state.save_cached("vision", snap.sha, {"caption": overlay, "scene": str(raw.get("reason") or "")})
                break
            except GeminiError as error:
                log(f"⚠️ Gemini طاح بـ{what} ({error})"
                    + (" — نعاودو بالكلام برك." if what == "الفيديو" else " — نكملو بلا عنوان."))
    else:
        log("ℹ️ ما كانش GEMINI_API_KEY — بلا عنوان.")

    hook_raw = raw.get("hook") if source == "gemini" else _fallback_hook(snap, curve)
    hook = None
    if config.HOOK_TEASER and isinstance(hook_raw, dict):
        hook = _parse_hook({"snap": snap.idx, **hook_raw}, by_idx, parts)
    title = clean_title(raw.get("title", "")) or clean_title(note)
    caption = (raw.get("caption") or "").strip()
    if not caption or caption == title:
        caption = note if note and clean_title(note) != title else f"من سنابات {config.INFLUENCER_NAME} 😂"
    hashtags = [h if h.startswith("#") else f"#{h}" for h in (raw.get("hashtags") or [])][:5]
    try:
        score = float(raw.get("score") or 7)
    except (TypeError, ValueError):
        score = 7.0
    return Clip(title=title, caption=caption, hashtags=hashtags, parts=parts, hook=hook,
                score=score, reason=str(raw.get("reason") or "فيديو من عندك"), source=source)


def build_single_clip(raw_dir, out_dir, date_str, log=print, note="", is_sent=None):
    """raw_dir فيه فيديو واحد (.mp4). يرجّع EngineResult بمقطع واحد (ولا فارغ)."""
    started = time.time()
    snaps = list_snaps(raw_dir, log)
    if not snaps:
        log("❌ الفيديو ما يتقراش (ماشي mp4 صالح).")
        return EngineResult()
    snap = snaps[0]
    log(f"🎞️ الفيديو: {snap.duration / 60:.1f} دقيقة{'' if snap.has_audio else ' (بلا صوت)'}.")
    if snap.duration > config.MAX_CLIP_SEC:
        log(f"⚠️ الفيديو أطول من {config.MAX_CLIP_SEC / 60:.0f} دقايق: يوتيوب يحسبو فيديو عادي ماشي Short.")

    state = State()
    segments = state.get_transcript(snap.sha)
    if segments is None:
        try:
            from .transcribe import transcribe

            segments = transcribe(snap, log)
            state.save_transcript(snap.sha, segments)
        except Exception as error:
            log(f"⚠️ Whisper طاح ({type(error).__name__}: {error}) — نكملو بلا ترجمة.")
            segments = []
    log(f"📝 {len(segments)} جمل في الفيديو.")

    clip = describe(snap, segments, loudness_curve(snap), state, log, note)
    state.save()
    by_idx = {snap.idx: snap}
    keys = moment_keys(clip, by_idx)
    if is_sent and is_sent(keys):
        log("⏭️ هاذ الفيديو تعدّل وتبعث من قبل.")
        return EngineResult(mode=clip.source, snaps=1, skipped=1, skipped_keys=keys)
    return render_clips([clip], by_idx, {snap.idx: segments}, state, Path(out_dir), log,
                        mode=clip.source, started=started)
