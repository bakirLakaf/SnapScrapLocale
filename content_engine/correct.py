"""الترجمة: Gemini يسمع صوت المقطع كامل ويكتب كل الكلام اللي ينقال (حتى اللي Whisper ما كتبوش).

باش يفهم الكلمات الغير واضحة، نعطيوه السياق:
- موضوع القصة (العنوان + علاش اخترناها)
- الكتابة اللي فوق السنابات + وصف المشهد
- الكلام اللي قبل المقطع واللي بعدو (من السنابات اللي جنبو)
- تفريغ Whisper (فيه أخطاء، يساعد في التوقيت برك)

التوقيت: Gemini يعطي وقت تقريبي لكل سطر، ونربطوه بكلمات Whisper اللي في نفس الوقت (دقيقة).
إذا Whisper ما سمع والو في ذاك الوقت، نستعملو وقت Gemini.
"""
import hashlib
import re

from . import config
from .gemini import GeminiError, generate, media_part, text_part
from .render import extract_audio

VERSION = "v3"  # كي يتبدّل، الترجمات المحفوظة القديمة ما تتعاودش تستعمل

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "lines": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "start": {"type": "NUMBER"},
                    "end": {"type": "NUMBER"},
                    "text": {"type": "STRING"},
                },
                "required": ["start", "end", "text"],
            },
        }
    },
    "required": ["lines"],
}

PROMPT = """هذا صوت مقطع تيك توك من سنابات {name} ({origin}) مع ربعه. المطلوب: تفريغ كامل ودقيق لكل الكلام اللي ينقال في الصوت.

معلومات تساعدك تفهم السياق:
{context}

تفريغ آلي (Whisper) فيه أخطاء ونواقص. استعمله كمساعدة في التوقيت والكلمات، لكن لا تعتمد عليه:
{whisper}

القواعد:
1. اكتب كل كلام مفهوم ينقال في الصوت من البداية للنهاية، حتى اللي Whisper ما كتبوش أو كتبه غلط.
2. اكتب باللهجة {dialect} كما انقال بالضبط. لا تحوله فصحى، لا تترجم، لا تلخص.
3. استعمل السياق (موضوع القصة، الكتابة، الكلام قبل وبعد) حتى تفهم الكلمات الغير واضحة وتختار الكلمة الصحيحة.
4. إذا كلمة صعبة، اكتب أقرب كلمة منطقية حسب السياق. لكن لا تخترع جمل كاملة ما انقالت.
5. كل سطر = جملة قصيرة (حتى 8 كلمات) مع start و end بالثواني من بداية الصوت. الأسطر بالترتيب وما يتداخلوش.
6. لا تكتب الضحك والأصوات (هههه، ضحك، موسيقى)، ولا أسماء المتكلمين، ولا إيموجي، ولا علامات ترقيم.
7. إذا ما فيه حتى كلام مفهوم، رجّع lines فاضية.
"""

_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F900-\U0001F9FF\U0000FE0F\U0000200D\U00002B00-\U00002BFF]+"
)
_LAUGH = re.compile(r"^(ه){3,}$|^(ها){2,}$|^(خ){3,}$")


def _clean(text):
    text = _EMOJI.sub("", text or "")
    text = re.sub(r'[{}\\\[\]"«»().,!?؟،:;…*]', " ", text)
    words = [w for w in text.split() if not _LAUGH.match(w)]
    return " ".join(words)


def _seconds(value):
    """يقبل 12.5 ولا "12.5" ولا "0:12.5"."""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "").strip()
    if ":" in text:
        minutes, _, seconds = text.rpartition(":")
        return float(minutes or 0) * 60 + float(seconds)
    return float(text)


def _spread(tokens, start, end):
    """يقسم الوقت على الكلمات على حساب طولهم."""
    weights = [len(t) + 1 for t in tokens]
    total = float(sum(weights)) or 1.0
    words, t = [], start
    for token, weight in zip(tokens, weights):
        step = (end - start) * weight / total
        words.append([round(t, 2), round(t + max(step - 0.02, 0.05), 2), token])
        t += step
    return words


def retime(line, text):
    """(قديمة، تبقى للتوافق) يوزّع الكلمات المصححة على وقت سطر Whisper."""
    tokens = text.split()
    old = line["words"]
    if len(tokens) == len(old):
        words = [[a, b, t] for (a, b, _w), t in zip(old, tokens)]
    else:
        words = _spread(tokens, old[0][0] if old else line["start"], old[-1][1] if old else line["end"])
    return {"start": words[0][0], "end": words[-1][1], "text": " ".join(w[2] for w in words), "words": words}


