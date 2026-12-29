"""فيديو واحد من عندك (تاع ضاري): نخدمو عليه كامل، بلا ما نقصّو منو حتى ثانية.

نفس خدمة الليل: الكلام ← Gemini يكتب العنوان والوصف والهاشتاغات ويختار «البداية القوية»
(2-3 ثواني من وسط الفيديو نعرضوها في الأول كتشويق، الفيديو يبقى كامل من بعدها) ←
ترجمة مصححة ← مونتاج ← clip_01.mp4 + clip_01.txt.
"""
import time
from pathlib import Path

from . import config
from .gemini import GeminiError, generate, model_name, text_part
from .pick import Clip, Part, _parse_hook, clean_title
from .pipeline import EngineResult, moment_keys, render_clips
from .snaps import LOUD_STEP, list_snaps, loudness_curve
from .state import State

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "caption": {"type": "STRING"},
        "hashtags": {"type": "ARRAY", "items": {"type": "STRING"}},
        "score": {"type": "NUMBER"},
        "reason": {"type": "STRING"},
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


def build_prompt(snap, segments, info, note):
    lines = [f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in segments] or ["(بدون كلام مفهوم)"]
    extra = []
    if info.get("caption"):
        extra.append(f"الكتابة فوق الفيديو: «{info['caption']}»")
    if info.get("scene"):
        extra.append(f"المشهد: {info['scene']}")
    if note:
        extra.append(f"ملاحظة من صاحب الحساب: {note}")
    return f"""أنت مونتير محترف لمقاطع تيك توك القصيرة.
عندك فيديو واحد كامل ({snap.duration:.0f} ثانية) من سنابات {config.INFLUENCER_NAME} مع ربعه.
الفيديو راح ينشر كامل كيما هو، بلا قص. المطلوب تكتب له المعلومات:

1. title: عنوان باللهجة {dialect()} من 3 إلى 9 كلمات يشرح الموقف بصدق ويشوّق. بالحروف العربية فقط (بدون كلمات إنجليزية) وبدون إيموجي. بدون كذب أو مبالغة ما صارت. بدون إساءة أو سخرية جارحة من أحد.
2. caption: وصف تيك توك سطر أو سطرين باللهجة {dialect()}، تقدر تحط فيه إيموجي.
3. hashtags: من 3 إلى 5 هاشتاقات عربية مرتبطة بالموقف (بدون #fyp).
4. hook (اختياري): أقوى 1.5 إلى 3 ثواني في الفيديو (الضحكة أو الجملة الأقوى): start + end بالثواني من بداية الفيديو. نعرضها في البداية كتشويق.
5. score: قوة الفيديو من 1 إلى 10 بصراحة.
6. reason: سطر قصير يشرح وش صاير في الفيديو.

{chr(10).join(extra)}

الكلام مكتوب آلياً (فيه أخطاء، افهم المعنى العام):
{chr(10).join(lines)}
"""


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
        try:
            from .vision import describe_snaps

            info = describe_snaps([snap], state, log).get(snap.idx) or {}
        except Exception as error:
            log(f"⚠️ قراية الصورة طاحت ({type(error).__name__}: {error}).")
        try:
            raw = generate([text_part(build_prompt(snap, segments, info, note))], SCHEMA, log,
                           label="Gemini (العنوان)", sticky=False)
            source = "gemini"
            log(f"🧠 Gemini ({model_name()}) كتب العنوان: «{clean_title(raw.get('title', ''))}»")
        except GeminiError as error:
            log(f"⚠️ Gemini طاح ({error}) — نكملو بلا عنوان.")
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
