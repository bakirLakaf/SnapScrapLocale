"""تقرير تيليغرام: في آخر كل تشغيل البوت يبعثلك واش دار بالتفصيل.

يخدم مع يوتيوب، تيك توك وتيليغرام. إذا ما كانش TELEGRAM_BOT_TOKEN و TELEGRAM_CHAT_ID
البوت يكمّل عادي بلا تقرير (التقرير اختياري وما يطيّحش التشغيل أبدًا).
"""
import os
import time

# الأسطر اللي تبدا بهاذو تدخل للتقرير وحدها من log()
REPORT_PREFIXES = ("✅", "⏭️", "⚠️", "❌", "⏰", "ℹ️", "📥", "🎬", "🔗")
MAX_CHARS = 3900  # حد رسالة تيليغرام 4096

DESTINATION_NAMES = {
    "youtube": "يوتيوب",
    "tiktok": "تيك توك",
    "telegram": "تيليغرام",
    "manual": "🎞️ فيديو من عندك",
}


class Report:
    def __init__(self):
        self.lines = []
        self.started = time.time()
        self.destination = os.environ.get("SNAP_UPLOAD_DESTINATION", "youtube")
        self.date_str = ""

    def capture(self, message):
        """تتنادى من log(): تحفظ الأسطر المهمة برك."""
        if message.lstrip().startswith(REPORT_PREFIXES):
            self.lines.append(message.strip())

    def add(self, message):
        self.lines.append(message.strip())

    def text(self, ok, reason=""):
        minutes = int((time.time() - self.started) // 60)
        name = DESTINATION_NAMES.get(self.destination, self.destination)
        status = "✅ كمل بنجاح" if ok else "❌ طاح"
        title = os.environ.get("REPORT_TITLE", "").strip() or "بوت ضاري الفلاح"
        where = "☁️ GitHub" if os.environ.get("GITHUB_ACTIONS") == "true" else "💻 الحاسوب"
        head = [f"🤖 {title} — {name} ({where})", f"📅 {self.date_str or '—'} | ⏱️ {minutes} دقيقة", status]
        if reason:
            head.append(f"السبب: {reason}")
        body = self.lines or ["(ما كان حتى حدث مهم)"]
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
        repo, run_id = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_RUN_ID")
        tail = [f"🔎 التفاصيل: {server}/{repo}/actions/runs/{run_id}"] if repo and run_id else []
        text = "\n".join(head + [""] + body + [""] + tail)
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS] + "\n… (التقرير طويل، كمّل في صفحة التشغيل)"
        return text

    def send(self, ok, reason=""):
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if not token or not chat_id:
            print("ℹ️ ما كانش إعدادات تيليغرام، التقرير ما تبعثش.", flush=True)
            return
        try:
            from telegram_send import call

            call(token, "sendMessage", data={
                "chat_id": chat_id,
                "text": self.text(ok, reason),
                "disable_web_page_preview": "true",
            })
        except Exception as error:  # التقرير ما يطيّحش البوت أبدًا
            print(f"⚠️ تعذّر إرسال التقرير لتيليغرام: {error}", flush=True)


REPORT = Report()
