"""اختيار المواقف: Gemini يقرا كلام النهار + الكتابة اللي فوق كل سناب + وصف المشهد، ويختار أقوى القصص.

قواعد ثابتة (الكود يفرضها حتى لو Gemini نساها):
- المقطع يتكوّن من سنابات كاملة (ما نقصّوش السناب في نصو).
- السنابات المتتالية اللي عندهم نفس الكتابة = قصة وحدة → تدخل كاملة.

إذا ما كانش مفتاح Gemini ولا طاح: اختيار أوتوماتيكي بالصوت (أعلى ضحك/صياح + أكثر كلام).
"""
import re
from dataclasses import asdict, dataclass

from . import config
from .gemini import GeminiError, generate, model_name, text_part
from .snaps import LOUD_STEP, loud_peaks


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


# ── نص الطلب ───────────────────────────────────────────────────────────────
def _fmt(t):
    return f"{t:.1f}"


def build_prompt(snaps, transcripts, curves, vision=None, groups=None):
    vision, groups = vision or {}, groups or {}
    lines = []
    for snap in snaps:
        peaks = ", ".join(_fmt(t) for t in loud_peaks(curves.get(snap.idx, [])))
        info = vision.get(snap.idx) or {}
        header = f"\n### سناب {snap.idx} | {_fmt(snap.duration)} ثانية | أعلى صوت عند: {peaks or '-'}"
        group = groups.get(snap.idx)
        if group is not None:
            header += f" | قصة رقم {group}"
        lines.append(header)
        if info.get("caption"):
            lines.append(f"الكتابة فوق السناب: «{info['caption']}»")
        if info.get("scene"):
            lines.append(f"المشهد: {info['scene']}")
        segs = transcripts.get(snap.idx) or []
        if not segs:
            lines.append("(بدون كلام مفهوم)")
        for seg in segs:
            lines.append(f"[{_fmt(seg['start'])}-{_fmt(seg['end'])}] {seg['text']}")
    data = "\n".join(lines)

    return f"""أنت مونتير محترف لمقاطع تيك توك القصيرة.
عندك سنابات يوم كامل من حساب سناب شات للمؤثر ال{config.ORIGIN} {config.INFLUENCER_NAME}:
{config.CONTENT_HINT}. السنابات قصيرة (5 إلى 15 ثانية) والقصة الوحدة تمتد على عدة سنابات ورا بعض.
لكل سناب عندك: الكتابة اللي حطها فوقه (إذا فيه)، وصف المشهد، الكلام مكتوب آلياً (فيه أخطاء، افهم المعنى العام)، ومتى كان الصوت أعلى شي.
"قصة رقم N" = سنابات متتالية عندهم نفس الكتابة فوقهم، يعني نفس الموقف.

المطلوب: اختر أقوى {config.MAX_CLIPS} قصص أو أقل، كل قصة تصير مقطع تيك توك مستقل.

القواعد:
1. كل مقطع = قصة وحدة كاملة يفهمها شخص غريب: بدايتها + الذروة + النهاية. لا تقطع القصة في نصها.
2. snaps: أرقام السنابات الكاملة بالترتيب، متتالية بدون فراغات. إذا السنابات عندها نفس "قصة رقم" لازم تدخلها كلها.
3. المدة الكلية بين {int(config.MIN_CLIP_SEC)} و {int(config.MAX_CLIP_SEC)} ثانية تقريباً (القصة الكاملة أهم من القِصر).
4. لا تكرر نفس السناب في مقطعين.
5. title: عنوان باللهجة {config.DIALECT} من 3 إلى 9 كلمات يشرح الموقف بصدق ويشوّق. بالحروف العربية فقط (بدون كلمات إنجليزية) وبدون إيموجي. بدون كذب أو مبالغة ما صارت. بدون إساءة أو سخرية جارحة من أحد.
6. caption: وصف تيك توك سطر أو سطرين باللهجة {config.DIALECT}، تقدر تحط فيه إيموجي.
7. hashtags: من 3 إلى 5 هاشتاقات عربية مرتبطة بالموقف (بدون #fyp).
8. hook (اختياري): أقوى 1.5 إلى 3 ثواني داخل القصة (الضحكة أو الجملة الأقوى): snap + start + end بالثواني من بداية ذاك السناب. نعرضها في البداية كتشويق.
9. score: قوة المقطع من 1 إلى 10 بصراحة. إذا اليوم ما فيه قصص تستاهل، رجّع أقل.
10. reason: سطر قصير يشرح ليش اخترت القصة.
11. الأسماء في العنوان والوصف: ما تذكر حتى اسم (حتى {config.INFLUENCER_NAME}) إلا إذا تسمع في الكلام ولا يبان مكتوب. إذا ما عرفتش شكون، قول «الشباب» ولا «الربع».
{config.people_hint()}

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
                    "snaps": {"type": "ARRAY", "items": {"type": "INTEGER"}},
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
                "required": ["title", "caption", "hashtags", "score", "snaps"],
            },
        }
    },
    "required": ["clips"],
}


def call_gemini(prompt, log=print):
    result = generate([text_part(prompt)], RESPONSE_SCHEMA, log, label="Gemini (الاختيار)", sticky=False)
    log(f"🧠 Gemini ({model_name()}) اختار {len(result.get('clips', []))} قصص.")
    return result


# ── التحقق وفرض القواعد ────────────────────────────────────────────────────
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


def _raw_snap_numbers(item):
    """يقبل الشكل الجديد (snaps: [5, 6, 7]) والقديم (parts: [{snap, start, end}])."""
    numbers = []
    for value in item.get("snaps") or []:
        try:
            numbers.append(int(value))
        except (TypeError, ValueError):
            pass
    for part in item.get("parts") or []:
        try:
            numbers.append(int(part.get("snap")))
        except (AttributeError, TypeError, ValueError):
            pass
    return numbers


def story_snaps(numbers, snaps_by_idx, groups):
    """يحوّل أرقام Gemini لقصة كاملة:
    1. نعمّرو الفراغات بين أول وآخر سناب.
    2. نكمّلو للبداية والنهاية تاع "القصة" (نفس الكتابة فوق السناب).
    3. إذا قصيرة بزاف نزيدو السناب اللي بعدها، وإذا طويلة بزاف نحيّو من البداية (النهاية فيها الذروة).
    """
    valid = sorted({n for n in numbers if n in snaps_by_idx})
    if not valid:
        return []
    chosen = list(range(valid[0], valid[-1] + 1))
    if len(chosen) > config.MAX_PARTS * 2:
        chosen = valid  # Gemini عطى أرقام بعاد بزاف → ما نعمّروش

    first_group, last_group = groups.get(chosen[0]), groups.get(chosen[-1])
    i = chosen[0] - 1
    while first_group is not None and groups.get(i) == first_group and i in snaps_by_idx:
        chosen.insert(0, i)
        i -= 1
    j = chosen[-1] + 1
    while last_group is not None and groups.get(j) == last_group and j in snaps_by_idx:
        chosen.append(j)
        j += 1

    def total():
        return sum(snaps_by_idx[n].duration for n in chosen)

    nxt = chosen[-1] + 1
    while total() < config.MIN_CLIP_SEC and nxt in snaps_by_idx and len(chosen) < config.MAX_PARTS:
        chosen.append(nxt)
        nxt += 1
    while (total() > config.MAX_CLIP_SEC or len(chosen) > config.MAX_PARTS) and len(chosen) > 1:
        chosen.pop(0)
    return chosen


def _parse_hook(raw, snaps_by_idx, parts):
    """الذروة لازم تكون بين 1 و3.5 ثواني، وداخل واحد من سنابات المقطع."""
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


def _shares_snap(a, b):
    return bool({p.snap for p in a.parts} & {p.snap for p in b.parts})


def _full_parts(numbers, snaps_by_idx):
    return [Part(n, 0.0, round(snaps_by_idx[n].duration, 2)) for n in numbers]


def validate(raw, snaps, groups=None):
    groups = groups or {}
    snaps_by_idx = {s.idx: s for s in snaps}
    clips = []
    for item in (raw or {}).get("clips", []):
        numbers = story_snaps(_raw_snap_numbers(item), snaps_by_idx, groups)
        if not numbers:
            continue
        parts = _full_parts(numbers, snaps_by_idx)
        if sum(p.length for p in parts) < config.MIN_CLIP_SEC * 0.6:
            continue
        hook = _parse_hook(item.get("hook"), snaps_by_idx, parts) if config.HOOK_TEASER else None
        tags = [t if t.startswith("#") else f"#{t}" for t in (item.get("hashtags") or []) if t]
        tags = [re.sub(r"\s+", "_", t.strip()) for t in tags][:5]
        try:
            score = float(item.get("score", 0))
        except (TypeError, ValueError):
            score = 0
        clips.append(Clip(
            title=clean_title(item.get("title", "")), caption=(item.get("caption") or "").strip(),
            hashtags=tags, parts=parts, hook=hook, score=score,
            reason=(item.get("reason") or "").strip(), source="gemini",
        ))

    # نحيّو التكرار: إذا زوج مقاطع فيهم نفس السناب نخليو الأقوى
    clips.sort(key=lambda c: c.score, reverse=True)
    kept = []
    for clip in clips:
        if any(_shares_snap(clip, k) for k in kept):
            continue
        kept.append(clip)
    strong = [c for c in kept if c.score >= config.MIN_SCORE]
    # إذا Gemini كان قاسي بزاف وكلش تحت الحد، نخليو على الأقل أحسن 2
    if not strong and kept:
        strong = kept[:2]
    return strong[: config.MAX_CLIPS]


# ── الاختيار الأوتوماتيكي (بلا Gemini) ──────────────────────────────────────
def fallback_pick(snaps, transcripts, curves, groups=None):
    """أعلى صوت وأكثر كلام، ونكمّلو القصة بالسنابات اللي قبل وبعد (ولا بنفس الكتابة إذا كانت)."""
    groups = groups or {}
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

    target = max(config.MIN_CLIP_SEC, 25)
    used, clips = set(), []
    for _raw, snap in scored:
        if len(clips) >= config.MAX_CLIPS:
            break
        if snap.idx in used:
            continue
        if groups.get(snap.idx) is not None:
            numbers = story_snaps([snap.idx], by_idx, groups)
        else:
            numbers = [snap.idx - 1] if snap.idx - 1 in by_idx else []
            numbers.append(snap.idx)
            nxt = snap.idx + 1
            while sum(by_idx[n].duration for n in numbers) < target and nxt in by_idx \
                    and len(numbers) < config.MAX_PARTS:
                numbers.append(nxt)
                nxt += 1
        numbers = [n for n in numbers if n not in used]
        if not numbers or sum(by_idx[n].duration for n in numbers) < config.MIN_CLIP_SEC * 0.6:
            continue
        used.update(numbers)
        parts = _full_parts(numbers, by_idx)

        hook = None
        curve = curves[snap.idx]
        peak = max(range(len(curve)), key=lambda i: curve[i]) * LOUD_STEP
        if config.HOOK_TEASER:
            candidate = Part(snap.idx, round(max(0.0, peak - 1.0), 2), round(min(snap.duration, peak + 1.5), 2))
            if candidate.length >= 1.0:
                hook = candidate
        clips.append(Clip(
            title="", caption=f"من سنابات {config.INFLUENCER_NAME} 😂", hashtags=[],
            parts=parts, hook=hook, score=max(1, 8 - len(clips)),
            reason="اختيار أوتوماتيكي: أعلى صوت وأكثر كلام", source="auto",
        ))
    return clips


def pick_clips(snaps, transcripts, curves, log=print, vision=None, groups=None):
    """يرجّع (المقاطع، الطريقة)."""
    if config.GEMINI_API_KEY and (any(transcripts.values()) or vision):
        try:
            raw = call_gemini(build_prompt(snaps, transcripts, curves, vision, groups), log)
            clips = validate(raw, snaps, groups)
            if clips:
                return clips, "gemini"
            log("⚠️ Gemini ما رجّع حتى مقطع صالح — نروحو للاختيار الأوتوماتيكي.")
        except GeminiError as error:
            log(f"⚠️ Gemini طاح ({error}) — نروحو للاختيار الأوتوماتيكي.")
    elif not config.GEMINI_API_KEY:
        log("ℹ️ ما كانش GEMINI_API_KEY — اختيار أوتوماتيكي بالصوت (بلا عناوين).")
    return fallback_pick(snaps, transcripts, curves, groups), "auto"
