"""الترجمة: Gemini يسمع صوت المقطع كامل ويكتب كل الكلام اللي ينقال (حتى اللي Whisper ما كتبوش).

باش يفهم الكلمات الغير واضحة، نعطيوه السياق:
- موضوع القصة (العنوان + علاش اخترناها)
- الكتابة اللي فوق السنابات + وصف المشهد
- الكلام اللي قبل المقطع واللي بعدو (من السنابات اللي جنبو)
- تفريغ Whisper (فيه أخطاء، يساعد في التوقيت برك)

التوقيت: وقت Gemini تقريبي برك (ساعات يتأخر ثانية ولا زوج). لهذا الوقت يجي من Whisper:
نربطو كل كلمة تاع Gemini بالكلمة اللي تشبهلها في Whisper (بالكتابة، بالترتيب)، وتاخذ وقتها بالضبط.
الكلمات اللي ما لقيناش شبيهتها تاخذ الوقت اللي بين الكلمات المربوطة اللي قبلها واللي بعدها.
وقت Gemini نستعملوه برك وين Whisper ما سمع والو.
"""
import hashlib
import re
from difflib import SequenceMatcher

from . import config
from .gemini import GeminiError, generate, media_part, text_part
from .render import extract_audio

VERSION = "v5"  # كي يتبدّل، الترجمات المحفوظة القديمة ما تتعاودش تستعمل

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
{people}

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


# ── ربط كلمات Gemini بوقت كلمات Whisper ─────────────────────────────────
_DIACRITICS = re.compile("[\u064B-\u0652\u0670\u0640]")  # التشكيل والمدّة
_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ئ": "ي", "ؤ": "و",
                          "ة": "ه", "گ": "ك", "ڤ": "ف", "چ": "ج", "پ": "ب"})
MATCH_MIN = 0.6    # أقل تشابه باش نقولو هاذي نفس الكلمة
MAX_DRIFT = 10.0   # أكبر فرق (ثواني) نقبلوه بين وقت Gemini ووقت Whisper لنفس الكلمة
MIN_WORD = 0.12    # أقل مدة لكلمة كي نقسمو الوقت


def _norm(word):
    word = _DIACRITICS.sub("", word or "").translate(_LETTERS).lower()
    return re.sub(r"\W", "", word)


def _similar(a, b):
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    for x, y in ((a, b), (b, a)):
        if x.startswith("ال") and x[2:] == y:  # الجمل = جمل
            return 0.9
        if x.startswith("و") and x[1:] == y:   # والله = الله
            return 0.85
    return SequenceMatcher(None, a, b).ratio()


