"""Upload merged shorts to TikTok's inbox using the official API."""
import os
import subprocess
import time

import requests

API = "https://open.tiktokapis.com"
CHUNK = 10 * 1024 * 1024


class TikTokError(RuntimeError):
    pass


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
    if not response.ok or code not in (None, "ok"):
        raise TikTokError(f"{label}: HTTP {response.status_code}, {code or 'unknown'}.")
    return body


def save_refresh_token(token):
    env = dict(os.environ)
    env["GH_TOKEN"] = env["TIKTOK_SECRET_WRITER"]
    try:
        result = subprocess.run(
            ["gh", "secret", "set", "TIKTOK_REFRESH_TOKEN", "--repo", env["GITHUB_REPOSITORY"]],
            input=token, text=True, capture_output=True, env=env, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise TikTokError("تعذّر حفظ توكن تيك توك المجدّد في GitHub.") from None
    if result.returncode:
        raise TikTokError("تعذّر حفظ توكن تيك توك المجدّد في GitHub. تحقق من صلاحية Secrets.")


def access_token():
    names = ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REFRESH_TOKEN",
             "TIKTOK_SECRET_WRITER", "GITHUB_REPOSITORY")
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise TikTokError("إعدادات تيك توك الناقصة: " + ", ".join(missing))
    old = os.environ["TIKTOK_REFRESH_TOKEN"]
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


def upload_short(path, token):
    size = path.stat().st_size
    if size == 0:
        raise TikTokError(f"{path.name}: ملف فارغ.")
    chunk_size = min(size, CHUNK)
    count = size // chunk_size
    data = post("/v2/post/publish/inbox/video/init/", token, {"source_info": {
        "source": "FILE_UPLOAD", "video_size": size,
        "chunk_size": chunk_size, "total_chunk_count": count,
    }})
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
    for _ in range(24):
        status = post("/v2/post/publish/status/fetch/", token,
                      {"publish_id": data["publish_id"]})["status"]
        if status in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            return
        if status == "FAILED":
            raise TikTokError(f"{path.name}: تيك توك رفض معالجة المقطع.")
        time.sleep(5)
    raise TikTokError(f"{path.name}: تيك توك ما زال يعالج المقطع. افحص التطبيق قبل إعادة الرفع.")


def upload_shorts(paths, log, *, token):
    for path in paths:
        upload_short(path, token)
        log(f"✅ أُرسل {path.name} إلى صندوق تيك توك.")
