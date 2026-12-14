"""اختيار اللحظات: Gemini يقرا كلام النهار كامل ويختار أقوى المواقف ويكتب العناوين.

إذا ما كانش مفتاح Gemini ولا طاح: اختيار أوتوماتيكي بالصوت (أعلى ضحك/صياح + أكثر كلام).
"""
import json
import re
import time
from dataclasses import asdict, dataclass, field

import requests

from . import config
from .snaps import LOUD_STEP, loud_peaks

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


@dataclass
class Part:
    snap: int
    start: float
    end: float

    @property
    def length(self):
        return self.end - self.start


@dataclass
class Clip:
    title: str
    caption: str
    hashtags: list
    parts: list                 # [Part]
    hook: Part = None           # الذروة اللي نعرضوها في البداية (اختياري)
    score: float = 0
    reason: str = ""
    source: str = "gemini"      # gemini / auto

    @property
    def length(self):
        return sum(p.length for p in self.parts) + (self.hook.length if self.hook else 0)

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(data):
        parts = [Part(**p) for p in data.get("parts", [])]
        hook = Part(**data["hook"]) if data.get("hook") else None
        fields = {k: v for k, v in data.items() if k not in ("parts", "hook")}
        return Clip(parts=parts, hook=hook, **fields)


MAX_PARTS = 6  # السنابات قصيرة (~10 ثواني) → الموقف يقدر يمتد على عدة سنابات


class GeminiError(RuntimeError):
    pass


# ── نص الطلب ───────────────────────────────────────────────────────────────
def _fmt(t):
    return f"{t:.1f}"


def build_prompt(snaps, transcripts, curves):
    lines = []
    for snap in snaps:
        peaks = ", ".join(_fmt(t) for t in loud_peaks(curves.get(snap.idx, [])))
        lines.append(f"\n### سناب {snap.idx} | المدة {_fmt(snap.duration)} ثانية | أعلى صوت عند: {peaks or '-'}")
        segs = transcripts.get(snap.idx) or []
        if not segs:
            lines.append("(بدون كلام مفهوم)")
        for seg in segs:
            lines.append(f"[{_fmt(seg['start'])}-{_fmt(seg['end'])}] {seg['text']}")
    data = "\n".join(lines)

    return f"""أنت مونتير محترف لمقاطع تيك توك القصيرة.
عندك سنابات يوم كامل من حساب سناب شات للمؤثر السعودي {config.INFLUENCER_NAME} (@{config.SNAP_HANDLE}):
سوالف وجلسات مع ربعه (خيمة، بر، سيارة، قهوة). تحت تلقى كلام كل سناب مع الأوقات بالثواني من بداية السناب،
ومتى كان الصوت أعلى شي (غالباً ضحك أو صياح).

المطلوب: اختر أقوى {config.MAX_CLIPS} مواقف أو أقل، كل موقف يصير مقطع تيك توك مستقل.

القواعد:
1. كل مقطع = موقف واحد يفهمه شخص غريب ما يعرفهم: بداية قصيرة + ذروة (ضحكة، مقلب، رد فعل، جملة قوية).
2. المدة الكلية للمقطع بين {int(config.MIN_CLIP_SEC)} و {int(config.MAX_CLIP_SEC)} ثانية.
3. المقطع يتكون من جزء واحد إلى 6 أجزاء (parts) لنفس الموقف، من نفس السناب أو سنابات متتالية، بالترتيب. السنابات غالباً قصيرة (5 إلى 15 ثانية)، فالموقف الواحد كثير يمتد على عدة سنابات ورا بعض.
4. ابدأ قبل الذروة بثواني قليلة، لا تبدأ بكلام فاضي، واقطع بعد الذروة مباشرة.
5. لا تكرر نفس اللحظة في مقطعين.
6. title: عنوان باللهجة السعودية من 3 إلى 9 كلمات يشرح الموقف بصدق ويشوّق. بالحروف العربية فقط (بدون كلمات إنجليزية) وبدون إيموجي. بدون كذب أو مبالغة ما صارت. بدون إساءة أو سخرية جارحة من أحد.
7. caption: وصف تيك توك سطر أو سطرين باللهجة السعودية، تقدر تحط فيه إيموجي.
8. hashtags: من 3 إلى 5 هاشتاقات عربية مرتبطة بالموقف (بدون #fyp).
9. hook (اختياري): أقوى 1.5 إلى 3 ثواني داخل المقطع (الضحكة أو الجملة الأقوى) نعرضها في البداية كتشويق.
10. score: قوة المقطع من 1 إلى 10 بصراحة. إذا اليوم ما فيه مواقف تستاهل، رجّع مقاطع أقل.
11. reason: سطر قصير يشرح ليش اخترت الموقف.
12. snap هو رقم السناب، و start / end بالثواني من بداية ذاك السناب.

البيانات:
{data}
"""


RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "clips": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "title": {"type": "STRING"},
                    "caption": {"type": "STRING"},
                    "hashtags": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "score": {"type": "NUMBER"},
                    "reason": {"type": "STRING"},
                    "parts": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "snap": {"type": "INTEGER"},
                                "start": {"type": "NUMBER"},
                                "end": {"type": "NUMBER"},
                            },
                            "required": ["snap", "start", "end"],
                        },
                    },
                    "hook": {
                        "type": "OBJECT",
                        "nullable": True,
                        "properties": {
                            "snap": {"type": "INTEGER"},
                            "start": {"type": "NUMBER"},
                            "end": {"type": "NUMBER"},
                        },
                    },
                },
                "required": ["title", "caption", "hashtags", "score", "parts"],
            },
        }
    },
    "required": ["clips"],
}


# ── نداء Gemini ────────────────────────────────────────────────────────────
def _extract_json(text):
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise GeminiError("Gemini ما رجّعش JSON.")
    return json.loads(text[start:end + 1])


def _post(model, prompt, use_schema):
    config_block = {"responseMimeType": "application/json", "temperature": 0.6}
    if use_schema:
        config_block["responseSchema"] = RESPONSE_SCHEMA
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": config_block}
    # المفتاح في الـ header ماشي في الرابط، باش ما يبانش في السجلات
    return requests.post(
        API_URL.format(model=model), json=body, timeout=(15, 300),
        headers={"x-goog-api-key": config.GEMINI_API_KEY, "Content-Type": "application/json"},
    )


def call_gemini(prompt, log=print):
    if not config.GEMINI_API_KEY:
        raise GeminiError("GEMINI_API_KEY ماهوش موجود.")
    last_error = "ما جرّبنا حتى موديل"
    for model in config.GEMINI_MODELS:
        use_schema = True
        for attempt in range(3):
            try:
                response = _post(model, prompt, use_schema)
            except requests.RequestException as error:
                last_error = f"{model}: مشكل اتصال ({type(error).__name__})"
                time.sleep(5)
                continue
            status = response.status_code
            if status == 200:
                try:
                    data = response.json()
                    parts = data["candidates"][0]["content"]["parts"]
                    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                    result = _extract_json(text)
                    log(f"🧠 Gemini ({model}) اختار {len(result.get('clips', []))} مواقف.")
                    return result
                except (KeyError, IndexError, ValueError, GeminiError) as error:
                    last_error = f"{model}: رد ماهوش مفهوم ({error})"
                    use_schema = False
                    continue
            message = ""
            try:
                message = response.json().get("error", {}).get("message", "")[:200]
            except ValueError:
                pass
            last_error = f"{model}: HTTP {status} {message}"
            if status == 400 and use_schema and "schema" in message.lower():
                use_schema = False      # الموديل ما يقبلش الـ schema → نعاودو بلاه
                continue
            if status in (429, 500, 503) and attempt < 2:
                time.sleep(20 * (attempt + 1))
                continue
            break                       # 404 (موديل ماكانش) / 403 / ... → الموديل الجاي
        log(f"⚠️ Gemini: {last_error}")
    raise GeminiError(last_error)


# ── التحقق من اختيارات Gemini ──────────────────────────────────────────────
_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F900-\U0001F9FF\U0000FE0F\U0000200D\U00002B00-\U00002BFF]+"
)