def align(gemini_lines, whisper_lines, duration):
    """يربط أسطر Gemini بتوقيت كلمات Whisper.

    لكل سطر: كلمات Whisper اللي وسطها داخل وقت السطر (± 0.4ث) وما تستعملوش قبل:
    - نفس العدد → كل كلمة تاخذ وقت الكلمة تاع Whisper.
    - عدد مختلف → نقسمو المدة من أول كلمة لآخر كلمة.
    - ما كانش → وقت Gemini.
    """
    whisper_words = sorted(w for line in whisper_lines for w in line["words"])
    used = set()
    result, last_end = [], 0.0
    for g in gemini_lines:
        tokens = g["text"].split()
        if not tokens:
            continue
        gs, ge = max(0.0, g["start"]), min(duration, g["end"])
        if ge <= gs:
            ge = min(duration, gs + 0.45 * len(tokens))
        matched = [
            i for i, (a, b, _w) in enumerate(whisper_words)
            if i not in used and gs - 0.4 <= (a + b) / 2 <= ge + 0.4
        ]
        if matched and len(matched) == len(tokens):
            words = [[whisper_words[i][0], whisper_words[i][1], t] for i, t in zip(matched, tokens)]
        elif matched:
            words = _spread(tokens, whisper_words[matched[0]][0], whisper_words[matched[-1]][1])
        else:
            # Whisper ما سمعش هذا الكلام: وقت Gemini، بلا ما نطوّلو بزاف
            ge = min(ge, gs + 0.6 * len(tokens) + 0.5)
            words = _spread(tokens, gs, ge)
        used.update(matched)
        # ما نخليوش سطرين يتداخلو
        if words[0][0] < last_end:
            shift = last_end + 0.01
            words = _spread(tokens, shift, max(shift + 0.3 * len(tokens), words[-1][1]))
        words = [w for w in words if w[0] < duration]
        if not words:
            continue
        last_end = words[-1][1]
        result.append({"start": words[0][0], "end": words[-1][1], "text": " ".join(w[2] for w in words),
                       "words": words})
    return result


def correct_lines(segments, lines, state, clip_key, work_dir, log=print, context="", duration=None):
    """يرجّع أسطر الترجمة النهائية (ولا أسطر Whisper إذا Gemini ما خدمش)."""
    if not (config.FIX_SUBS and config.GEMINI_API_KEY):
        return lines
    if duration is None:
        duration = sum(end - start for _snap, start, end, _hook in segments)
    key = hashlib.sha1(f"{VERSION}|{clip_key}".encode("utf-8")).hexdigest()[:20]
    cached = state.get_cached("subs", key)
    if cached is not None:
        return cached

    whisper = "\n".join(f"[{l['start']:.1f}-{l['end']:.1f}] {l['text']}" for l in lines) or "(Whisper ما كتب والو)"
    prompt = PROMPT.format(name=config.INFLUENCER_NAME, origin=config.ORIGIN, dialect=config.DIALECT,
                           context=context or "-", whisper=whisper)
    try:
        wav = extract_audio(segments, work_dir / f"{key}.wav")
        data = generate([text_part(prompt), media_part(wav.read_bytes(), "audio/wav")],
                        SCHEMA, log, label="Gemini (الترجمة)", temperature=0.2, sticky=False)
    except (GeminiError, RuntimeError, OSError) as error:
        log(f"⚠️ الترجمة ما تصححتش ({error}) — نخليو ترجمة Whisper.")
        return lines

    gemini_lines = []
    for item in data.get("lines", []):
        try:
            start, end = _seconds(item.get("start")), _seconds(item.get("end"))
        except (TypeError, ValueError):
            continue
        text = _clean(item.get("text"))
        if text:
            gemini_lines.append({"start": start, "end": end, "text": text})
    gemini_lines.sort(key=lambda l: l["start"])
    if not gemini_lines and lines:
        log("⚠️ Gemini ما رجّع حتى سطر — نخليو ترجمة Whisper.")
        return lines

    result = align(gemini_lines, lines, duration)
    state.save_cached("subs", key, result)
    w_words = sum(len(l["words"]) for l in lines)
    g_words = sum(len(l["words"]) for l in result)
    log(f"   ✍️ الترجمة: Whisper {len(lines)} أسطر ({w_words} كلمة) ← Gemini {len(result)} أسطر ({g_words} كلمة).")
    return result


def build_context(clip, by_idx, transcripts, state, around=2):
    """السياق اللي يعاون Gemini يفهم: الموضوع، الكتابة، المشهد، والكلام قبل وبعد المقطع."""
    lines = []
    if clip.title:
        lines.append(f"- موضوع القصة: {clip.title}")
    if clip.reason:
        lines.append(f"- علاش اخترناها: {clip.reason}")
    numbers = [p.snap for p in clip.parts]
    captions, scenes = [], []
    for n in numbers:
        info = state.get_cached("vision", by_idx[n].sha) or {}
        if info.get("caption") and info["caption"] not in captions:
            captions.append(info["caption"])
        if info.get("scene") and len(scenes) < 4:
            scenes.append(info["scene"])
    if captions:
        lines.append("- الكتابة فوق السنابات: " + " | ".join(captions))
    if scenes:
        lines.append("- المشهد: " + " / ".join(scenes))

    def speech(indexes):
        text = " ".join(seg["text"] for i in indexes if i in by_idx for seg in transcripts.get(i) or [])
        return text[:600]

    before = speech(range(min(numbers) - around, min(numbers)))
    after = speech(range(max(numbers) + 1, max(numbers) + 1 + around))
    if before:
        lines.append(f"- الكلام قبل المقطع: {before}")
    if after:
        lines.append(f"- الكلام بعد المقطع: {after}")
    return "\n".join(lines)
