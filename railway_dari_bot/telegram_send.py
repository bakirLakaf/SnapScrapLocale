"""يبعث الشورتس المدموجة لتيليغرام، كل مقطع مع كتابة تيك توك واجدة للنسخ."""
import json
import os
import re
import time

import requests

API = "https://api.telegram.org/bot{token}/{method}"
# حد بوتات تيليغرام لرفع الملفات هو 50MB، نخليو هامش صغير
MAX_BYTES = 49 * 1024 * 1024
HASHTAGS = os.environ.get(
    "TELEGRAM_HASHTAGS", "#ضاري_الفلاح #سنابات #Dari #TeamFalcons #fyp")


class TelegramError(RuntimeError):
    pass


def settings():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    missing = [name for name, value in
               (("TELEGRAM_BOT_TOKEN", token), ("TELEGRAM_CHAT_ID", chat_id)) if not value]
    if missing:
        raise TelegramError("إعدادات تيليغرام الناقصة: " + ", ".join(missing))
    return token, chat_id


# الاتصال بتيليغرام ساعات ينقطع لحظة من سيرفرات GitHub: نعاودو بعد شوية بلاصة ما يطيح التشغيل
NETWORK_WAITS = (5, 15, 30, 60)


def _rewind(files):
    """نرجعو الملفات للبداية قبل ما نعاودو نبعثوهم."""
    for handle in (files or {}).values():
        try:
            handle.seek(0)
        except (AttributeError, OSError):
            pass


def call(token, method, *, data=None, files=None):
    """ينادي Telegram API. يعاود كي ينقطع الاتصال (حتى 4 مرات) ولا كي يطلب تيليغرام الانتظار (429)."""
    url = API.format(token=token, method=method)
    network_tries = waits_429 = 0
    while True:
        try:
            response = requests.post(url, data=data, files=files, timeout=(15, 600))
        except requests.RequestException as error:
            if network_tries >= len(NETWORK_WAITS):
                raise TelegramError(
                    f"{method}: تعذّر الاتصال بتيليغرام ({type(error).__name__}) حتى بعد "
                    f"{len(NETWORK_WAITS)} محاولات.") from None
            wait = NETWORK_WAITS[network_tries]
            network_tries += 1
            print(f"⚠️ {method}: الاتصال بتيليغرام انقطع ({type(error).__name__}). نعاودو بعد {wait} ثانية "
                  f"({network_tries}/{len(NETWORK_WAITS)}).", flush=True)
            time.sleep(wait)
            _rewind(files)
            continue
        try:
            body = response.json()
        except ValueError:
            if response.status_code >= 500 and network_tries < len(NETWORK_WAITS):
                time.sleep(NETWORK_WAITS[network_tries])  # تيليغرام راهو طايح لحظة
                network_tries += 1
                _rewind(files)
                continue
            raise TelegramError(f"{method}: رد غير صالح (HTTP {response.status_code}).") from None
        if body.get("ok"):
            return body["result"]
        retry = body.get("parameters", {}).get("retry_after")
        if response.status_code == 429 and retry and waits_429 < 5:
            waits_429 += 1
            time.sleep(int(retry) + 1)
            _rewind(files)
            continue
        if response.status_code == 429:
            raise TelegramError(f"{method}: تيليغرام رفض بزاف المرات (429).")
        raise TelegramError(f"{method}: {body.get('description', 'خطأ غير معروف')}")


def caption(name, date_str, part):
    return f"سنابات {name} | يوم {date_str} | الجزء {part}\n{HASHTAGS}"


def video_caption(path, name, date_str, part):
    """إذا كاين ملف .txt بنفس الاسم (المونتاج الذكي يكتبو) ناخذو الوصف منو، وإلا القالب القديم."""
    sidecar = path.with_suffix(".txt")
    if sidecar.exists():
        text = sidecar.read_text(encoding="utf-8").strip()
        if text:
            return text[:1000]  # حد تيليغرام 1024 حرف
    return caption(name, date_str, part)


