"""ملف ASS: الشارة + العنوان + الترجمة + سطر المصدر. FFmpeg (libass) يحرقهم في الفيديو.

ملاحظة مهمة: libass يقلب ترتيب الكلمات العربية كي نبدّلو اللون في نص السطر
(كل جزء ملوّن يولي "run" وحدو). لهذا كل سطر يكون لون واحد، والحركة (pop) في البداية برك.
"""
from . import config

# مناطق تيك توك: الفوق (0–150) والتحت (1450+) مغطيين بالأزرار والوصف
STYLES = """[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Badge,{sub},50,&H00141414,&H00141414,&H0000D2FF,&H00000000,-1,0,0,0,100,100,0,0,3,12,0,8,80,80,150,1
Style: Title,{title},76,&H00FFFFFF,&H00FFFFFF,&H33000000,&H00000000,-1,0,0,0,100,100,0,0,3,20,0,8,70,70,250,1
Style: Sub,{sub},110,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,8,3,2,60,60,560,1
Style: Credit,{latin},34,&H40FFFFFF,&H40FFFFFF,&H90000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,80,80,500,1
"""

POP = r"{\fscx82\fscy82\t(0,110,\fscx100\fscy100)}"


def ts(seconds):
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int(seconds % 3600 // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def escape(text):
    """نحيّو الرموز اللي ASS يفهمها كأوامر."""
    return (text or "").replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def clip_lines(timeline, transcripts):
    """جمل المقطع بوقت المقطع: [{start, end, text, words: [[بداية، نهاية، كلمة], ...]}].

    timeline: [(snap_idx, start, end, offset)] — offset = وين يبدا الجزء في المقطع.
    """
    lines = []
    for snap_idx, start, end, offset in timeline:
        for seg in transcripts.get(snap_idx) or []:
            if seg["end"] < start or seg["start"] > end:
                continue
            words = []
            for w in seg.get("words") or []:
                if w["start"] >= start - 0.05 and w["end"] <= end + 0.05:
                    a = offset + max(0.0, w["start"] - start)
                    b = offset + min(end, w["end"]) - start
                    if b > a:
                        words.append([round(a, 2), round(b, 2), w["w"]])
            if words:
                lines.append({"start": words[0][0], "end": words[-1][1],
                              "text": " ".join(w[2] for w in words), "words": words})
    lines.sort(key=lambda line: line["start"])
    return lines


def lines_to_words(lines):
    """(بداية، نهاية، كلمة، رقم الجملة) — رقم الجملة باش ما نخلطوش جملتين في سطر واحد."""
    words = []
    for n, line in enumerate(lines):
        for a, b, w in line["words"]:
            words.append((a, b, w, n))
    words.sort()
    return words


def clip_words(timeline, transcripts):
    return lines_to_words(clip_lines(timeline, transcripts))


def _is_latin(text):
    return any("a" <= ch.lower() <= "z" for ch in text)


def chunk_words(words, max_words=3, max_span=2.0, max_gap=0.6, max_chars=20):
    """يجمع الكلمات في مجموعات صغيرة (2–4 كلمات) تبان وحدة وحدة."""
    chunks, current = [], []
    for word in words:
        if current:
            span = word[1] - current[0][0]
            gap = word[0] - current[-1][1]
            chars = sum(len(w[2]) + 1 for w in current) + len(word[2])
            # كلمة لاتينية وسط العربي تخلط الترتيب → نخليوها في مجموعة وحدها
            mixed = _is_latin(word[2]) != _is_latin(current[-1][2])
            new_sentence = len(word) > 3 and word[3] != current[-1][3]
            if (len(current) >= max_words or span > max_span or gap > max_gap or chars > max_chars
                    or mixed or new_sentence):
                chunks.append(current)
                current = []
        current.append(word)
    if current:
        chunks.append(current)
    return chunks


def build_ass(duration, title, badge, credit, words):
    events = []

    def add(layer, start, end, style, text):
        if end - start >= 0.05 and text:
            events.append(f"Dialogue: {layer},{ts(start)},{ts(end)},{style},,0,0,0,,{text}")

    add(0, 0, duration, "Badge", escape(badge))
    if title:
        add(0, 0, duration, "Title", escape(title))
    if credit:
        add(0, 0, duration, "Credit", escape(credit))

    chunks = chunk_words(words)
    # الكتابة تبان قبل الكلام بشوية (SUB_LEAD): العين تقرا قبل ما الودن تسمع، كيما ترجمة تيك توك
    starts = []
    for chunk in chunks:
        start = max(0.0, chunk[0][0] - config.SUB_LEAD)
        starts.append(max(start, starts[-1]) if starts else start)
    for i, chunk in enumerate(chunks):
        end = chunk[-1][1] + 0.35
        if i + 1 < len(chunks):
            end = min(end, starts[i + 1])
        text = " ".join(escape(w[2]) for w in chunk)
        add(1, starts[i], min(end, duration), "Sub", POP + text)

    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {config.WIDTH}\nPlayResY: {config.HEIGHT}\n"
        "WrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
    )
    styles = STYLES.format(title=config.FONT_TITLE, sub=config.FONT_SUB, latin=config.FONT_LATIN)
    body = "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    return header + styles + "\n" + body + "\n".join(events) + "\n"