def clean_title(text, limit=70):
    text = _EMOJI.sub("", text or "")
    # الكلمات اللاتينية تخلط ترتيب السطر العربي في libass — نحيّوها من العنوان
    text = re.sub(r"[A-Za-z][A-Za-z0-9_'.-]*", "", text)
    text = re.sub(r"[{}\\#@]", "", text)
    text = re.sub(r"\s+", " ", text).strip(" -–|:،")
    return text[:limit].strip()


def _clamp_part(raw, snaps_by_idx):
    try:
        snap = snaps_by_idx[int(raw.get("snap"))]
        start = max(0.0, float(raw.get("start", 0)))
        end = min(snap.duration, float(raw.get("end", 0)))
    except (KeyError, TypeError, ValueError):
        return None
    if end - start < 1.5:
        return None
    return Part(snap.idx, round(start, 2), round(end, 2))


def _parse_hook(raw, snaps_by_idx, parts):
    """الذروة لازم تكون بين 1 و3.5 ثواني، وداخل واحد من أجزاء المقطع."""
    if not isinstance(raw, dict):
        return None
    try:
        snap = snaps_by_idx[int(raw["snap"])]
        start = max(0.0, float(raw["start"]))
        end = min(snap.duration, float(raw["end"]))
    except (KeyError, TypeError, ValueError):
        return None
    if not 1.0 <= end - start <= 3.5:
        return None
    inside = any(p.snap == snap.idx and p.start - 0.5 <= start and end <= p.end + 0.5 for p in parts)
    return Part(snap.idx, round(start, 2), round(end, 2)) if inside else None


def _overlap(a, b):
    if a.snap != b.snap:
        return 0.0
    inter = min(a.end, b.end) - max(a.start, b.start)
    return max(0.0, inter) / max(0.1, min(a.length, b.length))


def validate(raw, snaps):
    snaps_by_idx = {s.idx: s for s in snaps}
    clips = []
    for item in (raw or {}).get("clips", []):
        parts = [p for p in (_clamp_part(r, snaps_by_idx) for r in item.get("parts") or []) if p][:MAX_PARTS]
        if not parts:
            continue
        # نقصّو من الآخر إذا طال بزاف
        total = sum(p.length for p in parts)
        while total > config.MAX_CLIP_SEC and parts:
            extra = total - config.MAX_CLIP_SEC
            last = parts[-1]
            if last.length - extra >= 2:
                parts[-1] = Part(last.snap, last.start, round(last.end - extra, 2))
            else:
                parts.pop()
            total = sum(p.length for p in parts)
        if total < config.MIN_CLIP_SEC:
            continue
        hook = _parse_hook(item.get("hook"), snaps_by_idx, parts) if config.HOOK_TEASER else None
        title = clean_title(item.get("title", ""))
        tags = [t if t.startswith("#") else f"#{t}" for t in (item.get("hashtags") or []) if t]
        tags = [re.sub(r"\s+", "_", t.strip()) for t in tags][:5]
        try:
            score = float(item.get("score", 0))
        except (TypeError, ValueError):
            score = 0
        clips.append(Clip(
            title=title, caption=(item.get("caption") or "").strip(), hashtags=tags,
            parts=parts, hook=hook, score=score, reason=(item.get("reason") or "").strip(), source="gemini",
        ))

    # نحيّو التكرار: إذا مقطعين فيهم نفس اللحظة نخليو الأقوى
    clips.sort(key=lambda c: c.score, reverse=True)
    kept = []
    for clip in clips:
        if any(_overlap(a, b) > 0.4 for k in kept for a in k.parts for b in clip.parts):
            continue
        kept.append(clip)
    strong = [c for c in kept if c.score >= config.MIN_SCORE]
    # إذا Gemini كان قاسي بزاف وكلش تحت الحد، نخليو على الأقل أحسن 2
    if not strong and kept:
        strong = kept[:2]
    return strong[: config.MAX_CLIPS]


# ── الاختيار الأوتوماتيكي (بلا Gemini) ──────────────────────────────────────
def _segment_bounds(segs, t, side):
    """يقرّب الوقت لبداية/نهاية جملة باش ما نقطعوش في نص الكلمة."""
    best = t
    for seg in segs:
        if side == "start" and seg["start"] <= t <= seg["end"]:
            best = seg["start"]
        if side == "end" and seg["start"] <= t <= seg["end"]:
            best = seg["end"]
    return best