def run_url():
    """رابط صفحة التشغيل في GitHub Actions (فيها ملف ZIP تاع المقاطع)."""
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    repo, run_id = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_RUN_ID")
    return f"{server}/{repo}/actions/runs/{run_id}" if repo and run_id else ""


def part_number(path, default):
    match = re.search(r"merged_(\d+)\.mp4$", path.name)
    return int(match.group(1)) if match else default


def button_data(run_id, clip):
    """callback_data تاع الزر. البوت 2 (عدة حسابات) يزيد اسم الحساب: t2:<تشغيل>:<حساب>:<مقطع>."""
    account = os.environ.get("CLIP_ACCOUNT", "").strip()
    return f"t2:{run_id}:{account}:{clip}" if account else f"tt:{run_id}:{clip}"


def youtube_button_data(run_id, clip):
    """callback_data تاع زر «▶️ ابعث ليوتيوب» (فيديو من عندك): y2:<تشغيل>:<مقطع>."""
    return f"y2:{run_id}:{clip}"


def clip_buttons(path, tiktok=True, youtube=False):
    """الأزرار تحت المقطع. بوت Cloudflare يقرا callback_data ويشعل tiktok_send.yml ولا yt2_send.yml.

    مقاطع الليل: زر تيك توك برك (يوتيوب 2 يرفعهم وحدو).
    فيديو من عندك: زوج أزرار، كل زر يبعث للبلاصة تاعو.
    """
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if not run_id or not (tiktok or youtube):
        return None
    row = []
    if tiktok:
        label = "📲 ابعث لتيك توك" if youtube else "📲 ابعثو لتيك توك"
        row.append({"text": label, "callback_data": button_data(run_id, path.name)})
    if youtube:
        row.append({"text": "▶️ ابعث ليوتيوب", "callback_data": youtube_button_data(run_id, path.name)})
    return json.dumps({"inline_keyboard": [row]})


def tiktok_button(path):
    """زر «📲 ابعثو لتيك توك» برك (مقاطع الليل)."""
    return clip_buttons(path, tiktok=True)


def _kind(button):
    """واش من زر هذا: tiktok ولا youtube (من callback_data، وإلا من الكتابة)."""
    data = str(button.get("callback_data", ""))
    if data.startswith(("tt:", "t2:")):
        return "tiktok"
    if data.startswith("y2:"):
        return "youtube"
    text = str(button.get("text", ""))
    if "تيك توك" in text:
        return "tiktok"
    if "يوتيوب" in text:
        return "youtube"
    return None


def other_buttons(path, run_id, clip, own):
    """الزر الصحيح للبلاصة الأخرى (غير own) حسب السجل: ✅ إذا تبعث، وإلا الزر يخدم."""
    from upload_log import UploadLog

    def state(log_name, done_text, button):
        def make():
            try:
                done = UploadLog(log_name, lambda p: []).is_done(path)
            except Exception:
                done = False
            return {"text": done_text, "callback_data": "noop"} if done else button
        return make

    states = {
        "tiktok": state("tiktok_buttons", "✅ وصل لتيك توك",
                        {"text": "📲 ابعث لتيك توك", "callback_data": button_data(run_id, clip)}),
        "youtube": state("youtube2_buttons", "✅ ترفع ليوتيوب 2",
                         {"text": "▶️ ابعث ليوتيوب", "callback_data": youtube_button_data(run_id, clip)}),
    }
    return {kind: make for kind, make in states.items() if kind != own}


