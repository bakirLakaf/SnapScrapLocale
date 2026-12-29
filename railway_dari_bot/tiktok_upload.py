"""Upload merged shorts to TikTok's inbox using the official API."""
import os
import shutil
import subprocess
import time
from pathlib import Path

import requests

API = "https://open.tiktokapis.com"
CHUNK = 10 * 1024 * 1024
# تيك توك يقبل قطعة وحدة حتى 64 MB: المقاطع تاعنا (تحت 50 MB) يتبعثو كاملين في خطرة
SINGLE_MAX = 64 * 1024 * 1024


class TikTokError(RuntimeError):
    pass


class TikTokLimitError(TikTokError):
    """تيك توك رفض لأن صندوق الوارد فيه بزاف مقاطع ما تنشرتش."""


class TikTokPendingError(TikTokError):
    """المقطع تبعث، بصح تيك توك مازال يعالج فيه (المقاطع الطوال تطوّل). غالباً يوصل وحدو."""


# أقصى عدد مقاطع نبعثوهم في كل تشغيل (تيك توك يحد عدد المقاطع المعلّقة في الصندوق)
MAX_PER_RUN = int(os.environ.get("TIKTOK_MAX_PER_RUN", "4"))


def request(method, url, label, **kwargs):
    try:
        return requests.request(method, url, timeout=(15, 120), **kwargs)
    except requests.RequestException:
        raise TikTokError(f"{label}: تعذّر الاتصال بتيك توك.") from None


def payload(response, label):
    try:
        body = response.json()
    except ValueError:
        raise TikTokError(f"{label}: رد غير صالح (HTTP {response.status_code}).") from None
    error = body.get("error", {})
    code = error.get("code") if isinstance(error, dict) else error
    if code == "spam_risk_too_many_pending_share":
        raise TikTokLimitError(
            f"{label}: صندوق تيك توك عامر بمقاطع ما تنشرتش. انشرها ولا امسحها من التطبيق.")
    if not response.ok or code not in (None, "ok"):
        message = (error.get("message") or "").strip() if isinstance(error, dict) else ""
        log_id = (error.get("log_id") or "").strip() if isinstance(error, dict) else ""
        detail = f" — {message[:200]}" if message else ""
        detail += f" (log_id {log_id})" if log_id else ""
        raise TikTokError(f"{label}: HTTP {response.status_code}, {code or 'unknown'}{detail}.")
    return body


def _token_file():
    """خدمة الحاسوب: توكن التجديد يتحفظ في ملف محلي (TIKTOK_TOKEN_FILE) بلاصة أسرار GitHub."""
    path = os.environ.get("TIKTOK_TOKEN_FILE", "").strip()
    return Path(path) if path else None


def current_refresh_token():
    token_file = _token_file()
    if token_file and token_file.is_file():
        token = token_file.read_text(encoding="utf-8").strip()
        if token:
            return token
    return os.environ.get("TIKTOK_REFRESH_TOKEN", "").strip()


def _save_to_github(token):
    env = dict(os.environ)
    if env.get("TIKTOK_SECRET_WRITER"):
        env["GH_TOKEN"] = env["TIKTOK_SECRET_WRITER"]
    # البوت 2 (حساب تيك توك ثاني) يحفظ في TIKTOK2_REFRESH_TOKEN
    secret_name = os.environ.get("TIKTOK_TOKEN_SECRET", "").strip() or "TIKTOK_REFRESH_TOKEN"
    try:
        result = subprocess.run(
            ["gh", "secret", "set", secret_name, "--repo", env["GITHUB_REPOSITORY"]],
            input=token, text=True, encoding="utf-8", errors="replace",
            capture_output=True, env=env, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired, KeyError):
        raise TikTokError("تعذّر حفظ توكن تيك توك المجدّد في GitHub.") from None
    if result.returncode:
        raise TikTokError("تعذّر حفظ توكن تيك توك المجدّد في GitHub. تحقق من صلاحية Secrets.")


def save_refresh_token(token):
    token_file = _token_file()
    if not token_file:  # GitHub Actions: السر هو المكان الوحيد
        _save_to_github(token)
        return
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(token, encoding="utf-8")
    # نحاولو نحدّثو السر في GitHub زادة باش تشغيل GitHub (الاحتياط) يبقى يخدم
    if os.environ.get("GITHUB_REPOSITORY") and (os.environ.get("TIKTOK_SECRET_WRITER") or shutil.which("gh")):
        try:
            _save_to_github(token)
        except TikTokError as error:
            print(f"⚠️ {error} (التوكن محفوظ في الحاسوب، بصح تشغيل GitHub الاحتياطي يقدر يفشل في تيك توك)")


