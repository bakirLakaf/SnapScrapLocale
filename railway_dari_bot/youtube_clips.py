"""قناة يوتيوب الثانية: المقاطع المعدّلة (clip_*.mp4، نفسهم تاع تيك توك) تترفع Shorts مبرمجين.

- القناة: YOUTUBE2_CHANNEL_ID (GitHub Variable). فارغ = ما نرفعوش.
- التوكنات: نفس TOKENS_BUNDLE. القناة الثانية تتربط بـ connect_youtube.py (CHANNEL_ID=قناة 2)
  وتوكناتها تتسمّى token_<N>_<القناة>.json، يعني تتخلط مع توكنات القناة الأولى بلا مشكل.
- الأوقات: YT2_PUBLISH_HOURS (بتوقيت الجزائر، الافتراضي 10,13,16,19,22). مقاطع الليل من النهار اللي
  بعد يوم السنابات، وفيديو من عندك من درك. قبل البرمجة نشوفو الفيديوهات المبرمجة في القناة:
  وقت محجوز يتفات للوقت اللي بعدو (ما يكونوش زوج مقاطع في نفس الساعة).
- الحصة: كل توكن = مشروع Google = حصة يومية. كي توكن يكمّل حصتو نروحو للي بعدو.
- اللوغو: قبل الرفع نحرقو لوغو القناة (assets/yt2_logo.png) فوق على اليسار، في نسخة يوتيوب برك.
  تيليغرام وتيك توك يبقاو بلا لوغو. YT2_LOGO=off يحبسو، ولا مسار صورة PNG أخرى. YT2_LOGO_SIZE = العرض بالبيكسل.
- العنوان: «العنوان #Shorts #الشخص #الموقف» (زوج هاشتاقات من المقطع، إذا يدخلو في 100 حرف).
- الوصف: الكلام تاع المقطع + سطر الاشتراك (YT2_SUBSCRIBE، off يحبسو) + الهاشتاقات بلا تاع تيك توك
  (#fyp...) وبلا معاودة، مع هاشتاق القناة (YT2_HASHTAG، الافتراضي #سنابات_وناسة).
"""
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ALGERIA_TZ = timezone(timedelta(hours=1))
DEFAULT_HOURS = "10,13,16,19,22"
CATEGORY = os.environ.get("YT2_CATEGORY_ID", "24")  # 24 = Entertainment
MIN_LEAD = timedelta(minutes=20)  # يوتيوب يحب publishAt في المستقبل (الرفع ياخذ شوية وقت)


LOGO_DEFAULT = Path(__file__).resolve().parent / "assets" / "yt2_logo.png"
LOGO_SIZE = 104  # بيكسل في فيديو عرضو 1080


class YouTube2Error(RuntimeError):
    pass


def logo_path():
    value = os.environ.get("YT2_LOGO", "").strip()
    if value.lower() in ("0", "off", "no", "false"):
        return None
    path = Path(value) if value else LOGO_DEFAULT
    return path if path.is_file() else None