def keyboard_with(own_button, others=None):
    """الأزرار تحت الفيديو بعد ما يكمل زر: نبدّلو الزر اللي تضغط برك ونخليو الباقي كيما هوما.

    البوت يبعث TG_KEEP_BUTTONS = الأزرار كيما كانو كي ضغطت، والزر المضغوط {"self": true}.
    بلا بيها (مقاطع الليل، البوت 2): زر واحد برك كيما قبل.

    others = {"tiktok": دالة، "youtube": دالة}: ترجّع الزر الصحيح للبلاصة الأخرى (من السجل).
    الحالة اللي كانت كي ضغطت قديمة (مثلًا ⏳ والآخر كمّل ولا طاح من بعد)، لهذا ما نعاودوش نكتبوها:
    ✅ يبقى ✅، والباقي يولّي ✅ إذا السجل يقول تبعث، وإلا الزر يرجع يخدم.
    """
    try:
        rows = json.loads(os.environ.get("TG_KEEP_BUTTONS", "").strip() or "null")
    except ValueError:
        rows = None
    result, found = [], False
    if isinstance(rows, list):
        for row in rows[:4]:
            if not isinstance(row, list):
                continue
            new_row = []
            for button in row[:4]:
                if isinstance(button, dict) and button.get("self") is True:
                    new_row.append(own_button)
                    found = True
                elif (isinstance(button, dict) and others and _kind(button) in others
                      and not str(button.get("text", "")).startswith("✅")):
                    new_row.append(others[_kind(button)]())
                elif (isinstance(button, dict) and isinstance(button.get("text"), str)
                      and isinstance(button.get("callback_data"), str)
                      and len(button["callback_data"].encode()) <= 64):
                    new_row.append({"text": button["text"][:64], "callback_data": button["callback_data"]})
            if new_row:
                result.append(new_row)
    return result if found else [[own_button]]


def send_shorts(paths, log, *, name, date_str, upload_log=None, mode_note="", tiktok_buttons=False,
                youtube_buttons=False):
    token, chat_id = settings()
    artifact_url = run_url()
    paths = list(paths)
    if upload_log:
        paths = upload_log.pending(paths, log)
    if not paths:
        log("ℹ️ كل المقاطع تبعثو لتيليغرام من قبل. ما كان والو جديد.")
        return 0
    intro = f"📦 سنابات {name} تاع {date_str}: {len(paths)} مقاطع جايين."
    if mode_note == "clips":
        intro += ("\n🎬 مقاطع مركّبة (عنوان + ترجمة). الوصف تاع كل مقطع مكتوب تحتو."
                  "\n⏰ انشرهم بفارق 3 ساعات على الأقل، ماشي كامل في خطرة.")
        if tiktok_buttons and youtube_buttons:
            intro += "\n📲▶️ تحت المقطع زوج أزرار: كل زر يبعثو للبلاصة تاعو (تيك توك ولا يوتيوب 2)."
        elif tiktok_buttons:
            intro += "\n📲 تحت كل مقطع زر يبعثو لصندوق تيك توك. ابعث واحد، انشرو، ومن بعد اللي بعدو."
        elif youtube_buttons:
            intro += "\n▶️ تحت المقطع زر يرفعو ليوتيوب 2."
        if artifact_url:
            intro += f"\n📦 الفيديوهات + ملفات الوصف (.txt) لـ tiktok_uploader في ZIP هنا: {artifact_url}"
    call(token, "sendMessage", data={"chat_id": chat_id, "text": intro})
    too_big = []
    for index, path in enumerate(paths, start=1):
        part = part_number(path, index)
        if path.stat().st_size > MAX_BYTES:
            too_big.append(path.name)
            log(f"⚠️ {path.name} أكبر من 50MB، ما يتبعثش لتيليغرام.")
            continue
        with path.open("rb") as stream:
            call(token, "sendVideo", data={
                "chat_id": chat_id,
                "caption": video_caption(path, name, date_str, part),
                "supports_streaming": "true",
                **({"reply_markup": markup} if (markup := clip_buttons(path, tiktok_buttons, youtube_buttons)) else {}),
            }, files={"video": stream})
        if upload_log:
            upload_log.mark_done(path, date_str)
        log(f"✅ تبعث {path.name} لتيليغرام.")
    if too_big:
        text = "⚠️ هاذو كبار على تيليغرام: " + "، ".join(too_big)
        if artifact_url:
            text += f"\nحمّلهم من هنا (ZIP): {artifact_url}"
        call(token, "sendMessage", data={"chat_id": chat_id, "text": text})
    return len(paths) - len(too_big)
