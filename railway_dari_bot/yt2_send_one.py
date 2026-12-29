#!/usr/bin/env python3
"""يرفع مقطع واحد لقناة يوتيوب 2 (كي تضغط «▶️ ابعث ليوتيوب» تحت فيديو من عندك في تيليغرام).

يخدم في yt2_send.yml:
  1. GitHub يحمّل الـ ZIP (artifact) تاع التشغيل اللي صنع المقطع.
  2. هذا السكربت يزيد اللوغو ويرفع المقطع مبرمج في أقرب وقت فارغ (youtube_clips.py).
  3. يبدّل الزر تحت الفيديو في تيليغرام: ✅ ترفع / ❌ طاح (زر تيك توك يبقى كيما هو).

الاستعمال: python yt2_send_one.py <مجلد التحميل>
المتغيرات: CLIP_NAME, SOURCE_RUN_ID, TG_MESSAGE_ID, TG_KEEP_BUTTONS + توكنات يوتيوب وتيليغرام.
"""
import json
import os
import re
import sys
import traceback
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("SNAP_UPLOAD_DESTINATION", "manual")  # أقرب وقت فارغ من درك

import auto_dari as ad  # noqa: E402  (فك التوكنات + log)
import youtube_clips  # noqa: E402
from telegram_send import (  # noqa: E402
    TelegramError, call, keyboard_with, other_buttons, settings, youtube_button_data,
)
from upload_log import UploadLog  # noqa: E402


class Lines:
    """يجمع أسطر التقرير تاع upload_clips (العنوان والرابط)."""

    def __init__(self):
        self.lines = []

    def add(self, line):
        self.lines.append(str(line))


# الزر الآخر (تيك توك) يترسم من السجل كي نلقاو المقطع (شوف telegram_send.keyboard_with)
OTHERS = None


def tell(text, message_id, button):
    """رد على الفيديو في تيليغرام + نبدّلو زر يوتيوب برك."""
    print(text, flush=True)
    try:
        token, chat_id = settings()
    except TelegramError:
        return
    if message_id:
        try:
            call(token, "editMessageReplyMarkup", data={
                "chat_id": chat_id, "message_id": message_id,
                "reply_markup": json.dumps({"inline_keyboard": keyboard_with(button, OTHERS)}),
            })
        except TelegramError as error:
            print(f"ما قدرناش نبدّلو الزر: {error}")
    data = {"chat_id": chat_id, "text": text, "disable_web_page_preview": "true"}
    if message_id:
        data["reply_to_message_id"] = message_id
        data["allow_sending_without_reply"] = "true"
    try:
        call(token, "sendMessage", data=data)
    except TelegramError as error:
        print(f"ما قدرناش نبعثو لتيليغرام: {error}")


def clip_title(path):
    """العنوان من clips.json (نفس المجلد)، وإلا السطر الأول من clip_NN.txt."""
    try:
        for item in json.loads((path.parent / "clips.json").read_text(encoding="utf-8")):
            if item.get("file") == path.name and item.get("title"):
                return item["title"]
    except (OSError, ValueError, AttributeError):
        pass
    return ""


def main():
    download_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "dl")
    clip = os.environ.get("CLIP_NAME", "").strip()
    run_id = os.environ.get("SOURCE_RUN_ID", "").strip()
    message_id = os.environ.get("TG_MESSAGE_ID", "").strip()
    message_id = message_id if message_id.isdigit() else ""
    retry = {"text": "▶️ ابعث ليوتيوب (عاود)", "callback_data": youtube_button_data(run_id, clip)}
    try:
        return send_clip(download_dir, clip, run_id, message_id, retry)
    except Exception as error:  # ما نخليوش الزر ⏳ للأبد
        traceback.print_exc()
        tell(f"❌ يوتيوب 2: خطأ ما كانش متوقع ({type(error).__name__}: {str(error)[:200]}).\n"
             "عاود اضغط الزر، وإذا دام ابعثلي التفاصيل من صفحة التشغيل.", message_id, retry)
        return 1


def send_clip(download_dir, clip, run_id, message_id, retry):
    # نقبلو غير أسماء المقاطع تاعنا (حماية)
    if not re.fullmatch(r"clip_\d{2}\.mp4", clip) or not run_id.isdigit():
        tell(f"❌ طلب غالط: {clip!r} / {run_id!r}", message_id, {"text": "❌ طلب غالط", "callback_data": "noop"})
        return 1
    if not youtube_clips.channel_id():
        tell("❌ قناة يوتيوب 2 ماهيش مربوطة. اكتب /youtube2 في البوت واربطها، ومن بعد عاود اضغط الزر.",
             message_id, retry)
        return 1

    matches = sorted(download_dir.rglob(clip)) if download_dir.is_dir() else []
    if not matches:
        tell(f"❌ {clip} ما لقيتوش. الـ ZIP تاع GitHub يقعد 7 أيام برك، يقدر يكون راح.",
             message_id, {"text": "❌ المقطع ماهوش موجود", "callback_data": "noop"})
        return 1
    path = matches[0]
    global OTHERS
    OTHERS = other_buttons(path, run_id, clip, own="youtube")

    upload_log = UploadLog("youtube2_buttons", lambda p: [])  # البصمة = الملف نفسو
    if upload_log.is_done(path):
        tell(f"ℹ️ {clip} ترفع ليوتيوب 2 من قبل. شوفو في YouTube Studio ← Content.",
             message_id, {"text": "✅ ترفع من قبل", "callback_data": "noop"})
        return 0

    if os.environ.get("TOKENS_BUNDLE", "").strip():
        ad.restore_tokens_bundle()
    ad.restore_yt2_tokens()

    logs, lines = [], Lines()

    def log(message):
        logs.append(str(message))
        print(message, flush=True)

    item = SimpleNamespace(video=path, caption_file=path.with_suffix(".txt"), title=clip_title(path), keys=[])
    try:
        sent = youtube_clips.upload_clips([item], ad.snap_date_str(), log, upload_log=None, report=lines)
    except Exception as error:  # ما نخليوش الزر ⏳ للأبد
        sent = 0
        logs.append(f"⚠️ {type(error).__name__}: {error}")
    if sent:
        upload_log.mark_done(path, run_id)
        when = next((m.group(1) for l in lines.lines if (m := re.search(r"\((\d\d-\d\d \d\d:\d\d)\)", l))), "")
        tell("✅ ترفع ليوتيوب 2 ومبرمج.\n" + "\n".join(lines.lines),
             message_id, {"text": f"✅ يوتيوب 2 {when}".strip(), "callback_data": "noop"})
        return 0
    problems = [l for l in logs if l.startswith(("⚠️", "❌", "⏳"))] or logs[-1:] or ["ما ترفعش."]
    problems = [re.sub(r"^(يوتيوب 2:\s*)", "", re.sub(r"^\W+", "", l)) for l in problems[-3:]]
    tell("❌ يوتيوب 2: " + "\n".join(problems), message_id, retry)
    return 1


if __name__ == "__main__":
    sys.exit(main())