def _logo_size(width):
    try:
        size = int(os.environ.get("YT2_LOGO_SIZE", "") or LOGO_SIZE * width / 1080)
    except ValueError:
        size = LOGO_SIZE
    return max(40, min(size, width // 3)) // 2 * 2


def add_logo(video, work_dir, log=print):
    """يحرق اللوغو فوق على اليسار (تحت الشريط تاع يوتيوب، فوق العنوان). يرجّع مسار النسخة الجديدة.

    إذا ما خدمش (FFmpeg طاح، ولا ما كانش لوغو) يرجّع الفيديو الأصلي: الرفع يكمّل بلا لوغو.
    """
    video = Path(video)
    logo = logo_path()
    if not logo:
        return video
    from content_engine import config
    from content_engine.snaps import ffmpeg_bin

    size = _logo_size(config.WIDTH)
    x, y = round(config.WIDTH * 0.037), round(config.HEIGHT * 0.073)  # 40, 140 في 1080×1920
    out = Path(work_dir) / video.name
    cmd = [
        ffmpeg_bin(), "-y", "-v", "error", "-i", str(video), "-i", str(logo),
        "-filter_complex",
        f"[1:v]scale={size}:{size}:flags=lanczos,format=rgba[lg];"
        f"[0:v][lg]overlay={x}:{y}:format=auto,format=yuv420p[v]",
        "-map", "[v]", "-map", "0:a?",
        "-c:v", "libx264", "-preset", config.VIDEO_PRESET, "-crf", str(config.VIDEO_CRF),
        "-threads", str(config.FFMPEG_THREADS),
        "-c:a", "copy", "-movflags", "+faststart", str(out),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=900)
    except (OSError, subprocess.TimeoutExpired) as error:
        log(f"⚠️ يوتيوب 2: اللوغو ما تزادش في {video.name} ({error}) — نرفعوه بلا لوغو.")
        return video
    if result.returncode != 0 or not out.is_file():
        log(f"⚠️ يوتيوب 2: اللوغو ما تزادش في {video.name}: {result.stderr.strip()[-200:]} — نرفعوه بلا لوغو.")
        return video
    return out


def channel_id():
    return os.environ.get("YOUTUBE2_CHANNEL_ID", "").strip()


def publish_hours():
    hours = []
    for part in os.environ.get("YT2_PUBLISH_HOURS", DEFAULT_HOURS).split(","):
        part = part.strip()
        if not part:
            continue
        hour, _, minute = part.partition(":")
        try:
            h, m = int(hour), int(minute or 0)
        except ValueError:
            continue
        if 0 <= h < 24 and 0 <= m < 60:
            hours.append((h, m))
    return sorted(set(hours)) or [(10, 0), (13, 0), (16, 0), (19, 0), (22, 0)]


def _minute(moment):
    return moment.astimezone(timezone.utc).replace(second=0, microsecond=0)


def schedule(date_str, count, now=None, taken=(), from_now=False):
    """أوقات النشر (بتوقيت الجزائر) لـ count مقاطع، كل واحد في وقت فارغ.

    - مقاطع الليل: من النهار اللي بعد يوم السنابات.
    - فيديو من عندك (from_now): من درك، باش يتنشر في أقرب وقت فارغ.
    - taken: أوقات فيها فيديو مبرمج من قبل في القناة: ما نحطوش فيها مقطع ثاني.
    """
    now = now or datetime.now(ALGERIA_TZ)
    if from_now:
        day = now.astimezone(ALGERIA_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        day = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=ALGERIA_TZ) + timedelta(days=1)
    busy = {_minute(t) for t in taken}
    slots = []
    for extra_day in range(0, 60):
        for hour, minute in publish_hours():
            moment = day + timedelta(days=extra_day, hours=hour, minutes=minute)
            if moment >= now + MIN_LEAD and _minute(moment) not in busy:
                slots.append(moment)
                if len(slots) == count:
                    return slots
    return slots


def taken_slots(youtube, channel, log=print):
    """أوقات النشر المحجوزة: الفيديوهات المبرمجة (publishAt) في آخر 50 رفع. تكلّف 2 وحدات من الحصة."""
    try:
        items = youtube.playlistItems().list(
            part="contentDetails", playlistId="UU" + channel[2:], maxResults=50).execute().get("items", [])
        ids = [item["contentDetails"]["videoId"] for item in items
               if (item.get("contentDetails") or {}).get("videoId")]
        if not ids:
            return []
        videos = youtube.videos().list(part="status", id=",".join(ids)).execute().get("items", [])
    except Exception as error:
        if "playlistnotfound" not in str(error).lower():  # قناة جديدة بلا فيديوهات = عادي
            log(f"⚠️ يوتيوب 2: ما قدرتش نشوف الأوقات المبرمجة ({str(error)[:120]}) — نبرمجو بلا بيهم.")
        return []
    taken = []
    for video in videos:
        at = (video.get("status") or {}).get("publishAt")
        if at:
            try:
                taken.append(datetime.fromisoformat(at.replace("Z", "+00:00")))
            except ValueError:
                pass
    return taken


def read_caption(clip):
    """من clip_NN.txt: السطر الأول عنوان، الأخير هاشتاغات، والوسط وصف."""
    try:
        lines = [l.strip() for l in Path(clip.caption_file).read_text(encoding="utf-8").splitlines() if l.strip()]
    except OSError:
        lines = []
    title = (clip.title or (lines[0] if lines else "")).strip()
    hashtags = lines[-1] if lines and lines[-1].startswith("#") else ""
    body = [l for l in lines if l not in (title, hashtags)]
    return title, "\n".join(body), hashtags


# هاشتاقات تيك توك/إنستا: ما يفيدو والو في يوتيوب
TIKTOK_ONLY = {"#fyp", "#foryou", "#foryoupage", "#for_your_page", "#fy", "#fypシ", "#viral",
               "#explore", "#اكسبلور", "#اكسبلورر", "#لايك", "#متابعة"}
# عامين بزاف للعنوان: يبقاو في الوصف برك
GENERIC = {"#shorts", "#short", "#سنابات", "#السعودية", "#snapchat", "#سناب", "#ضحك", "#مضحك"}
TITLE_TAGS = 2
TITLE_MAX = 100


def channel_hashtag():
    value = os.environ.get("YT2_HASHTAG", "#سنابات_وناسة").strip()
    return clean_hashtag(value) if value and value.lower() != "off" else ""


def subscribe_line():
    value = os.environ.get("YT2_SUBSCRIBE", "").strip()
    if value.lower() == "off":
        return ""
    return value or "🔔 اشترك في سنابات وناسة وفعّل الجرس باش يوصلك كل جديد 😂"


def clean_hashtag(word):
    """«#مقلب الشطة» ولا «مقلب» → «#مقلب_الشطة» / «#مقلب». يوتيوب ما يقبلش الفراغ ولا الرموز في الهاشتاق."""
    word = word.strip().lstrip("#").strip()
    word = "_".join(word.split())
    word = "".join(ch for ch in word if ch.isalnum() or ch == "_").strip("_")
    return f"#{word}" if word else ""


def split_hashtags(line):
    """سطر الهاشتاقات → قائمة نظيفة بلا معاودة (حتى بالحروف الكبار/الصغار) وبلا تاع تيك توك."""
    seen, out = set(), []
    for word in line.split():
        tag = clean_hashtag(word) if word.startswith("#") else ""
        key = tag.lower()
        if tag and key not in seen and key not in TIKTOK_ONLY:
            seen.add(key)
            out.append(tag)
    return out


def title_with_tags(title, tags):
    """«العنوان #Shorts #الشخص #الموقف»: نزيدو قد ما يدخل في 100 حرف."""
    # لولا الخاصين (الشخص، الموقف)، وإذا ما كفاوش نكمّلو بالعامين (#سنابات...)
    special = [t for t in tags if t.lower() not in GENERIC]
    general = [t for t in tags if t.lower() in GENERIC and t.lower() not in ("#shorts", "#short")]
    picked = special + general
    full = title
    added = 0
    if len(f"{full} #Shorts") > TITLE_MAX:
        return full[:TITLE_MAX].strip()   # العنوان طويل: يوتيوب يعرف الـ Short من الطول والشكل
    full = f"{full} #Shorts"
    for extra in picked:
        if added == TITLE_TAGS:
            break
        if len(f"{full} {extra}") <= TITLE_MAX:
            full = f"{full} {extra}"
            added += 1
    return full[:TITLE_MAX].strip()


def build_body(clip, publish_at):
    title, text, hashtags = read_caption(clip)
    tags = split_hashtags(hashtags)
    brand = channel_hashtag()
    description_tags = [t for t in tags if t.lower() != "#shorts"]
    if brand and brand.lower() not in {t.lower() for t in description_tags}:
        description_tags.append(brand)
    description_tags.append("#Shorts")
    description = "\n\n".join(p for p in (text, subscribe_line(), " ".join(description_tags)) if p)
    keywords = [t.lstrip("#").replace("_", " ") for t in description_tags if t.lower() != "#shorts"]
    return {
        "snippet": {
            "title": title_with_tags(title, tags),
            "description": description[:4900],
            "tags": list(dict.fromkeys(keywords))[:15],
            "categoryId": CATEGORY,
            "defaultLanguage": "ar",
            "defaultAudioLanguage": "ar",
        },
        "status": {
            "privacyStatus": "private",  # شرط يوتيوب باش publishAt يخدم
            "publishAt": publish_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "selfDeclaredMadeForKids": False,
        },
    }


def _tokens(channel):
    from webapp.youtube_service import _get_all_tokens_for_channel, get_user_id, is_token_usable

    user_id = get_user_id()
    return [t for t in _get_all_tokens_for_channel(channel, user_id)
            if t.exists() and is_token_usable(t, user_id)]


def _upload_one(youtube, path, body):
    from googleapiclient.http import MediaFileUpload

    media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()
    return response["id"]


def upload_clips(clips, date_str, log, upload_log=None, report=None):
    """يرفع المقاطع اللي ما ترفعوش. يرجّع عدد اللي ترفعو. ما يطيّحش التشغيل."""
    channel = channel_id()
    if not channel:
        return 0

    pending = [c for c in clips if not (upload_log and upload_log.keys_done(c.keys))]
    if not pending:
        log("ℹ️ يوتيوب 2: كل المقاطع ترفعو من قبل.")
        return 0
    tokens = _tokens(channel)
    if not tokens:
        log(f"⚠️ يوتيوب 2: ما كانش توكن للقناة {channel}. اربطها بـ /youtube2 في البوت.")
        return 0

    work_dir = tempfile.mkdtemp(prefix="yt2_logo_")
    try:
        return _upload_pending(pending, tokens, channel, date_str, log, upload_log, report, work_dir)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _connect(tokens, index, channel, log):
    """أول توكن يخدم من index. يرجّع (youtube، index) ولا (None، len)."""
    from webapp.youtube_service import get_youtube_service

    while index < len(tokens):
        youtube, error = get_youtube_service(channel_id=channel, token_path_override=tokens[index])
        if not error:
            return youtube, index
        log(f"⚠️ يوتيوب 2: {tokens[index].name}: {error[:160]}")
        index += 1
    return None, index


def _upload_pending(pending, tokens, channel, date_str, log, upload_log, report, work_dir):
    from webapp.youtube_service import get_user_id, update_token_status

    user_id = get_user_id()
    youtube, index = _connect(tokens, 0, channel, log)
    if youtube is None:
        log("⚠️ يوتيوب 2: حتى توكن ما خدم. عاود اربط القناة بـ /youtube2 في البوت.")
        return 0
    # فيديو من عندك: أقرب وقت فارغ من درك. مقاطع الليل: من غدوة تاع يوم السنابات.
    from_now = os.environ.get("SNAP_UPLOAD_DESTINATION", "").strip() == "manual"
    slots = schedule(date_str, len(pending), taken=taken_slots(youtube, channel, log), from_now=from_now)
    uploaded = 0
    for clip, publish_at in zip(pending, slots):
        body = build_body(clip, publish_at)
        path = add_logo(clip.video, work_dir, log)
        while True:
            if youtube is None:
                youtube, index = _connect(tokens, index, channel, log)
                if youtube is None:
                    log("⚠️ يوتيوب 2: كل التوكنات كمّلو الحصة ولا خسرو. نكمّلو غدوة.")
                    return uploaded
            try:
                video_id = _upload_one(youtube, path, body)
            except Exception as error:  # الحصة ولا توكن ميت → التوكن اللي بعدو
                text = str(error).lower()
                if "quotaexceeded" in text or "uploadlimitexceeded" in text:
                    update_token_status(tokens[index], "cooldown", user_id=user_id, cooldown_hours=24)
                    log(f"⏳ يوتيوب 2: {tokens[index].name} كمّل الحصة، نجرّبو اللي بعدو.")
                elif "invalid_grant" in text or "deleted_client" in text:
                    update_token_status(tokens[index], "invalid", user_id=user_id)
                    log(f"⚠️ يوتيوب 2: {tokens[index].name} ما بقاش صالح.")
                else:
                    log(f"⚠️ يوتيوب 2: {clip.video.name} ما ترفعش: {str(error)[:200]}")
                    break  # مشكل في المقطع ماشي في التوكن: نفوتو للمقطع الجاي
                youtube, index = None, index + 1
                continue
            uploaded += 1
            when = publish_at.strftime("%m-%d %H:%M")
            log(f"✅ يوتيوب 2: {clip.video.name} → https://youtu.be/{video_id} (⏰ {when})")
            if upload_log:
                upload_log.mark_done(clip.video, date_str, ref=video_id)
            if report:
                report.add(f"✅ يوتيوب 2 ({when}): {body['snippet']['title']}")
                report.add(f"🔗 https://youtu.be/{video_id}")
            break
        if path != Path(clip.video):
            path.unlink(missing_ok=True)  # نسخة اللوغو ما نحتاجوهاش من بعد
    return uploaded