def fallback_pick(snaps, transcripts, curves):
    """بلا Gemini: نختارو السنابات اللي فيها أعلى صوت وأكثر كلام، ونكمّلو بالسنابات اللي بعدها
    (السنابات قصيرة) حتى يولي المقطع ~25 ثانية."""
    by_idx = {s.idx: s for s in snaps}
    scored = []
    for snap in snaps:
        curve = curves.get(snap.idx) or []
        segs = transcripts.get(snap.idx) or []
        if not curve:
            continue
        words = sum(len(s["text"].split()) for s in segs)
        loud = sorted(curve, reverse=True)
        top = sum(loud[: max(1, len(loud) // 10)]) / max(1, len(loud) // 10)
        speech = words / max(1.0, snap.duration)
        scored.append((top + 8 * speech, snap))
    scored.sort(key=lambda x: x[0], reverse=True)

    target = min(config.MAX_CLIP_SEC, max(config.MIN_CLIP_SEC, 25))
    used, clips = set(), []
    for _raw, snap in scored:
        if len(clips) >= config.MAX_CLIPS:
            break
        if snap.idx in used:
            continue
        curve = curves[snap.idx]
        peak = max(range(len(curve)), key=lambda i: curve[i]) * LOUD_STEP
        segs = transcripts.get(snap.idx) or []

        if snap.duration >= target:
            # سناب طويل: نقصّو نافذة حول أعلى صوت
            start = max(0.0, peak - target * 0.7)
            end = min(snap.duration, start + target)
            start = max(0.0, min(start, end - config.MIN_CLIP_SEC))
            start, end = _segment_bounds(segs, start, "start"), _segment_bounds(segs, end, "end")
            parts = [Part(snap.idx, round(start, 2), round(end, 2))]
        else:
            # سناب قصير: نبداو بالسناب اللي قبلو (السياق) ونكمّلو بالجايين
            first = snap.idx - 1 if (snap.idx - 1 in by_idx and snap.idx - 1 not in used) else snap.idx
            parts, total, j = [], 0.0, first
            while j in by_idx and j not in used and total < target and len(parts) < MAX_PARTS:
                parts.append(Part(j, 0.0, round(by_idx[j].duration, 2)))
                total += by_idx[j].duration
                j += 1
        if sum(p.length for p in parts) < config.MIN_CLIP_SEC:
            continue
        used.update(p.snap for p in parts)

        hook = None
        if config.HOOK_TEASER:
            h_start = max(0.0, peak - 1.0)
            h_end = min(snap.duration, peak + 1.5)
            candidate = Part(snap.idx, round(h_start, 2), round(h_end, 2))
            inside = any(p.snap == snap.idx and p.start <= h_start and h_end <= p.end for p in parts)
            if inside and candidate.length >= 1.0:
                hook = candidate
        clips.append(Clip(
            title="", caption=f"من سنابات {config.INFLUENCER_NAME} 😂", hashtags=[],
            parts=parts, hook=hook, score=max(1, 8 - len(clips)),
            reason="اختيار أوتوماتيكي: أعلى صوت وأكثر كلام", source="auto",
        ))
    return clips


def pick_clips(snaps, transcripts, curves, log=print):
    """يرجّع (المقاطع، الطريقة)."""
    if config.GEMINI_API_KEY and any(transcripts.values()):
        try:
            raw = call_gemini(build_prompt(snaps, transcripts, curves), log)
            clips = validate(raw, snaps)
            if clips:
                return clips, "gemini"
            log("⚠️ Gemini ما رجّع حتى مقطع صالح — نروحو للاختيار الأوتوماتيكي.")
        except GeminiError as error:
            log(f"⚠️ Gemini طاح ({error}) — نروحو للاختيار الأوتوماتيكي.")
    elif not config.GEMINI_API_KEY:
        log("ℹ️ ما كانش GEMINI_API_KEY — اختيار أوتوماتيكي بالصوت (بلا عناوين).")
    return fallback_pick(snaps, transcripts, curves), "auto"
