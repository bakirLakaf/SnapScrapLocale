"""إعدادات المونتاج الذكي. كلش يتقرا من متغيرات البيئة (GitHub Variables ولا ملف .env).

متغير فارغ = القيمة الافتراضية (GitHub يبعث "" كي يكون المتغير ماهوش معرّف).
"""
import os
import sys
from pathlib import Path


def env(name, default=""):
    value = os.environ.get(name, "")
    value = value.strip() if value else ""
    return value or default


def env_int(name, default):
    try:
        return int(env(name, str(default)))
    except ValueError:
        return default


def env_float(name, default):
    try:
        return float(env(name, str(default)))
    except ValueError:
        return default


REPO_ROOT = Path(__file__).resolve().parent.parent

# الحالة (ترجمات محفوظة، اختيارات النهار، رقم الحلقة). مجلد state/ يتحفظ بين التشغيلات في Actions.
STATE_DIR = Path(env("CONTENT_STATE_DIR", str(REPO_ROOT / "state" / "content_engine")))

# ── Gemini (اختيار اللحظات + العناوين) ─────────────────────────────────────
GEMINI_API_KEY = env("GEMINI_API_KEY")
# نجرّبو الموديلات بالترتيب: إذا واحد ماهوش متوفر ولا خلص الحد المجاني نروحو للي بعدو
_DEFAULT_MODELS = ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash"]
GEMINI_MODELS = list(dict.fromkeys([m for m in [env("GEMINI_MODEL")] + _DEFAULT_MODELS if m]))
GEMINI_INTERVAL = env_float("GEMINI_INTERVAL", 5)   # ثواني بين طلب وطلب (الحد المجاني في الدقيقة)
GEMINI_TIMEOUT = env_float("GEMINI_TIMEOUT", 300)   # أقصى وقت نستنّاو فيه رد طلب واحد (الاختيار تاع الليل كبير)
GEMINI_TITLE_TIMEOUT = env_float("GEMINI_TITLE_TIMEOUT", 120)  # عنوان فيديو واحد: إذا ما ردّش، الموديل الجاي
VISION_BATCH = env_int("VISION_BATCH", 30)          # كم صورة سناب في طلب واحد
FIX_SUBS = env("FIX_SUBS", "1") == "1"              # Gemini يسمع الصوت ويصحح الترجمة
SUB_LEAD = env_float("SUB_LEAD", 0.1)              # الترجمة تبان قبل الكلام بـ 0.1 ثانية

# ── Whisper (الكلام ← نص) ─────────────────────────────────────────────────
WHISPER_MODEL = env("WHISPER_MODEL", "medium")      # small أسرع، medium أدق للهجة
WHISPER_DEVICE = env("WHISPER_DEVICE", "auto")      # auto / cpu / cuda
WHISPER_COMPUTE = env("WHISPER_COMPUTE", "int8")    # int8 مليح للـ CPU
WHISPER_BEAM = env_int("WHISPER_BEAM", 1)  # 1 = أسرع بزاف. Gemini يصحح الترجمة من بعد
WHISPER_PROMPT = env("WHISPER_PROMPT", "سوالف باللهجة السعودية بين ضاري وربعه في الخيمة.")

# ── المقاطع ───────────────────────────────────────────────────────────────
MAX_CLIPS = env_int("MAX_CLIPS", 5)
MIN_CLIP_SEC = env_float("MIN_CLIP_SEC", 12)
MAX_CLIP_SEC = env_float("MAX_CLIP_SEC", 180)       # القصة تكمل للآخر (ما نقصّوش البداية)
MAX_PARTS = env_int("MAX_PARTS", 24)                # أكبر عدد سنابات في مقطع واحد
HOOK_TEASER = env("HOOK_TEASER", "1") == "1"       # يعرض الذروة في أول ثانيتين
MIN_SCORE = env_float("MIN_SCORE", 5)              # Gemini يعطي نقطة من 10، تحتها ما نديروش المقطع

