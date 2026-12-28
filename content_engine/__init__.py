"""المونتاج الذكي: يحوّل سنابات النهار لمقاطع تيك توك مركّبة (عنوان + ترجمة + قصة).

المراحل:
  1. snaps.py       : يلقى السنابات ويقيس الصوت تاعهم.
  2. transcribe.py  : يكتب الكلام نص بـ faster-whisper (مع توقيت كل كلمة).
  3. pick.py        : Gemini يختار أقوى اللحظات ويكتب العناوين (وإلا اختيار أوتوماتيكي بالصوت).
  4. subtitles.py   : يحضّر ملف ASS (العنوان + الشارة + الترجمة كلمة بكلمة).
  5. render.py      : FFmpeg يقص ويركّب ويحرق النص في الفيديو (ترميز واحد برك).
  6. pipeline.py    : يربط كلش ويرجّع المقاطع الجاهزة.
  7. single.py      : فيديو واحد من عندك، كامل بلا قص (نفس العنوان والترجمة والبداية القوية).
"""

from .pipeline import BuiltClip, EngineResult, build_clips  # noqa: F401
from .single import build_single_clip  # noqa: F401,E402
