"""فيديو من عندك (تاع ضاري): تبعثو للبوت في تيليغرام ولا تبعث رابطو، ونفس خدمة الليل تتعاود عليه.

workflow: .github/workflows/manual_clip.yml (بوت Cloudflare يشعلو كي تبعث فيديو ولا رابط).

المراحل:
  1. التحميل:
     - فيديو تيليغرام حتى 20 MB: Bot API العادي.
     - فوق 20 MB (حتى 2 GB): Telethon بـ TELEGRAM_API_ID و TELEGRAM_API_HASH (من my.telegram.org).
     - رابط (فيسبوك، يوتيوب، تيك توك، Google Drive...): yt-dlp ببصمة Chrome.
       فيسبوك: روابط المشاركة تتصلح، وإذا yt-dlp طاح نجيبو الفيديو من الصفحة مباشرة.
  2. المونتاج: content_engine.build_single_clip — الفيديو كامل بلا قص + عنوان + ترجمة + بداية قوية.
  3. تيليغرام بزوج أزرار تحت المقطع: «📲 ابعث لتيك توك» و«▶️ ابعث ليوتيوب» (يوتيوب 2). نتا تختار.

المتغيرات: VIDEO_SOURCE (telegram/url)، TG_FILE_ID، TG_FILE_SIZE، TG_MESSAGE_ID، VIDEO_URL، VIDEO_NOTE، FORCE_RESEND.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from html import unescape as html_unescape
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_dari as ad  # noqa: E402  (log، التقرير، السجلات، يوتيوب 2)
import telegram_send  # noqa: E402

BOT_API_LIMIT = 20 * 1024 * 1024
MAX_BYTES = 2000 * 1024 * 1024
log = ad.log


class ManualError(RuntimeError):
    pass


def work_dirs():
    run = os.environ.get("GITHUB_RUN_ID") or time.strftime("%Y%m%d-%H%M%S")
    raw = ad.STORIES_DIR / "manual" / run / "raw"
    out = ad.STORIES_DIR / "merged" / ad.SNAP_USERNAME / f"manual-{run}"
    shutil.rmtree(raw, ignore_errors=True)
    raw.mkdir(parents=True, exist_ok=True)
    return raw, out


# ── التحميل ───────────────────────────────────────────────────────────────
def download_bot_api(file_id, dest):
    token, _ = telegram_send.settings()
    try:
        info = telegram_send.call(token, "getFile", data={"file_id": file_id})
    except telegram_send.TelegramError as error:
        raise ManualError(f"تيليغرام ما خلاناش نحمّلو الفيديو ({error}). عاود ابعثو.") from None
    path = info.get("file_path")
    if not path:
        raise ManualError("تيليغرام ما عطاش رابط الفيديو.")
    import requests

    url = f"https://api.telegram.org/file/bot{token}/{path}"
    with requests.get(url, stream=True, timeout=120) as response:
        if response.status_code != 200:
            raise ManualError(f"تحميل الفيديو من تيليغرام طاح (HTTP {response.status_code}).")
        with open(dest, "wb") as out:
            for chunk in response.iter_content(1024 * 1024):
                out.write(chunk)
    return dest


def download_mtproto(message_id, dest):
    """فيديو فوق 20 MB: البوت يدخل بـ MTProto (Telethon) ويحمّل حتى 2 GB."""
    api_id = os.environ.get("TELEGRAM_API_ID", "").strip()
    api_hash = os.environ.get("TELEGRAM_API_HASH", "").strip()
    if not (api_id.isdigit() and api_hash):
        raise ManualError(
            "الفيديو فوق 20 MB، والبوت ما يقدرش يحمّلو بلا TELEGRAM_API_ID و TELEGRAM_API_HASH "
            "(من my.telegram.org ← API development tools، حطهم في GitHub Secrets). "
            "ولا ابعث رابط الفيديو بلاصتو.")
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    token, _ = telegram_send.settings()

    async def run():
        client = TelegramClient(StringSession(), int(api_id), api_hash)
        await client.start(bot_token=token)
        try:
            # البوتات يقدرو يجيبو رسالة بالرقم تاعها في المحادثات الخاصة بلا ما يحتاجو الشات
            message = await client.get_messages(None, ids=int(message_id))
            if not message or not message.media:
                raise ManualError("ما لقيتش الفيديو في الرسالة (تمسحت؟).")
            last = [0.0]

            def progress(done, total):
                if total and time.time() - last[0] > 15:
                    last[0] = time.time()
                    print(f"   ⬇️ {done / 1e6:.0f}/{total / 1e6:.0f} MB", flush=True)

            await client.download_media(message, file=str(dest), progress_callback=progress)
        finally:
            await client.disconnect()

    asyncio.run(run())
    return dest


FB_HOSTS = ("facebook.com", "fb.watch", "fb.com", "fb.gg")
FB_KEYS = ("browser_native_hd_url", "playable_url_quality_hd", "hd_src",
           "browser_native_sd_url", "playable_url", "sd_src")


def is_facebook(url):
    host = urlparse(url).netloc.lower().split(":")[0]
    return any(host == h or host.endswith("." + h) for h in FB_HOSTS)


def _fb_get(url, **kw):
    """طلب ببصمة Chrome (فيسبوك يسدّ بصمة Python كيما Snapchat)."""
    from curl_cffi import requests as cffi_requests

    return cffi_requests.get(url, impersonate="chrome", timeout=30, allow_redirects=True,
                             headers={"Accept-Language": "ar,en;q=0.8"}, **kw)


def resolve_facebook(url):
    """روابط المشاركة (facebook.com/share/r/…، fb.watch/…) ← الرابط الأصلي (reel/… ولا watch?v=…).

    يرجّع (الرابط، الصفحة) — الصفحة نستعملوها إذا yt-dlp طاح.
    """
    try:
        page = _fb_get(url)
    except Exception as error:
        log(f"⚠️ فيسبوك: ما قدرتش نفتح الرابط ({type(error).__name__}).")
        return url, ""
    final, html = str(page.url), page.text or ""
    nxt = parse_qs(urlparse(final).query).get("next")
    if nxt:  # صفحة الدخول: الرابط الحقيقي في next=
        final = unquote(nxt[0])
    if "/login" in final or "/share/" in final or "fb.watch" in final:
        meta = re.search(r'<meta[^>]+property="og:url"[^>]+content="([^"]+)"', html) \
            or re.search(r'<link[^>]+rel="canonical"[^>]+href="([^"]+)"', html)
        if meta:
            final = html_unescape(meta.group(1))
    if final != url:
        log(f"🔗 فيسبوك: {final[:90]}")
    return final, html


def scrape_facebook(html, raw_dir):
    """إذا yt-dlp طاح: رابط الفيديو المباشر اللي فيسبوك يحطو في الصفحة (hd ولا sd)."""
    for key in FB_KEYS:
        match = re.search(rf'"{key}"\s*:\s*"([^"]+)"', html or "")
        if not match:
            continue
        try:
            video_url = json.loads(f'"{match.group(1)}"')
        except ValueError:
            continue
        dest = raw_dir / "source.mp4"
        response = _fb_get(video_url, stream=True)
        if response.status_code != 200:
            continue
        with open(dest, "wb") as out:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                out.write(chunk)
        if dest.stat().st_size > 100_000:
            log(f"✅ فيسبوك: تحمّل مباشرة ({key.replace('_', ' ')}).")
            return dest
    return None


def download_url(url, raw_dir):
    """يوتيوب، تيك توك، Google Drive... بـ yt-dlp. فيسبوك: نصلحو رابط المشاركة قبل، وإذا طاح نجيبو الفيديو من الصفحة."""
    try:
        import yt_dlp
    except ImportError:
        raise ManualError("yt-dlp ماهوش مثبّت.") from None
    page = ""
    if is_facebook(url):
        url, page = resolve_facebook(url)
    options = {
        "outtmpl": str(raw_dir / "source.%(ext)s"),
        "format": "bv*[height<=1920]+ba/b[height<=1920]/bv*+ba/b",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "max_filesize": MAX_BYTES,
        "quiet": True,
        "no_warnings": True,
        "retries": 3,
    }
    try:
        from yt_dlp.networking.impersonate import ImpersonateTarget

        options["impersonate"] = ImpersonateTarget("chrome")  # بصمة Chrome (curl_cffi)
    except ImportError:
        pass
    info = None
    try:
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=True)
        except Exception as error:
            # curl_cffi ماهوش متوافق مع yt-dlp ← نعاودو بلا بصمة Chrome بلاصة ما نطيحو
            if "impersonate" not in str(error).lower() or "impersonate" not in options:
                raise
            log("⚠️ yt-dlp ما لقاش بصمة Chrome (curl_cffi) — نعاودو بلاها.")
            options.pop("impersonate")
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=True)
    except Exception as error:
        text = str(error)
        if is_facebook(url):
            log(f"⚠️ yt-dlp ما قدرش على فيسبوك ({text[:120]}) — نجرّبو من الصفحة مباشرة.")
            if not page:
                try:
                    page = _fb_get(url).text
                except Exception:
                    page = ""
            direct = scrape_facebook(page, raw_dir)
            if direct:
                return direct, ""
            raise ManualError(
                "فيسبوك ما خلّاناش نحمّلو الفيديو (ساعات يطلب الدخول لسيرفرات GitHub). "
                "الحل: حمّل الفيديو في تيليفونك من فيسبوك وابعثو للبوت كفيديو.") from None
        hint = ""
        if "Sign in" in text or "bot" in text.lower() or "403" in text:
            hint = " (الموقع سدّ سيرفر GitHub. ابعث الفيديو نفسو للبوت بلاصة الرابط.)"
        raise ManualError(f"ما قدرتش نحمّل الرابط: {text[:200]}{hint}") from None
    files = [p for p in raw_dir.glob("source.*") if p.suffix.lower() not in (".part", ".ytdl")]
    if not files:
        raise ManualError("الرابط ما فيهش فيديو.")
    title = (info or {}).get("title") or ""
    return max(files, key=lambda p: p.stat().st_size), title


def to_mp4(src, raw_dir):
    """المونتاج يقرا 1.mp4. ملفات أخرى (mov, mkv, webm) نحوّلوها."""
    dest = raw_dir / "1.mp4"
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    if src.suffix.lower() == ".mp4":
        src.rename(dest)
        return dest
    copy = subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?",
                           "-c", "copy", "-movflags", "+faststart", str(dest)], capture_output=True)
    if copy.returncode != 0:
        encode = subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?",
                                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac",
                                 str(dest)], capture_output=True)
        if encode.returncode != 0:
            raise ManualError("الفيديو ما يتحوّلش لـ mp4: " + encode.stderr.decode(errors="replace")[-200:])
    src.unlink(missing_ok=True)
    return dest


def fetch_video(raw_dir):
    source = os.environ.get("VIDEO_SOURCE", "telegram").strip()
    if source == "url":
        url = os.environ.get("VIDEO_URL", "").strip()
        if not re.match(r"^https?://", url):
            raise ManualError("الرابط غالط.")
        log(f"🔗 نحمّلو الرابط: {url[:80]}")
        path, title = download_url(url, raw_dir)
        return to_mp4(path, raw_dir), title
    file_id = os.environ.get("TG_FILE_ID", "").strip()
    if not file_id:
        raise ManualError("ما كانش فيديو.")
    size = int(os.environ.get("TG_FILE_SIZE") or 0)
    if size > MAX_BYTES:
        raise ManualError("الفيديو فوق 2 GB، تيليغرام ما يخليش البوت يحمّلو.")
    dest = raw_dir / "source.mp4"
    if size and size <= BOT_API_LIMIT:
        download_bot_api(file_id, dest)
    else:
        try:
            download_bot_api(file_id, dest)  # الحجم ساعات ما يجيش: نجرّبو العادي قبل
        except Exception:
            download_mtproto(os.environ.get("TG_MESSAGE_ID", "0"), dest)
    return to_mp4(dest, raw_dir), ""


# ── فيديو تبعث من قبل ──────────────────────────────────────────────────────
ARTIFACT_DAYS = 7  # الـ ZIP تاع كل تشغيل يقعد 7 أيام (manual_clip.yml)


def already_sent(clip_log, keys):
    """نفس الفيديو تعدّل من قبل: نرجّعولك أزرار المقطع القديم (إذا مازال)، وإلا نقولولك كيفاش تعاودو."""
    entry = next((clip_log.entries[k] for k in keys if k in clip_log.entries), {}) if keys else {}
    ref = str(entry.get("ref") or "")
    match = re.fullmatch(r"(\d+):(clip_\d{2}\.mp4)", ref)
    fresh = False
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(entry.get("at", ""))
        fresh = age < timedelta(days=ARTIFACT_DAYS - 0.5)
    except (TypeError, ValueError):
        pass
    again = "باش تعاودو من الأول: اضغط «🔁 عاود المونتاج»."
    rows = []
    if match and fresh:
        run_id, clip = match.groups()
        row = []
        if ad.TIKTOK_UPLOAD:
            row.append({"text": "📲 ابعث لتيك توك", "callback_data": telegram_send.button_data(run_id, clip)})
        if ad.YOUTUBE2_CHANNEL_ID:
            row.append({"text": "▶️ ابعث ليوتيوب", "callback_data": telegram_send.youtube_button_data(run_id, clip)})
        if row:
            rows.append(row)
    has_clip = bool(rows)
    # البوت (Cloudflare) يلقى الفيديو الأصلي في الرسالة اللي نردّو عليها، ويعاود المونتاج
    rows.append([{"text": "🔁 عاود المونتاج", "callback_data": "rf"}])
    buttons = json.dumps({"inline_keyboard": rows})
    if has_clip:
        text = "⏭️ هاذ الفيديو تعدّل من قبل. هاهي الأزرار تاع المقطع اللي تعدّل.\n" + again
    else:
        text = "⏭️ هاذ الفيديو تعدّل وتبعث من قبل (المقطع فوق في الشات).\n" + again
    log(text.splitlines()[0])
    try:
        token, chat_id = telegram_send.settings()
        data = {"chat_id": chat_id, "text": text}
        message_id = os.environ.get("TG_MESSAGE_ID", "").strip()
        if message_id.isdigit():
            data.update(reply_to_message_id=message_id, allow_sending_without_reply="true")
        if buttons:
            data["reply_markup"] = buttons
        telegram_send.call(token, "sendMessage", data=data)
    except telegram_send.TelegramError as error:
        log(f"⚠️ ما قدرتش نبعث الأزرار: {error}")


# ── التسلسل ───────────────────────────────────────────────────────────────
def main():
    ad.REPORT.date_str = ad.snap_date_str()
    date_str = ad.REPORT.date_str
    telegram_send.settings()  # يطيح بكري إذا ما كانش توكن
    note = " ".join(os.environ.get("VIDEO_NOTE", "").split())[:300]
    raw_dir, out_dir = work_dirs()

    started = time.time()
    try:
        video, link_title = fetch_video(raw_dir)
    except ManualError as error:
        raise SystemExit(str(error)) from None
    size_mb = video.stat().st_size / 1e6
    log(f"📥 الفيديو وصل ({size_mb:.0f} MB في {time.time() - started:.0f} ثانية).")
    if link_title and not note:
        note = link_title[:200]

    from content_engine import build_single_clip

    # تيك توك ويوتيوب 2 بالأزرار تحت المقطع (نتا تختار)، ماشي وحدهم كيما مقاطع الليل
    clip_log = ad.moment_log("telegram_clips")

    def is_sent(keys):
        return clip_log.keys_done(keys)

    result = build_single_clip(raw_dir, out_dir, date_str, log=log, note=note,
                               is_sent=None if ad.FORCE_RESEND else is_sent)
    if not result.clips:
        if result.skipped:
            already_sent(clip_log, result.skipped_keys)
            return
        raise SystemExit("المونتاج ما خرّجش مقطع من الفيديو.")
    for clip in result.clips:
        clip_log.keys[clip.video.name] = clip.keys
    telegram_send.send_shorts([c.video for c in result.clips], log, name=ad.INFLUENCER_NAME,
                              date_str=date_str, upload_log=None if ad.FORCE_RESEND else clip_log,
                              mode_note="clips", tiktok_buttons=ad.TIKTOK_UPLOAD,
                              youtube_buttons=bool(ad.YOUTUBE2_CHANNEL_ID))
    # نحفظو وين راهو المقطع (التشغيل + الاسم): إذا عاودت بعثت نفس الفيديو، نرجّعولك أزرارو
    run_id = os.environ.get("GITHUB_RUN_ID", "").strip()
    for clip in result.clips:
        if ad.FORCE_RESEND or clip_log.keys_done(clip.keys):
            clip_log.mark_done(clip.video, date_str, ref=f"{run_id}:{clip.video.name}" if run_id else "")
    if not ad.YOUTUBE2_CHANNEL_ID:
        log("ℹ️ زر يوتيوب ما يبانش حتى تربط القناة 2 (/youtube2 في البوت).")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as stop:
        failed = stop.code not in (0, None)
        ad.REPORT.send(ok=not failed, reason=stop.code if isinstance(stop.code, str) else "")
        raise
    except Exception as error:
        ad.REPORT.send(ok=False, reason=f"خطأ غير متوقع: {type(error).__name__}: {error}")
        raise
    else:
        ad.REPORT.send(ok=True)