def _anchors(tokens, approx, words, max_drift):
    """أحسن ربط بالترتيب بين كلمات Gemini (tokens) وكلمات Whisper (words) — {رقم كلمة Gemini: رقم كلمة Whisper}.

    برمجة ديناميكية (كيما diff): التشابه في الكتابة هو اللي يقرر، ووقت Gemini يعاون برك
    باش كلمة متكررة (كيما «والله») ما تتربطش بوحدة بعيدة بزاف.
    """
    n, m = len(tokens), len(words)
    g = [_norm(t) for t in tokens]
    w = [_norm(x[2]) for x in words]
    mids = [(x[0] + x[1]) / 2 for x in words]
    score = [[0.0] * (m + 1) for _ in range(n + 1)]
    move = [[0] * (m + 1) for _ in range(n + 1)]  # 0 = ربط، 1 = نفوتو كلمة Gemini، 2 = نفوتو كلمة Whisper
    for i in range(1, n + 1):
        row, up = score[i], score[i - 1]
        for j in range(1, m + 1):
            best, how = up[j], 1
            if row[j - 1] > best:
                best, how = row[j - 1], 2
            drift = abs(approx[i - 1] - mids[j - 1])
            if drift <= max_drift:
                sim = _similar(g[i - 1], w[j - 1])
                if sim >= MATCH_MIN and up[j - 1] + sim - 0.02 * drift > best:
                    best, how = up[j - 1] + sim - 0.02 * drift, 0
            row[j], move[i][j] = best, how
    pairs, i, j = {}, n, m
    while i > 0 and j > 0:
        how = move[i][j]
        if how == 0:
            pairs[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif how == 1:
            i -= 1
        else:
            j -= 1
    return pairs


def _gemini_only(gemini_lines, duration):
    """Whisper ما كتب والو: وقت Gemini (هو التقريب الوحيد اللي عندنا)."""
    result, last_end = [], 0.0
    for g in gemini_lines:
        tokens = g["text"].split()
        gs = max(last_end, g["start"])
        ge = min(duration, max(g["end"], gs + 0.3 * len(tokens)), gs + 0.6 * len(tokens) + 0.5)
        if not tokens or gs >= duration:
            continue
        words = _spread(tokens, gs, ge)
        last_end = words[-1][1]
        result.append({"start": words[0][0], "end": words[-1][1], "text": " ".join(x[2] for x in words),
                       "words": words})
    return result


def align(gemini_lines, whisper_lines, duration):
    """الكلام من Gemini، والوقت من كلمات Whisper (كل كلمة بوقتها الحقيقي في الصوت)."""
    whisper_words = sorted(tuple(x) for line in whisper_lines for x in line["words"])
    tokens, owner, approx, spans = [], [], [], []
    for n, g in enumerate(gemini_lines):
        parts = g["text"].split()
        if not parts:
            continue
        gs, ge = max(0.0, g["start"]), min(duration, g["end"])
        if ge <= gs:
            ge = min(duration, gs + 0.45 * len(parts))
        for a, b, token in _spread(parts, gs, max(ge, gs + 0.05)):
            tokens.append(token)
            owner.append(n)
            approx.append((a + b) / 2)
            spans.append((a, b))
    if not tokens:
        return []
    if not whisper_words:
        return _gemini_only(gemini_lines, duration)

    pairs = _anchors(tokens, approx, whisper_words, MAX_DRIFT)
    if len(pairs) < 0.3 * min(len(tokens), len(whisper_words)):
        # وقت Gemini بعيد بزاف: نعاودو بالكتابة والترتيب برك
        pairs = _anchors(tokens, approx, whisper_words, float("inf"))

    times = [None] * len(tokens)
    for i, j in pairs.items():
        times[i] = [whisper_words[j][0], whisper_words[j][1]]
    i = 0
    while i < len(tokens):
        if times[i] is not None:
            i += 1
            continue
        k = i
        while k < len(tokens) and times[k] is None:
            k += 1
        count = k - i
        prev_j = pairs.get(i - 1)
        next_j = pairs.get(k)
        lo = whisper_words[prev_j][1] if prev_j is not None else 0.0
        hi = whisper_words[next_j][0] if next_j is not None else duration
        first = prev_j + 1 if prev_j is not None else 0
        last = next_j if next_j is not None else len(whisper_words)
        free = whisper_words[first:last]
        if free:
            # Whisper سمع كلام هنا بصح كتبو بطريقة أخرى: ناخذو وقتو
            a, b = free[0][0], free[-1][1]
        elif hi - lo <= 0.6 * count + 0.6:
            # فراغ صغير بين زوج كلمات مربوطة: الكلمة الناقصة راهي فيه
            a, b = lo, hi
        elif prev_j is not None and owner[i - 1] == owner[i]:
            # آخر الجملة (Whisper ما سمعهاش): تتقال مباشرة بعد الكلمة اللي قبلها
            a, b = lo, min(hi, lo + 0.4 * count + 0.2)
        elif next_j is not None and owner[k] == owner[k - 1]:
            # أول الجملة: تتقال مباشرة قبل الكلمة اللي بعدها
            a, b = max(lo, hi - 0.4 * count - 0.2), hi
        else:
            # Whisper ما سمع والو في مدة طويلة: وقت Gemini، محصور بين الكلمات المربوطة
            a, b = max(lo, spans[i][0]), min(hi, spans[k - 1][1])
            if b - a < MIN_WORD * count:
                a, b = lo, hi
            b = min(b, a + 0.6 * count + 0.3)
        if b - a < MIN_WORD * count:
            b = a + MIN_WORD * count
        for (x, y, _token), t in zip(_spread(tokens[i:k], a, b), range(i, k)):
            times[t] = [x, y]
        i = k

    result, current, current_owner, last_start = [], [], None, 0.0
    for token, n, (a, b) in zip(tokens, owner, times):
        a = max(a, last_start)  # الترتيب يبقى كيما هو، بلا ما ندفعو الباقي للقدّام
        b = max(b, a + 0.05)
        last_start = a
        if a >= duration:
            continue
        if n != current_owner and current:
            result.append(current)
            current = []
        current_owner = n
        current.append([round(a, 2), round(min(b, duration), 2), token])
    if current:
        result.append(current)
    return [{"start": words[0][0], "end": words[-1][1], "text": " ".join(x[2] for x in words), "words": words}
            for words in result]


def correct_lines(segments, lines, state, clip_key, work_dir, log=print, context="", duration=None):
    """يرجّع أسطر الترجمة النهائية (ولا أسطر Whisper إذا Gemini ما خدمش)."""
    if not (config.FIX_SUBS and config.GEMINI_API_KEY):
        return lines
    if duration is None:
        duration = sum(end - start for _snap, start, end, _hook in segments)
    key = hashlib.sha1(f"{VERSION}|{clip_key}".encode("utf-8")).hexdigest()[:20]
    cached = state.get_cached("subs", key)
    if isinstance(cached, dict) and isinstance(cached.get("gemini"), list):
        # نحفظو كلام Gemini برك، والربط بالوقت يتعاود كل مرة (رخيص، وبلا طلب Gemini جديد)
        return align(cached["gemini"], lines, duration) if cached["gemini"] else lines

    whisper = "\n".join(f"[{l['start']:.1f}-{l['end']:.1f}] {l['text']}" for l in lines) or "(Whisper ما كتب والو)"
    prompt = PROMPT.format(name=config.INFLUENCER_NAME, origin=config.ORIGIN, dialect=config.DIALECT,
                           context=context or "-", whisper=whisper,
                           people=config.people_hint(for_subtitles=True))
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

    state.save_cached("subs", key, {"gemini": gemini_lines})
    result = align(gemini_lines, lines, duration)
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