INFLUENCER_NAME = env("INFLUENCER_NAME", "ضاري الفلاح")
SNAP_HANDLE = env("SNAP_USERNAME", "dary_1256")
SERIES_NAME = env("SERIES_NAME", "يوميات ضاري")
# جنسية المؤثر (صفة تنتهي بـ ي): تحدّد اللهجة في العناوين والترجمة. سعودي → «باللهجة السعودية»
ORIGIN = env("CLIP_ORIGIN", "سعودي").strip()
DIALECT = f"ال{ORIGIN}ة" if ORIGIN.endswith("ي") else ORIGIN
# وصف قصير للمحتوى يساعد Gemini يختار القصص
CONTENT_HINT = env("CLIP_CONTEXT", "سوالف وجلسات مع ربعه (خيمة، بر، سيارة، قهوة)")
BASE_HASHTAGS = env("CLIP_HASHTAGS", "#ضاري_الفلاح #سنابات #السعودية #fyp")
# ناس ضاري اللي يبانو بزاف (باش Gemini يكتبهم صح في العناوين والترجمة). ماشي كلهم في كل فيديو:
# يذكرهم برك إذا تنسمعو ولا بانو مكتوبين. البوت 2 (CLIP_ACCOUNT) بلا أسماء، إلا إذا حطيت KNOWN_PEOPLE.
DARI_PEOPLE = "ضاري، أصيل، ناصر، أبو خالد، عمو الزيكا، أبو حجاج"
KNOWN_PEOPLE = env("KNOWN_PEOPLE", "" if os.environ.get("CLIP_ACCOUNT", "").strip() else DARI_PEOPLE)


def people_hint(for_subtitles=False):
    """سطر للبرومبت فيه الأسماء (فارغ إذا ما كانش)."""
    people = KNOWN_PEOPLE.strip()
    if not people:
        return ""
    if for_subtitles:
        return (f"أسماء ناس يبانو بزاف في سنابات {INFLUENCER_NAME}: {people}. "
                "إذا سمعت واحد منهم اكتبو بهاذ الطريقة بالضبط، وما تزيدش اسم ما انقالش.")
    return (f"أسماء ناس يبانو بزاف في سنابات {INFLUENCER_NAME} (باش تكتبهم صح): {people}. "
            "ماشي كلهم في كل فيديو: ما تذكر واحد منهم إلا إذا تسمع اسمو ولا يبان مكتوب.")
# فيديو من عندك: Gemini يشوف الفيديو نفسو (نسخة صغيرة بالصوت) باش العنوان يحكي واش صرا بالصح
GEMINI_VIDEO = env("GEMINI_VIDEO", "1") == "1"
GEMINI_VIDEO_MAX_MB = env_float("GEMINI_VIDEO_MAX_MB", 15)  # حد Gemini للطلب 20MB
# ذكر حساب السناب (dary_1256) فوق الفيديو وفي الوصف: مطفي. 1 = يرجع في الزوج.
SHOW_CREDIT = env("SHOW_CREDIT", "0") == "1"

# ── الفيديو ───────────────────────────────────────────────────────────────
WIDTH, HEIGHT, FPS = 1080, 1920, 30
VIDEO_CRF = env_int("CLIP_CRF", 21)
MAX_FILE_MB = env_float("MAX_FILE_MB", 45)  # حد تيليغرام 50MB → نخليو هامش
VIDEO_PRESET = env("CLIP_PRESET", "veryfast")
FFMPEG_THREADS = env("FFMPEG_THREADS", "2")


def _default_fonts():
    """Noto على Linux (Actions). على Windows إذا Noto ماهوش مثبّت نستعملو Tahoma (فيه العربية)."""
    if sys.platform == "win32":
        fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        if (fonts / "NotoKufiArabic-Bold.ttf").exists():
            return "Noto Kufi Arabic", "Noto Sans Arabic"
        return "Tahoma", "Tahoma"
    return "Noto Kufi Arabic", "Noto Sans Arabic"


_TITLE_FONT, _SUB_FONT = _default_fonts()
FONT_TITLE = env("FONT_TITLE", _TITLE_FONT)
FONT_SUB = env("FONT_SUB", _SUB_FONT)
# سطر المصدر (Snapchat: dary_1256) بالحروف اللاتينية — يحتاج خط لاتيني
FONT_LATIN = env("FONT_LATIN", "Arial" if sys.platform == "win32" else "DejaVu Sans")
FONTS_DIR = env("FONTS_DIR")  # اختياري: مجلد فيه ملفات خطوط زايدة
