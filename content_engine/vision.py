"""Gemini يشوف صورة من كل سناب: يقرا الكتابة اللي حاطها ضاري فوقها (مثلاً "😭😂😂🏃") ويوصف المشهد.

علاش؟ السنابات اللي عندهم نفس الكتابة ورا بعض = نفس القصة.
المقطع لازم ياخذ القصة كاملة: ما يتقطعش حتى تتبدّل الكتابة.
"""
import difflib
import re
import subprocess

from . import config
from .gemini import GeminiError, generate, media_part, text_part
from .snaps import ffmpeg_bin

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "snaps": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "snap": {"type": "INTEGER"},
                    "caption": {"type": "STRING"},
                    "scene": {"type": "STRING"},
                },
                "required": ["snap", "caption", "scene"],
            },
        }
    },
    "required": ["snaps"],
}

PROMPT = """قدامك صورة وحدة من كل سناب (سنابات سناب شات لمؤثر __ORIGIN__، بالترتيب). قبل كل صورة رقم السناب.
لكل سناب رجّع:
- caption: الكتابة اللي حاطها صاحب السناب فوق الفيديو، بالضبط كما هي (حروف وإيموجي بنفس الترتيب).
  إذا ما فيه كتابة رجّع "". لا تكتب أسماء التطبيقات أو الوقت أو كتابة المكان (لوحات، شاشات).
- scene: وصف قصير للمشهد (من 5 إلى 12 كلمة): وين هم، كم واحد، وش يسوون.
رجّع كل السنابات اللي عطيتك، بنفس الأرقام."""


def snap_frame(snap, width=360):
    """صورة JPEG صغيرة من نص السناب (الكتابة غالباً تبان طول السناب)."""
    at = max(0.0, snap.duration * 0.5)
    result = subprocess.run(
        [ffmpeg_bin(), "-v", "error", "-ss", f"{at:.2f}", "-i", str(snap.path), "-frames:v", "1",
         "-vf", f"scale={width}:-2", "-q:v", "6", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
        capture_output=True, timeout=60,
    )
    return result.stdout if result.returncode == 0 and result.stdout else None


def describe_snaps(snaps, state, log=print):
    """يرجّع {رقم السناب: {"caption": ..., "scene": ...}}. يستعمل الكاش ويطلب غير اللي ناقص."""
    result, missing = {}, []
    for snap in snaps:
        cached = state.get_cached("vision", snap.sha)
        if cached is not None:
            result[snap.idx] = cached
        else:
            missing.append(snap)

    batch = max(5, config.VISION_BATCH)
    for start in range(0, len(missing), batch):
        group = missing[start:start + batch]
        parts = [text_part(PROMPT.replace("__ORIGIN__", config.ORIGIN))]
        sent = []
        for snap in group:
            frame = snap_frame(snap)
            if not frame:
                continue
            parts += [text_part(f"سناب {snap.idx}:"), media_part(frame, "image/jpeg")]
            sent.append(snap)
        if not sent:
            continue
        try:
            data = generate(parts, SCHEMA, log, label="Gemini (الصور)", temperature=0.2)
        except GeminiError as error:
            log(f"⚠️ ما قدرناش نقراو الكتابة تاع السنابات {sent[0].idx}–{sent[-1].idx}: {error}")
            break  # إذا طاح مرة، الباقي غالباً يطيح → ما نضيّعوش الوقت
        by_idx = {s.idx: s for s in sent}
        for item in data.get("snaps", []):
            try:
                idx = int(item.get("snap"))
            except (TypeError, ValueError):
                continue
            if idx not in by_idx:
                continue
            info = {"caption": (item.get("caption") or "").strip(), "scene": (item.get("scene") or "").strip()}
            result[idx] = info
            state.save_cached("vision", by_idx[idx].sha, info)
        log(f"   👁️ السنابات {sent[0].idx}–{sent[-1].idx}: الكتابة تقرات.")
    return result


def _norm(caption):
    return re.sub(r"\s+", "", caption or "")


def caption_groups(snaps, vision):
    """يجمع السنابات المتتالية اللي عندهم نفس الكتابة. يرجّع {رقم السناب: رقم القصة} (None = بلا كتابة)."""
    groups, current, previous = {}, 0, None
    for snap in snaps:
        caption = _norm((vision.get(snap.idx) or {}).get("caption"))
        if not caption:
            groups[snap.idx] = None
            previous = None
            continue
        # Gemini ساعات يقرا إيموجي ناقص → نقبلو التشابه الكبير
        same = previous and difflib.SequenceMatcher(None, previous, caption).ratio() >= 0.8
        if not same:
            current += 1
        groups[snap.idx] = current
        previous = caption
    return groups
