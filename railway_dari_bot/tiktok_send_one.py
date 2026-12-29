#!/usr/bin/env python3
"""يبعث مقطع واحد لصندوق تيك توك (كي تضغط «📲 ابعثو لتيك توك» تحت المقطع في تيليغرام).

يخدم في tiktok_send.yml:
  1. GitHub يحمّل الـ ZIP (artifact) تاع التشغيل اللي فيه المقطع.
  2. هذا السكربت يلقى المقطع ويبعثو لتيك توك (Inbox API).
  3. يبدّل الزر تحت الفيديو في تيليغرام: ✅ وصل / ❌ طاح.

الاستعمال: python tiktok_send_one.py <مجلد التحميل>
المتغيرات: CLIP_NAME, SOURCE_RUN_ID, TG_MESSAGE_ID + توكنات تيك توك وتيليغرام.
"""
import json
import os
import re
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from telegram_send import (  # noqa: E402
    TelegramError, button_data, call, keyboard_with, other_buttons, settings,
)
from tiktok_upload import (  # noqa: E402
    TikTokError, TikTokLimitError, TikTokPendingError, access_token, upload_short,
)
from upload_log import UploadLog  # noqa: E402


# الزر الآخر (يوتيوب) يترسم من السجل كي نلقاو المقطع (شوف telegram_send.keyboard_with)
OTHERS = None


def tell(text, message_id, button_text):
    """رسالة في تيليغرام (رد على الفيديو) + نبدّلو الزر تحتو."""
    try:
        token, chat_id = settings()
    except TelegramError:
        print(text)
        return
    try:
        if message_id:
            call(token, "editMessageReplyMarkup", data={
                "chat_id": chat_id, "message_id": message_id,
                "reply_markup": json.dumps({"inline_keyboard": keyboard_with(
                    {"text": button_text, "callback_data": "noop"}, OTHERS)}),
            })
    except TelegramError as error:
        print(f"ما قدرناش نبدّلو الزر: {error}")
    data = {"chat_id": chat_id, "text": text}
    if message_id:
        data["reply_to_message_id"] = message_id
        data["allow_sending_without_reply"] = "true"
    try:
        call(token, "sendMessage", data=data)
    except TelegramError as error:
        print(f"ما قدرناش نبعثو لتيليغرام: {error}")


def main():
    download_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "dl")
    clip = os.environ.get("CLIP_NAME", "").strip()
    run_id = os.environ.get("SOURCE_RUN_ID", "").strip()
    message_id = os.environ.get("TG_MESSAGE_ID", "").strip()
    message_id = message_id if message_id.isdigit() else ""
    try:
        return send_clip(download_dir, clip, run_id, message_id)
    except Exception as error:  # ما نخليوش الزر ⏳ للأبد
        traceback.print_exc()
        tell(f"❌ تيك توك: خطأ ما كانش متوقع ({type(error).__name__}: {str(error)[:200]}).\n"
             "عاود اضغط الزر، وإذا دام ابعثلي التفاصيل من صفحة التشغيل.", message_id, "📲 ابعثو لتيك توك (عاود)")
        if re.fullmatch(r"clip_\d{2}\.mp4", clip) and run_id.isdigit():
            _restore_button(message_id, run_id, clip)
        return 1


def send_clip(download_dir, clip, run_id, message_id):

    # نقبلو غير أسماء المقاطع تاعنا (حماية)
    if not re.fullmatch(r"clip_\d{2}\.mp4", clip) or not run_id.isdigit():
        tell(f"❌ طلب غالط: {clip!r} / {run_id!r}", message_id, "❌ طلب غالط")
        return 1

    matches = sorted(download_dir.rglob(clip)) if download_dir.is_dir() else []
    if not matches:
        tell(f"❌ {clip} ما لقيتوش. الـ ZIP تاع GitHub يقعد 7 أيام برك، يقدر يكون راح.",
             message_id, "❌ المقطع ماهوش موجود")
        return 1
    path = matches[0]
    global OTHERS
    OTHERS = other_buttons(path, run_id, clip, own="tiktok")

    upload_log = UploadLog("tiktok_buttons", lambda p: [])  # البصمة = الملف نفسو
    if upload_log.is_done(path):
        tell(f"ℹ️ {clip} تبعث لتيك توك من قبل. شوفو في الصندوق تاع التطبيق.",
             message_id, "✅ تبعث من قبل")
        return 0

    try:
        upload_short(path, access_token())
    except TikTokLimitError as error:
        tell(f"⚠️ {error}\nانشر ولا امسح المسودات اللي في الصندوق، ومن بعد عاود اضغط الزر.",
             message_id, "📲 ابعثو لتيك توك (عاود)")
        _restore_button(message_id, run_id, clip)
        return 1
    except TikTokPendingError as error:
        upload_log.mark_done(path, run_id)
        tell(f"⏳ {error}", message_id, "⏳ تبعث (مازال يتعالج)")
        return 0
    except TikTokError as error:
        tell(f"❌ تيك توك: {error}", message_id, "📲 ابعثو لتيك توك (عاود)")
        _restore_button(message_id, run_id, clip)
        return 1

    upload_log.mark_done(path, run_id)
    tell(f"✅ {clip} وصل لصندوق تيك توك.\nافتح التطبيق ← الصندوق، الصق الوصف وانشر.",
         message_id, "✅ وصل لتيك توك")
    return 0


def _restore_button(message_id, run_id, clip):
    """كي يطيح: نرجّعو الزر يخدم باش تعاود تضغط."""
    if not message_id:
        return
    try:
        token, chat_id = settings()
        call(token, "editMessageReplyMarkup", data={
            "chat_id": chat_id, "message_id": message_id,
            "reply_markup": json.dumps({"inline_keyboard": keyboard_with(
                {"text": "📲 ابعثو لتيك توك (عاود)", "callback_data": button_data(run_id, clip)}, OTHERS)}),
        })
    except TelegramError:
        pass


if __name__ == "__main__":
    sys.exit(main())