def access_token():
    names = ["TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET"]
    if not _token_file():
        names += ["TIKTOK_SECRET_WRITER", "GITHUB_REPOSITORY"]
    missing = [name for name in names if not os.environ.get(name)]
    old = current_refresh_token()
    if not old:
        missing.append("TIKTOK_REFRESH_TOKEN")
    if missing:
        raise TikTokError("إعدادات تيك توك الناقصة: " + ", ".join(missing))
    result = payload(request("POST", f"{API}/v2/oauth/token/", "OAuth", data={
        "client_key": os.environ["TIKTOK_CLIENT_KEY"],
        "client_secret": os.environ["TIKTOK_CLIENT_SECRET"],
        "grant_type": "refresh_token",
        "refresh_token": old,
    }), "OAuth")
    if not result.get("access_token"):
        raise TikTokError("تيك توك لم يرجع توكن دخول.")
    new = result.get("refresh_token")
    if new and new != old:
        save_refresh_token(new)
    return result["access_token"]


def post(path, token, body):
    return payload(request("POST", f"{API}{path}", "TikTok API",
                           headers={"Authorization": f"Bearer {token}"},
                           json=body), "TikTok API")["data"]


def chunks(size):
    """(chunk_size، عدد القطع) حسب قواعد تيك توك.

    حتى 64 MB: قطعة وحدة بالحجم كامل (أضمن). أكبر: قطع 10 MB والأخيرة تاخذ الباقي.
    """
    if size <= SINGLE_MAX:
        return size, 1
    return CHUNK, size // CHUNK


def upload_short(path, token):
    size = path.stat().st_size
    if size == 0:
        raise TikTokError(f"{path.name}: ملف فارغ.")
    chunk_size, count = chunks(size)
    try:
        data = post("/v2/post/publish/inbox/video/init/", token, {"source_info": {
            "source": "FILE_UPLOAD", "video_size": size,
            "chunk_size": chunk_size, "total_chunk_count": count,
        }})
    except TikTokLimitError:
        raise
    except TikTokError as error:
        raise TikTokError(f"{error} [الحجم {size / 1e6:.1f} MB، {count} قطعة]") from None
    with path.open("rb") as stream:
        for index in range(count):
            start = index * chunk_size
            length = size - start if index == count - 1 else chunk_size
            response = request("PUT", data["upload_url"], "TikTok upload",
                               data=stream.read(length), headers={
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes {start}-{start + length - 1}/{size}",
            })
            if not response.ok:
                raise TikTokError(f"{path.name}: فشل نقل الفيديو (HTTP {response.status_code}).")
    # المقاطع الطوال (حتى 3 دقايق) تطوّل في المعالجة → نستنّاو حتى 10 دقايق
    for _ in range(120):
        status = post("/v2/post/publish/status/fetch/", token,
                      {"publish_id": data["publish_id"]})["status"]
        if status in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            return
        if status == "FAILED":
            raise TikTokError(f"{path.name}: تيك توك رفض معالجة المقطع.")
        time.sleep(5)
    raise TikTokPendingError(f"{path.name}: تيك توك مازال يعالج المقطع. غالباً يوصل للصندوق بعد شوية، افحص التطبيق قبل ما تعاود.")


def upload_shorts(paths, log, *, token, upload_log=None, date_str=""):
    paths = list(paths)
    if upload_log:
        paths = upload_log.pending(paths, log)
    if not paths:
        log("ℹ️ كل المقاطع تبعثو لتيك توك من قبل. ما كان والو جديد.")
        return 0
    if len(paths) > MAX_PER_RUN:
        log(f"⚠️ {len(paths)} مقاطع، نبعثو {MAX_PER_RUN} برك (حد تيك توك للصندوق).")
        paths = paths[:MAX_PER_RUN]
    sent = 0
    for path in paths:
        try:
            upload_short(path, token)
        except TikTokLimitError as error:
            # ما نطيّحوش التشغيل كامل: نوقفو ونخليو اللي تبعث
            log(f"⚠️ {error} تبعثو {sent} مقاطع، والباقي توقّف.")
            return sent
        except TikTokPendingError as error:
            # تبعث بصح مازال يتعالج → نحسبوه تبعث (باش ما يتعاودش) ونكمّلو للي بعدو
            log(f"⚠️ {error}")
        except TikTokError as error:
            log(f"⚠️ {error} نكمّلو للمقطع اللي بعدو.")
            continue
        sent += 1
        if upload_log:
            upload_log.mark_done(path, date_str)
        log(f"✅ أُرسل {path.name} إلى صندوق تيك توك.")
    return sent
