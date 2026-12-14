"""تصحيح الترجمة: Gemini يسمع صوت المقطع ويقرا اللي كتبو Whisper، ويرجّع كل سطر مصحح باللهجة السعودية.

التوقيت يبقى تاع Whisper (هو دقيق في الوقت، Gemini دقيق في الكلمات):
- إذا عدد الكلمات ما تبدّلش → كل كلمة تاخذ وقت الكلمة القديمة.
- إذا تبدّل → نقسمو وقت السطر على الكلمات الجداد على حساب طولهم.
"""
import hashlib
import re

from . import config
from .gemini import GeminiError, generate, media_part, text_part
from .render import extract_audio

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "lines": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"i": {"type": "INTEGER"}, "text": {"type": "STRING"}},
                "required": ["i", "text"],
            },
        }
    },
    "required": ["lines"],
}

PROMPT = """هذا صوت مقطع من سنابات سعودية (سوالف ربع)، ومعاه ترجمة مكتوبة آلياً فيها أخطاء.
صحّح كل سطر على حسب اللي تسمعه بالضبط في الصوت في نفس الوقت:
- اكتب باللهجة السعودية كما انقالت. لا تحولها فصحى ولا تترجمها.
- صحّح الكلمات الغلط، وزيد الكلمات الناقصة اللي انقالت في نفس الوقت.
- لا تزيد كلام ما انقال، ولا تحط إيموجي ولا علامات ترقيم ولا أسماء المتكلمين.
- إذا السطر ما فيه كلام مفهوم (ضجة، ضحك برك) رجّع text فاضي "".
- رجّع كل الأسطر بنفس الأرقام.

الأسطر (الوقت بالثواني من بداية المقطع):
"""

_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F900-\U0001F9FF\U0000FE0F\U0000200D\U00002B00-\U00002BFF]+"
)


def _clean(text):
    text = _EMOJI.sub("", text or "")
    text = re.sub(r'[{}\\\[\]"«»().,!?؟،:;…]', " ", text)
    return re.sub(r"\s+", " ", text).strip()


def retime(line, text):
    """يوزّع الكلمات المصححة على وقت السطر."""
    tokens = text.split()
    old = line["words"]
    if len(tokens) == len(old):
        words = [[a, b, t] for (a, b, _w), t in zip(old, tokens)]
    else:
        start = old[0][0] if old else line["start"]
        end = old[-1][1] if old else line["end"]
        weights = [len(t) + 1 for t in tokens]
        total = float(sum(weights)) or 1.0
        words, t = [], start
        for token, weight in zip(tokens, weights):
            step = (end - start) * weight / total
            words.append([round(t, 2), round(t + step - 0.02, 2), token])
            t += step
    return {"start": words[0][0], "end": words[-1][1], "text": " ".join(w[2] for w in words), "words": words}


def correct_lines(segments, lines, state, clip_key, work_dir, log=print):
    """يرجّع الأسطر مصححة (ولا نفسهم إذا Gemini ما خدمش)."""
    if not (config.FIX_SUBS and config.GEMINI_API_KEY and lines):
        return lines
    key = hashlib.sha1(clip_key.encode("utf-8")).hexdigest()[:20]
    cached = state.get_cached("subs", key)
    if cached is not None:
        return cached

    numbered = "\n".join(
        f"[{n}] ({line['start']:.1f}-{line['end']:.1f}) {line['text']}" for n, line in enumerate(lines)
    )
    try:
        wav = extract_audio(segments, work_dir / f"{key}.wav")
        data = generate(
            [text_part(PROMPT + numbered), media_part(wav.read_bytes(), "audio/wav")],
            SCHEMA, log, label="Gemini (الترجمة)", temperature=0.2,
        )
    except (GeminiError, RuntimeError, OSError) as error:
        log(f"⚠️ تصحيح الترجمة ما خدمش ({error}) — نخليو ترجمة Whisper.")
        return lines

    corrected = {}
    for item in data.get("lines", []):
        try:
            corrected[int(item.get("i"))] = item.get("text") or ""
        except (TypeError, ValueError):
            continue
    result, changed = [], 0
    for n, line in enumerate(lines):
        text = _clean(corrected.get(n, line["text"]))
        if not text:
            changed += 1
            continue
        if text != line["text"]:
            changed += 1
        result.append(retime(line, text))
    state.save_cached("subs", key, result)
    log(f"   ✍️ الترجمة تصححت: {changed} من {len(lines)} أسطر تبدّلو.")
    return result
