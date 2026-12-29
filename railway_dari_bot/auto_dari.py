#!/usr/bin/env python3
"""
auto_dari.py — بوت يومي مستقل (GitHub Actions أو Railway Cron).

يقوم بالتسلسل التالي مرة واحدة ثم ينطفئ:
  1. فك حزمة التوكنات/الأسرار (TOKENS_BUNDLE) إلى أماكنها على الـ Volume.
  2. تحميل سنابات حساب ضاري الفلاح (dary_1256).
  3. دمج الشورتس + الفيديو الطويل (merged_all.mp4) عبر --all.
  4. رفعها على القناة المستهدفة (CHANNEL_ID) فقط مع جدولة النشر.
  5. حذف كل مجلدات الحساب (merged + not merged) بعد نجاح الرفع.

ملاحظة: هذا الملف لا يلمس أي كود موجود في المشروع — يستدعيه فقط كـ "صندوق أدوات".
كل الإعدادات تُقرأ من متغيرات البيئة (انظر README.md).
"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# جذر المشروع = المجلد الأب لمجلد هذا السكربت (railway_dari_bot/)
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

# ── الإعدادات (متغيرات بيئة قابلة للتحكم) ──────────────────────────────────
SNAP_USERNAME = os.environ.get("SNAP_USERNAME", "dary_1256")
CHANNEL_ID = os.environ.get("CHANNEL_ID", "UCg5d06i5nWe5FihOOilC-Kg")
INFLUENCER_NAME = os.environ.get("INFLUENCER_NAME", "ضاري الفلاح")
USER_ID = os.environ.get("SNAPSCRAP_USER_ID", "1")

# الجزائر = UTC+1 (بدون توقيت صيفي)
ALGERIA_TZ = timezone(timedelta(hours=1))
# ساعة نشر الفيديو الطويل بتوقيت الجزائر (الافتراضي 00:30، أي ساعة بعد بدء العملية 23:30)
PUBLISH_HOUR_DZ = int(os.environ.get("PUBLISH_HOUR_DZ", "0"))
PUBLISH_MINUTE_DZ = int(os.environ.get("PUBLISH_MINUTE_DZ", "30"))
# الشورتس: أول واحد ينشر الساعة 8 صباحاً من اليوم التالي، ثم كل 15 دقيقة واحد
SHORTS_PUBLISH_HOUR_DZ = int(os.environ.get("SHORTS_PUBLISH_HOUR_DZ", "8"))
SHORTS_PUBLISH_MINUTE_DZ = int(os.environ.get("SHORTS_PUBLISH_MINUTE_DZ", "0"))
SHORTS_INTERVAL_MINUTES = int(os.environ.get("SHORTS_INTERVAL_MINUTES", "15"))
# privacy: عند الجدولة يجب أن تكون private (شرط يوتيوب)
DELETE_AFTER_UPLOAD = os.environ.get("DELETE_AFTER_UPLOAD", "1") == "1"
# حد خيوط ffmpeg لتفادي نفاد الذاكرة (OOM) على حاويات Railway المحدودة
FFMPEG_THREADS = os.environ.get("FFMPEG_THREADS", "2")
# إعادة تحميل قسرية: تتجاهل سجل التتبّع (download_history.json) وتُعيد تنزيل سنابات
# اليوم من جديد. مفيدة لإعادة معالجة تاريخ سبق التعامل معه (الافتراضي: معطّل).
FORCE_RELOAD = os.environ.get("FORCE_RELOAD", "0") == "1"
# المونتاج الذكي (content_engine): بلاصة لصق كل 7 سنابات، يطلّع 4–6 مقاطع مركّبة بعنوان وترجمة.
# يخدم مع تيليغرام برك. CONTENT_ENGINE=1 في GitHub Variables باش يتشعل، 0 يرجع الدمج القديم.
CONTENT_ENGINE = os.environ.get("CONTENT_ENGINE", "0").strip() == "1"
# للتجربة: يعاود يختار ويبعث مقاطع اليوم حتى لو تبعثو من قبل (زر force في Run workflow)
FORCE_RESEND = os.environ.get("FORCE_RESEND", "0").strip() == "1"
# تيك توك (Inbox API) — في GitHub Variables:
#   TIKTOK_ENABLED=1 → زر «📲 ابعثو لتيك توك» تحت كل مقطع في تيليغرام (تبعث وحدة وحدة)
#   TIKTOK_AUTO=1    → زيادة على هذا: أقوى 4 مقاطع يروحو للصندوق وحدهم
TIKTOK_UPLOAD = os.environ.get("TIKTOK_UPLOAD", "0").strip() == "1"
TIKTOK_AUTO = os.environ.get("TIKTOK_AUTO", "0").strip() == "1"
# قناة يوتيوب الثانية: المقاطع المعدّلة (نفسهم تاع تيك توك) تترفع Shorts مبرمجين.
# YOUTUBE2_CHANNEL_ID في GitHub Variables (فارغ = ما نرفعوش). انظر youtube_clips.py
YOUTUBE2_CHANNEL_ID = os.environ.get("YOUTUBE2_CHANNEL_ID", "").strip()

# الأزرار تحت المقاطع تخدم في GitHub برك (تجيب المقطع من artifact التشغيل).
# في خدمة الحاسوب ما كانش artifact، لهذا الحاسوب يبعث وحدو (TIKTOK_AUTO=1).
ON_GITHUB = os.environ.get("GITHUB_ACTIONS", "").lower() == "true"
# أصغر حجم مقبول للفيديو المدمج (أقل من ذلك = تالف/ناقص)
MIN_VALID_BYTES = 100 * 1024

STORIES_DIR = REPO_ROOT / "stories"
TOKENS_DIR = STORIES_DIR / "tokens"
# التحميل مرة وحدة في الليلة: تيليغرام يحمّل ويكتب هاذ الملف، ويوتيوب ياخذو مع السنابات
# (artifact اسمو snaps-raw) وما يعاودش يطلب Snapchat. انظر .github/scripts/fetch_shared_snaps.sh
DOWNLOAD_STATUS = STORIES_DIR / "download_status.json"
DOWNLOAD_STATUS_MAX_AGE = 3 * 3600
# SNAP_DOWNLOAD_ONLY=1: يحمّل برك ويخرج (خطوة منفصلة في workflow تيليغرام، بلا تقرير)
DOWNLOAD_ONLY = os.environ.get("SNAP_DOWNLOAD_ONLY", "0").strip() == "1"
# SnapScrap.py يخرج بهاذ الكود كي Snapchat يسدّ السيرفر (403)
BLOCKED_EXIT = 3
# SnapScrap.py: الحساب كاين بصح ما عندوش ستوري (ماشي خطأ)
NO_STORY_EXIT = 4
BLOCKED_REASON = ("Snapchat سدّ سيرفرات GitHub (403). البوت ما عاودش يطلب باش ما يزيدش يتعلّم عليه. "
                  "الحل: Tailscale من PC الدار (شوف README)، ولا استنى يتنحّى الحجب.")
CLIENT_SECRETS_DIR = REPO_ROOT / "webapp" / "client_secrets"


from notify import REPORT  # noqa: E402  تقرير تيليغرام في آخر التشغيل


def log(msg):
    print(f"[{datetime.now(ALGERIA_TZ).strftime('%Y-%m-%d %H:%M:%S')} DZ] {msg}", flush=True)
    REPORT.capture(str(msg))


# ── 1. فك حزمة التوكنات من TOKENS_BUNDLE ───────────────────────────────────
def restore_tokens_bundle():
    """
    يفك TOKENS_BUNDLE (tar.gz مرمّز base64) إلى:
      - stories/tokens/*.json
      - webapp/client_secrets/*.json
    كلاهما يُستخرج دائماً: الحزمة هي المصدر، فبعد إعادة ربط القناة يحل التوكن الجديد
    محل القديم على الـ Volume، وتُمسح حالته القديمة (invalid/cooldown) من token_health.
    """
    bundle = os.environ.get("TOKENS_BUNDLE", "").strip()
    if not bundle:
        log("⚠️ لا يوجد TOKENS_BUNDLE في البيئة — أعتمد على ما هو موجود على الـ Volume.")
        return

    TOKENS_DIR.mkdir(parents=True, exist_ok=True)
    CLIENT_SECRETS_DIR.mkdir(parents=True, exist_ok=True)

    try:
        raw = base64.b64decode(bundle)
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
            members = tar.getmembers()
            extracted_tokens, extracted_secrets = [], 0
            for m in members:
                if not m.isfile():
                    continue
                name = m.name.replace("\\", "/")
                data = tar.extractfile(m).read()

                if name.startswith("tokens/"):
                    dest = TOKENS_DIR / Path(name).name
                    dest.write_bytes(data)
                    extracted_tokens.append(dest.name)
                elif name.startswith("client_secrets/"):
                    dest = CLIENT_SECRETS_DIR / Path(name).name
                    dest.write_bytes(data)  # دائماً
                    extracted_secrets += 1

        from webapp.youtube_service import load_token_health, save_token_health
        health = load_token_health(USER_ID)
        for n in extracted_tokens:
            health.pop(n, None)
        save_token_health(health, USER_ID)
        log(f"✅ تم فك الحزمة: {len(extracted_tokens)} توكن، {extracted_secrets} ملف أسرار.")
    except Exception as e:
        log(f"❌ فشل فك TOKENS_BUNDLE: {e}")
        raise


# ── 2. ضمان وجود إعدادات الحساب (الاسم الحقيقي للمؤثر) ──────────────────────
def ensure_account_config():
    """يتأكد أن إعدادات الحساب تحوي influencer_name الصحيح حتى تظهر الهاشتاقات والاسم."""
    try:
        from webapp.app import get_accounts, save_accounts
    except Exception as e:
        log(f"⚠️ تعذّر تحميل إعدادات الحساب: {e}")
        return

    try:
        accounts = get_accounts(USER_ID)
        found = None
        for a in accounts:
            if a.get("username") == SNAP_USERNAME:
                found = a
                break
        if found is None:
            accounts.append({
                "username": SNAP_USERNAME,
                "checked": True,
                "avatar": None,
                "influencer_name": INFLUENCER_NAME,
            })
        elif found.get("influencer_name") != INFLUENCER_NAME:
            found["influencer_name"] = INFLUENCER_NAME
        save_accounts(accounts, USER_ID)
        log(f"✅ إعدادات الحساب جاهزة: {SNAP_USERNAME} → {INFLUENCER_NAME}")
    except Exception as e:
        log(f"⚠️ تعذّر حفظ إعدادات الحساب: {e}")


# ── 3. حساب وقت النشر المجدول (UTC) ────────────────────────────────────────
def snap_date_str():
    """يوم السنابات بتوقيت الجزائر. تشغيل قبل 06:00 (cron تأخّر بعد منتصف الليل) يُحسب لليوم السابق.

    SNAP_DATE=YYYY-MM-DD يفرض اليوم (خدمة الحاسوب كي تعوّض تشغيل فات، باش يتحسب لليلة الصحيحة).
    """
    forced = os.environ.get("SNAP_DATE", "").strip()
    if forced:
        try:
            return datetime.strptime(forced, "%Y-%m-%d").strftime("%Y-%m-%d")
        except ValueError:
            log(f"⚠️ SNAP_DATE غالط ({forced}) — نستعملو تاريخ اليوم.")
    return (datetime.now(ALGERIA_TZ) - timedelta(hours=6)).strftime("%Y-%m-%d")


def compute_publish_at(date_str):
    """
    وقت نشر الفيديو الطويل (UTC) مربوطاً بيوم السنابات وليس بلحظة التشغيل:
    الساعات 12–23 = نفس يوم السنابات، والساعات 0–11 = بعد منتصف الليل التالي (الافتراضي 00:30).
    إن فات الوقت بسبب تأخر التشغيل، يجعله upload_from_folder بعد 5 دقائق من الرفع بدل تأجيله يوماً.
    """
    snap_day = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=ALGERIA_TZ)
    target_dz = snap_day + timedelta(
        days=0 if PUBLISH_HOUR_DZ >= 12 else 1, hours=PUBLISH_HOUR_DZ, minutes=PUBLISH_MINUTE_DZ
    )
    target_utc = target_dz.astimezone(timezone.utc)
    return target_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), target_dz


def compute_shorts_publish_at(date_str):
    """
    يُرجع (publish_at, first_dz) لأول شورت:
    أول شورت ينشر الساعة 8 صباحاً من اليوم *التالي* ليوم تحميل السنابات،
    ثم كل شورت بعده +SHORTS_INTERVAL_MINUTES.

    upload_from_folder يحسب الإزاحة = رقم الشورت × الفاصل (merged_1 → +فاصل واحد).
    لذا نطرح فاصلاً واحداً من وقت الأساس حتى يقع merged_1 على 8:00 بالضبط:
        merged_1 → base + 1×15 = 8:00 ✓   |   merged_2 → base + 2×15 = 8:15 ✓
    """
    import datetime as dt_mod
    snap_day = datetime.strptime(date_str, "%Y-%m-%d")
    first_dz_naive = snap_day + timedelta(
        days=1, hours=SHORTS_PUBLISH_HOUR_DZ, minutes=SHORTS_PUBLISH_MINUTE_DZ
    )
    first_dz = first_dz_naive.replace(tzinfo=ALGERIA_TZ)
    base_dz = first_dz - timedelta(minutes=SHORTS_INTERVAL_MINUTES)
    base_utc = base_dz.astimezone(dt_mod.timezone.utc)
    return base_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), first_dz


# ── حد خيوط ffmpeg (تفادي OOM دون تعديل merge_videos.py) ────────────────────
def setup_ffmpeg_thread_limit():
    """
    ينشئ wrapper باسم ffmpeg في مقدمة PATH يحقن -threads للحد من استهلاك الذاكرة.
    السبب: merge_videos.py يستدعي ffmpeg من PATH دون تحديد -threads، فيختار x264
    عدد خيوط = عدد المعالجات (60 على Railway) → نفاد الذاكرة وقتل العملية (SIGKILL 9).
    لا يلمس أي كود أصلي — مجرد اعتراض لاستدعاء ffmpeg.
    """
    if sys.platform == "win32":
        return  # غير مطلوب محلياً على ويندوز
    real = shutil.which("ffmpeg")
    if not real:
        log("⚠️ لم يُعثر على ffmpeg في PATH — تخطّي حد الخيوط.")
        return
    # غلاف Python: يحقن -threads قبل ملف الإخراج مباشرة (خيار إخراج) ليحد من
    # المُرمِّز x264 — وهو مصدر استهلاك الذاكرة. وضعه قبل -i يحد المُفكِّك فقط (لا يكفي).
    # استدعاءات الفحص (مثل -version) تمر دون تعديل.
    content = (
        f"#!{sys.executable}\n"
        "import os, sys\n"
        f"REAL = {real!r}\n"
        f"T = {FFMPEG_THREADS!r}\n"
        "args = sys.argv[1:]\n"
        "passthrough = ('-version', '-buildconf', '-encoders', '-decoders',\n"
        "               '-formats', '-codecs', '-h', '-help', '-L', '-licenses')\n"
        "if args and args[0] in passthrough:\n"
        "    os.execv(REAL, [REAL] + args)\n"
        "if args:\n"
        "    # أدرج -threads قبل آخر وسيط (ملف الإخراج) ليُطبَّق على المُرمِّز\n"
        "    args = args[:-1] + ['-threads', T] + [args[-1]]\n"
        "os.execv(REAL, [REAL] + args)\n"
    )
    # مرشّحات قابلة للتنفيذ — نتجنّب /tmp لأنه قد يكون noexec على Railway
    candidates = [
        REPO_ROOT / ".ffwrap_bin",
        Path.home() / ".ffwrap_bin",
        Path("/usr/local/ffwrap_bin"),
    ]
    for bin_dir in candidates:
        try:
            bin_dir.mkdir(parents=True, exist_ok=True)
            wrapper = bin_dir / "ffmpeg"
            wrapper.write_text(content, encoding="utf-8")
            os.chmod(wrapper, 0o755)
            # تحقّق فعلي أن الموقع قابل للتنفيذ (يكشف noexec)
            test = subprocess.run([str(wrapper), "-version"], capture_output=True, text=True)
            if test.returncode == 0:
                os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
                log(f"🧵 تم تفعيل حد خيوط ffmpeg = {FFMPEG_THREADS} (عبر {bin_dir})")
                return
            log(f"⚠️ {bin_dir} غير قابل للتنفيذ (noexec؟) — أجرّب موقعاً آخر.")
        except Exception as e:
            log(f"⚠️ تعذّر إنشاء الغلاف في {bin_dir}: {e}")
            continue
    log("⚠️ تعذّر تفعيل غلاف حد الخيوط — قد يحدث نفاد ذاكرة أثناء الدمج.")


# ── التحقق من سلامة الفيديو المدمج ──────────────────────────────────────────
def validate_video(path):
    """يُرجع True إن كان الفيديو مكتملاً وقابلاً للقراءة (له مدة/moov)."""
    if not path.exists() or path.stat().st_size < MIN_VALID_BYTES:
        return False
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return True  # تعذّر التحقق العميق — نكتفي بفحص الحجم
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=60,
        )
        dur = (r.stdout or "").strip()
        return r.returncode == 0 and dur not in ("", "N/A") and float(dur) > 0
    except Exception:
        return False


# ── 4. تشغيل أمر فرعي ──────────────────────────────────────────────────────
def run_cmd(cmd, label, extra_env=None):
    log(f"▶️ {label}: {' '.join(str(c) for c in cmd)}")
    env = os.environ.copy()
    env["SNAPSCRAP_LANG"] = "en"
    env["SNAPSCRAP_USER_ID"] = str(USER_ID)
    env["PYTHONUNBUFFERED"] = "1"
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env)
    run_cmd.last_code = proc.returncode
    if proc.returncode != 0:
        log(f"⚠️ {label} انتهى برمز {proc.returncode}")
    return proc.returncode == 0


run_cmd.last_code = 0


# ── 5. الحذف بعد الرفع ─────────────────────────────────────────────────────
def cleanup_account(date_str):
    for kind in ("merged", "not merged"):
        folder = STORIES_DIR / kind / SNAP_USERNAME / date_str
        if folder.exists():
            try:
                shutil.rmtree(folder)
                log(f"🗑️ حُذف: {folder.relative_to(REPO_ROOT)}")
            except Exception as e:
                log(f"⚠️ تعذّر حذف {folder}: {e}")
        # نظّف مجلد الحساب الأب إن أصبح فارغاً
        parent = STORIES_DIR / kind / SNAP_USERNAME
        if parent.exists() and not any(parent.iterdir()):
            try:
                parent.rmdir()
            except Exception:
                pass


# ── سجل الرفع (يمنع إعادة الرفع كي تعاود تشغيل الـ workflow) ─────────────────
def make_sources(date_str):
    """يرجع دالة: مقطع مدموج → السنابات الخام اللي تصنع منها."""
    from merge_videos import CHUNK_SIZE
    from upload_log import chunk_sources

    return chunk_sources(STORIES_DIR / "not merged" / SNAP_USERNAME / date_str, CHUNK_SIZE)


def youtube_upload_logged(destination, sources, merged_dir, date_str, **kwargs):
    """يغلّف upload_from_folder: يفوّت اللي ترفع من قبل، ويسجّل اللي ترفع درك.

    upload_from_folder عندو سجل داخلي (upload_meta.json) يتمسح مع جهاز GitHub،
    فنعمرولو قبل الرفع المقاطع اللي سجلنا عندنا باش يفوّتهم وحدو.
    """
    import json

    from upload_log import UploadLog
    from webapp.youtube_service import upload_from_folder

    ulog = UploadLog(destination, sources)
    want = "full" if destination == "youtube_full" else "short"
    meta_file = merged_dir / "uploaded_youtube" / "upload_meta.json"
    meta_file.parent.mkdir(parents=True, exist_ok=True)
    try:
        history = json.loads(meta_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        history = []
    candidates = ([merged_dir / "merged_all.mp4"] if want == "full" else
                  sorted(merged_dir.glob("merged_*.mp4")))
    for path in candidates:
        if path.name == "merged_all.mp4" and want == "short":
            continue
        if path.exists() and ulog.is_done(path) and not any(h.get("path") == path.name for h in history):
            log(f"⏭️ {path.name}: ترفع ليوتيوب من قبل، نفوتوه.")
            # النوع "logged" ما يدخلش في حساب أرقام الأجزاء
            history.append({"path": path.name, "type": "logged"})
    meta_file.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        return upload_from_folder(SNAP_USERNAME, date_str, **kwargs)
    finally:
        # حتى إذا طاح في النص: نسجّلو كل واحد ترفع
        try:
            done = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            done = []
        for entry in done:
            path = merged_dir / entry.get("path", "")
            if entry.get("type") == want and entry.get("id") and path.exists() and not ulog.is_done(path):
                ulog.mark_done(path, date_str, ref=entry["id"])
                kind = "الطويل" if want == "full" else "شورت"
                REPORT.add(f"✅ يوتيوب ({kind}): {entry.get('title', path.name)}")
                REPORT.add(f"🔗 https://youtu.be/{entry['id']}")


# ── المونتاج الذكي → تيليغرام (+ صندوق تيك توك) ────────────────────────────
def moment_log(destination):
    """سجل بالبصمة تاع اللحظة (سناب + من وين لوين) ماشي بالملف: نفس السناب يقدر يعطي زوج مقاطع."""
    from upload_log import UploadLog

    class MomentLog(UploadLog):
        def __init__(self):
            super().__init__(destination, sources=lambda path: [])
            self.keys = {}

        def hashes(self, path):
            return self.keys.get(Path(path).name) or super().hashes(path)

        def keys_done(self, keys):
            return bool(keys) and all(k in self.entries for k in keys)

    return MomentLog()


def send_clips_to_tiktok(clips, date_str):
    """يبعث المقاطع لصندوق تيك توك (Inbox): توصل للتطبيق كمسودات، وأنت تضغط نشر.

    أقوى المقاطع أولاً (حتى TIKTOK_MAX_PER_RUN=4، حد تيك توك للمقاطع المعلّقة).
    أخطاء تيك توك ما تطيّحش التشغيل: تيليغرام راهو وصل من قبل.
    """
    from tiktok_upload import TikTokError, access_token, upload_shorts

    tiktok_log = moment_log("tiktok_clips")  # بعد تيليغرام باش يقرا السجل الجديد
    for clip in clips:
        tiktok_log.keys[clip.video.name] = clip.keys
    try:
        token = access_token()
        sent = upload_shorts([c.video for c in clips], log, token=token,
                             upload_log=tiktok_log, date_str=date_str)
    except TikTokError as error:
        log(f"⚠️ تيك توك: {error}")
        return
    if sent:
        REPORT.add(f"📲 تيك توك: {sent} مقاطع في الصندوق. افتح التطبيق، الصق الوصف من هنا وانشر.")


def send_engine_clips(date_str):
    """يركّب المقاطع ويبعثهم. يرجّع False إذا المونتاج طاح (باش نرجعو للدمج القديم).

    أخطاء تيليغرام ما ترجّعش False: تطلع كـ SystemExit كيما قبل (المشكل ماشي في المونتاج).
    """
    from telegram_send import TelegramError, send_shorts

    raw_dir = STORIES_DIR / "not merged" / SNAP_USERNAME / date_str
    out_dir = STORIES_DIR / "merged" / SNAP_USERNAME / date_str

    clip_log = moment_log("telegram_clips")
    yt2_log = moment_log("youtube2_clips") if YOUTUBE2_CHANNEL_ID else None

    def is_sent(keys):
        """المقطع خالص غير إذا وصل لتيليغرام ولقناة يوتيوب 2 (إذا مشعولة): باش يوتيوب 2 يعوّض ليلة فاتت."""
        return clip_log.keys_done(keys) and (yt2_log is None or yt2_log.keys_done(keys))

    try:
        from content_engine import build_clips

        if FORCE_RESEND:
            log("🔁 وضع التجربة (force): نعاودو نختارو ونبعثو حتى اللي تبعث من قبل.")
        result = build_clips(raw_dir, out_dir, date_str, log=log,
                             is_sent=None if FORCE_RESEND else is_sent, force=FORCE_RESEND)
    except Exception as error:
        import traceback

        traceback.print_exc()
        log(f"❌ المونتاج الذكي طاح: {type(error).__name__}: {error}")
        return False

    clips = [c for c in result.clips if validate_video(c.video)]
    if not clips:
        if result.skipped:
            log("ℹ️ كل مقاطع اليوم تبعثو من قبل.")
            return True
        log("⚠️ المونتاج الذكي ما طلّع حتى مقطع صالح.")
        return False
    for clip in clips:
        clip_log.keys[clip.video.name] = clip.keys
    try:
        send_shorts([c.video for c in clips], log, name=INFLUENCER_NAME, date_str=date_str,
                    upload_log=None if FORCE_RESEND else clip_log, mode_note="clips",
                    tiktok_buttons=TIKTOK_UPLOAD and ON_GITHUB)
        if FORCE_RESEND:  # نسجلوهم برك باش التشغيل العادي الجاي ما يعاودش يبعثهم
            for clip in clips:
                clip_log.mark_done(clip.video, date_str)
    except TelegramError as error:
        raise SystemExit(str(error)) from None
    if TIKTOK_UPLOAD and TIKTOK_AUTO:
        send_clips_to_tiktok(clips, date_str)
    if yt2_log is not None:
        upload_clips_to_youtube2(clips, date_str, yt2_log)
    return True


def restore_yt2_tokens():
    """توكنات القناة 2 اللي تربطو من التيليفون (yt2_connect.py) ← stories/tokens.

    YT2_TOKENS = base64 تاع JSON {اسم الملف: التوكن}. يتفك من بعد TOKENS_BUNDLE، يعني هو اللي يغلب.
    """
    raw = os.environ.get("YT2_TOKENS", "").strip()
    if not raw:
        return 0
    try:
        data = json.loads(base64.b64decode(raw).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        log(f"⚠️ يوتيوب 2: YT2_TOKENS ما تقراش ({error}).")
        return 0
    TOKENS_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    for name, content in data.items():
        if isinstance(content, str) and re.fullmatch(r"token_\d+_UC[\w-]{10,40}\.json", name):
            (TOKENS_DIR / name).write_text(content, encoding="utf-8")
            written.append(name)
    if written:
        from webapp.youtube_service import load_token_health, save_token_health
        health = load_token_health(USER_ID)
        for name in written:
            health.pop(name, None)
        save_token_health(health, USER_ID)
        log(f"✅ يوتيوب 2: {len(written)} توكن من YT2_TOKENS.")
    return len(written)


def upload_clips_to_youtube2(clips, date_str, yt2_log):
    """قناة يوتيوب الثانية. الأخطاء ما تطيّحش التشغيل: تيليغرام وصل من قبل."""
    from youtube_clips import upload_clips

    for clip in clips:
        yt2_log.keys[clip.video.name] = clip.keys
    try:
        if os.environ.get("TOKENS_BUNDLE", "").strip():
            restore_tokens_bundle()
        restore_yt2_tokens()
        sent = upload_clips(clips, date_str, log, upload_log=yt2_log, report=REPORT)
    except Exception as error:
        log(f"⚠️ يوتيوب 2: {type(error).__name__}: {error}")
        return
    if sent:
        log(f"📺 يوتيوب 2: {sent} مقاطع مبرمجين.")


# ── التحميل (مرة وحدة في الليلة) ───────────────────────────────────────────
def read_download_status(date_str):
    """حالة تحميل اليوم إذا تحمّل قبل (في نفس التشغيل ولا جات من تشغيل تيليغرام)."""
    try:
        status = json.loads(DOWNLOAD_STATUS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if status.get("date") != date_str or status.get("user") != SNAP_USERNAME:
        return None
    if time.time() - float(status.get("at", 0)) > DOWNLOAD_STATUS_MAX_AGE:
        return None
    return status


def write_download_status(date_str, code):
    status = {
        "date": date_str,
        "user": SNAP_USERNAME,
        "rc": code,
        "at": time.time(),
        "by": f"{os.environ.get('GITHUB_WORKFLOW', 'local')} #{os.environ.get('GITHUB_RUN_ID', '-')}",
    }
    try:
        DOWNLOAD_STATUS.parent.mkdir(parents=True, exist_ok=True)
        DOWNLOAD_STATUS.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
    except OSError as error:
        log(f"⚠️ ما قدرتش نكتب حالة التحميل: {error}")


def download_snaps(date_str):
    """يحمّل سنابات اليوم ويرجّع الكود (0 = مليح، 3 = Snapchat سدّنا).

    إذا تحمّلو قبل (خطوة التحميل تاع تيليغرام، ولا يوتيوب جابهم من تيليغرام) ما نطلبوش Snapchat مرة ثانية.
    وإذا Snapchat سدّنا قبل شوية، ما نعاودوش نطلبو (كل طلب يزيد يأكدلو بلي حنا بوت).
    """
    if not FORCE_RELOAD:
        status = read_download_status(date_str)
        if status and status.get("rc") == 0:
            raw_dir = STORIES_DIR / "not merged" / SNAP_USERNAME / date_str
            if raw_dir.is_dir() and any(raw_dir.glob("*.mp4")):
                log(f"ℹ️ السنابات تحمّلو قبل ({status.get('by')}) — ما طلبناش Snapchat مرة ثانية.")
                return 0
        if status and status.get("rc") == BLOCKED_EXIT:
            log(f"ℹ️ Snapchat سدّنا قبل شوية ({status.get('by')}) — ما نعاودوش نطلبو.")
            return BLOCKED_EXIT
        if status and status.get("rc") == NO_STORY_EXIT:
            return NO_STORY_EXIT

    dl_env = None
    if FORCE_RELOAD:
        dl_env = {"SNAPSCRAP_FORCE_RELOAD": "1"}
        log("🔄 وضع إعادة التحميل القسري مفعّل — سيتم تجاهل سجل التتبّع وإعادة تنزيل سنابات اليوم.")
    run_cmd(
        [sys.executable, str(REPO_ROOT / "SnapScrap.py"), SNAP_USERNAME, "--date", date_str],
        "تحميل السنابات",
        extra_env=dl_env,
    )
    code = run_cmd.last_code
    write_download_status(date_str, code)
    return code


def download_only():
    """خطوة التحميل وحدها (workflow تيليغرام): تحمّل، تكتب الحالة وتخرج بلا تقرير.

    الخطوة الجاية تبعث السنابات ليوتيوب، والخطوة الرئيسية تقرا الحالة وتبعث التقرير.
    """
    date_str = snap_date_str()
    log(f"📅 تحميل سنابات {date_str} (خطوة التحميل وحدها)")
    code = download_snaps(date_str)
    raw_dir = STORIES_DIR / "not merged" / SNAP_USERNAME / date_str
    snaps = len(list(raw_dir.glob("*.mp4"))) if raw_dir.is_dir() else 0
    log(f"📥 تحمّلو {snaps} سنابات (الكود {code}).")
    return code


# ── التسلسل الرئيسي ────────────────────────────────────────────────────────
def main():
    destination = os.environ.get("SNAP_UPLOAD_DESTINATION", "youtube")
    if destination not in ("youtube", "tiktok", "telegram"):
        raise SystemExit("SNAP_UPLOAD_DESTINATION must be youtube, tiktok or telegram.")
    telegram_only = destination == "telegram"
    # تيليغرام كيما تيك توك: شورتس برك، بلا الفيديو الطويل وبلا توكنات يوتيوب
    tiktok_only = destination in ("tiktok", "telegram")
    if telegram_only:
        from telegram_send import TelegramError, send_shorts, settings as telegram_settings

        try:
            telegram_settings()
        except TelegramError as error:
            raise SystemExit(str(error)) from None
    elif tiktok_only:
        from tiktok_upload import TikTokError, access_token, upload_shorts

        try:
            tiktok_token = access_token()
        except TikTokError as error:
            raise SystemExit(str(error)) from None

    log(f"🚀 بدء بوت {INFLUENCER_NAME} اليومي")
    log(f"   الحساب: {SNAP_USERNAME} | القناة: {CHANNEL_ID}")

    # 0. استرجاع التوكنات + حد خيوط ffmpeg
    if not tiktok_only:
        restore_tokens_bundle()
        ensure_account_config()
    setup_ffmpeg_thread_limit()

    # تاريخ السنابات بتوقيت الجزائر (انظر snap_date_str).
    # نمرّره صراحةً إلى SnapScrap.py (--date) ليطابق مجلّد التحميل مجلّد الدمج،
    # وإلا فعند تجاوز منتصف الليل يختلف تاريخ الحاوية (UTC) عن تاريخ الجزائر.
    date_str = snap_date_str()
    REPORT.date_str = date_str
    log(f"📅 تاريخ السنابات: {date_str}")

    # 1. التحميل (ولا ناخذو اللي تحمّل قبل)
    code = download_snaps(date_str)
    if code == NO_STORY_EXIT:
        log("ℹ️ ما كانش ستوري في هاذ الحساب درك. ما كان والو نديرو.")
        return
    if code == BLOCKED_EXIT:
        log("❌ Snapchat رجّع 403: سدّ سيرفرات GitHub.")
        raise SystemExit(BLOCKED_REASON)
    if code != 0:
        log("❌ فشل التحميل — إيقاف.")
        sys.exit(1)
    raw_dir = STORIES_DIR / "not merged" / SNAP_USERNAME / date_str
    snaps = len(list(raw_dir.glob("*.mp4"))) if raw_dir.is_dir() else 0
    log(f"📥 تحمّلو {snaps} سنابات.")
    if snaps == 0 and os.environ.get("ENGINE_FALLBACK", "1").strip() == "0":
        log("ℹ️ ما كانش ستوري في هاذ الحساب اليوم.")
        return

    if telegram_only and CONTENT_ENGINE:
        log("🧠 المونتاج الذكي مشعول (CONTENT_ENGINE=1).")
        if send_engine_clips(date_str):
            if DELETE_AFTER_UPLOAD:
                cleanup_account(date_str)
            return
        if os.environ.get("ENGINE_FALLBACK", "1").strip() == "0":  # البوت 2: بلا الدمج القديم (بزاف مقاطع)
            raise SystemExit("المونتاج الذكي ما طلّع حتى مقطع.")
        log("⚠️ نرجعو للدمج القديم (كل 7 سنابات) باش النهار ما يروحش.")

    merge_command = [
        sys.executable, str(REPO_ROOT / "merge_videos.py"), SNAP_USERNAME, date_str,
    ]
    if not tiktok_only:
        merge_command.append("--all")
    if not run_cmd(merge_command, "دمج الشورتس" if tiktok_only else "دمج الشورتس والفيديو الطويل"):
        raise SystemExit("فشل الدمج.")

    merged_dir = STORIES_DIR / "merged" / SNAP_USERNAME / date_str
    shorts_files = sorted(
        (path for path in merged_dir.glob("merged_*.mp4") if path.stem[7:].isdigit()),
        key=lambda path: int(path.stem[7:]),
    )
    log(f"🎬 تدمجو في {len(shorts_files)} شورتس.")
    if tiktok_only:
        if not shorts_files:
            log("لا توجد شورتس لإرسالها.")
            return
        for path in shorts_files:
            if not validate_video(path):
                raise SystemExit(f"ملف الشورت غير صالح: {path.name}")
        from upload_log import UploadLog

        sources = make_sources(date_str)
        if telegram_only:
            try:
                send_shorts(shorts_files, log, name=INFLUENCER_NAME, date_str=date_str,
                            upload_log=UploadLog("telegram", sources))
            except TelegramError as error:
                raise SystemExit(str(error)) from None
        else:
            try:
                upload_shorts(shorts_files, log, token=tiktok_token,
                              upload_log=UploadLog("tiktok", sources), date_str=date_str)
            except TikTokError as error:
                raise SystemExit(str(error)) from None
        if DELETE_AFTER_UPLOAD:
            cleanup_account(date_str)
        return

    merged_all = merged_dir / "merged_all.mp4"
    if not merged_all.exists() or not validate_video(merged_all):
        raise SystemExit("الفيديو الطويل المدمج غير موجود أو غير صالح.")
    log(f"تم التحقق من الفيديو الطويل. عدد الشورتس: {len(shorts_files)}.")

    sources = make_sources(date_str)

    # 3أ. رفع الفيديو الطويل (نفس اليوم 23:00)
    long_at, long_dz = compute_publish_at(date_str)
    log(f"⏰ الفيديو الطويل: {long_dz.strftime('%Y-%m-%d %H:%M')} الجزائر ({long_at} UTC)")
    try:
        result_full = youtube_upload_logged(
            "youtube_full", sources, merged_dir, date_str,
            privacy="private", upload_type="full", channel_id=CHANNEL_ID,
            publish_at=long_at, user_id=USER_ID,
            progress_callback=lambda m: log(f"   📤 {m}"),
        )
    except Exception as e:
        log(f"❌ خطأ أثناء رفع الفيديو الطويل: {e}")
        sys.exit(1)
    if not result_full.get("success"):
        log(f"❌ فشل رفع الفيديو الطويل: {result_full.get('error')}")
        sys.exit(1)
    log(f"✅ رُفع الفيديو الطويل ({result_full.get('count', 0)}).")

    # 3ب. رفع الشورتس (اليوم التالي 8:00 صباحاً، كل 15 دقيقة واحد)
    shorts_ok = True
    if shorts_files:
        shorts_at, shorts_dz = compute_shorts_publish_at(date_str)
        last_dz = shorts_dz + timedelta(minutes=(len(shorts_files) - 1) * SHORTS_INTERVAL_MINUTES)
        log(f"⏰ الشورتس: من {shorts_dz.strftime('%Y-%m-%d %H:%M')} إلى {last_dz.strftime('%H:%M')} الجزائر "
            f"(كل {SHORTS_INTERVAL_MINUTES} دقيقة)")
        try:
            result_shorts = youtube_upload_logged(
                "youtube_shorts", sources, merged_dir, date_str,
                privacy="private", upload_type="shorts", channel_id=CHANNEL_ID,
                publish_at=shorts_at, user_id=USER_ID,
                shorts_interval_minutes=SHORTS_INTERVAL_MINUTES,
                progress_callback=lambda m: log(f"   📤 {m}"),
            )
        except Exception as e:
            log(f"❌ خطأ أثناء رفع الشورتس: {e}")
            shorts_ok = False
        else:
            if result_shorts.get("success"):
                log(f"✅ رُفعت الشورتس ({result_shorts.get('shorts', 0)}).")
            else:
                shorts_ok = False
                log(f"⚠️ فشل رفع بعض/كل الشورتس: {result_shorts.get('error')}")
    else:
        log("ℹ️ لا توجد شورتس للرفع.")

    # 4. الحذف — فقط إذا نجح كل شيء (وإلا نحفظ المصادر لإعادة المحاولة)
    if not shorts_ok:
        log("⚠️ لن أحذف المصادر لأن الشورتس لم تُرفع كاملة. الفيديو الطويل رُفع، والشورتس ستُعاد محاولتها لاحقاً (تتخطّى المرفوع).")
        sys.exit(1)
    if DELETE_AFTER_UPLOAD:
        cleanup_account(date_str)
    else:
        log("ℹ️ تخطّي الحذف (DELETE_AFTER_UPLOAD=0)")

    log("🎉 اكتملت العملية بنجاح. إيقاف.")


if __name__ == "__main__":
    if DOWNLOAD_ONLY:  # خطوة التحميل وحدها: بلا تقرير (الخطوة الرئيسية هي اللي تبعثو)
        sys.exit(download_only())
    # في آخر كل تشغيل (نجح ولا طاح) نبعثو تقرير لتيليغرام
    try:
        main()
    except SystemExit as stop:
        failed = stop.code not in (0, None)
        reason = stop.code if isinstance(stop.code, str) else ""
        REPORT.send(ok=not failed, reason=reason)
        raise
    except Exception as error:
        REPORT.send(ok=False, reason=f"خطأ غير متوقع: {error}")
        raise
    else:
        REPORT.send(ok=True)
