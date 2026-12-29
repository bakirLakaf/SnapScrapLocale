#!/usr/bin/env python3
"""ربط قناة يوتيوب 2 من التيليفون، بلا بايثون في الحاسوب (يخدم في GitHub Actions).

الطريقة (البوت يشعّل .github/workflows/yt2_connect.yml):
  1. /youtube2 في البوت ← mode=links: نبعثولك رابط Google لكل ملف أسرار (🔑 1، 🔑 2 ...).
  2. تفتح رابط، تختار القناة 2 وتوافق. Google يحوّلك لـ http://localhost:8765/?...&code=...
     الصفحة ما تتحلّش (عادي)، تنسخ الرابط من فوق وتبعثو للبوت.
  3. ← mode=code: نبدّلو الكود بتوكن، نتأكدو بلي القناة ماشي قناة ضاري، ونحفظو التوكن
     في سر GitHub اسمو YT2_TOKENS (منفصل على TOKENS_BUNDLE، باش القناة الأولى ما تتمسّش).

الكود يخدم مرة وحدة وفي دقايق برك، ونخبّيوه من السجلات (::add-mask::).
"""
import base64
import io
import json
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlencode, urlparse

import requests

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

REDIRECT_URI = "http://localhost:8765/"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube",
]
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
MAIN_CHANNEL = os.environ.get("CHANNEL_ID", "").strip() or "UCg5d06i5nWe5FihOOilC-Kg"  # قناة ضاري
SECRET_NAME = "YT2_TOKENS"
TOKEN_NAME = re.compile(r"^token_(\d+)_(UC[\w-]{10,40})\.json$")
RECOMMENDED = 3


class ConnectError(RuntimeError):
    pass


# ── المدخلات والأسرار ─────────────────────────────────────────────────────
def event_inputs():
    """من ملف الحدث مباشرة (ماشي من env) باش الكود ما يبانش في سجل الخطوة."""
    path = os.environ.get("GITHUB_EVENT_PATH", "")
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        data = {}
    inputs = data.get("inputs") or {}
    return {
        "mode": (inputs.get("mode") or os.environ.get("YT2_MODE", "links")).strip(),
        "url": (inputs.get("url") or os.environ.get("YT2_URL", "")).strip(),
    }


def client_secrets():
    """{رقم: {client_id, client_secret, token_uri}} من TOKENS_BUNDLE (client_secrets/client_secret_<N>.json)."""
    bundle = os.environ.get("TOKENS_BUNDLE", "").strip()
    if not bundle:
        raise ConnectError("ما لقيتش TOKENS_BUNDLE في GitHub Secrets (فيه ملفات الأسرار تاع Google).")
    secrets = {}
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(bundle)), mode="r:gz") as tar:
        for member in tar.getmembers():
            name = Path(member.name.replace("\\", "/")).name
            match = re.match(r"^client_secret_(\d+)\.json$", name)
            if not member.isfile() or not member.name.replace("\\", "/").startswith("client_secrets/") or not match:
                continue
            data = json.loads(tar.extractfile(member).read().decode("utf-8"))
            info = data.get("installed") or data.get("web") or {}
            if info.get("client_id") and info.get("client_secret"):
                secrets[int(match.group(1))] = {
                    "client_id": info["client_id"],
                    "client_secret": info["client_secret"],
                    "token_uri": info.get("token_uri") or TOKEN_URL,
                }
    if not secrets:
        raise ConnectError("TOKENS_BUNDLE ما فيهش ملفات أسرار (client_secret_N.json).")
    return dict(sorted(secrets.items()))


def load_tokens():
    """محتوى YT2_TOKENS: {اسم الملف: محتوى التوكن JSON}."""
    raw = os.environ.get(SECRET_NAME, "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(base64.b64decode(raw).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str) and TOKEN_NAME.match(k)}


def encode_tokens(tokens):
    return base64.b64encode(json.dumps(tokens, ensure_ascii=False, sort_keys=True).encode("utf-8")).decode()


def _gh(args, stdin=None):
    writer = os.environ.get("TIKTOK_SECRET_WRITER", "").strip()
    if not writer:
        raise ConnectError("لازم TIKTOK_SECRET_WRITER في GitHub Secrets (توكن GitHub يقدر يكتب الأسرار).")
    env = dict(os.environ, GH_TOKEN=writer)
    return subprocess.run(["gh", *args, "--repo", os.environ["GITHUB_REPOSITORY"]], input=stdin, text=True,
                          encoding="utf-8", errors="replace", capture_output=True, env=env, timeout=60)


def save_tokens(tokens):
    result = _gh(["secret", "set", SECRET_NAME], stdin=encode_tokens(tokens))
    if result.returncode:
        raise ConnectError("ما قدرتش نحفظ التوكن في GitHub. توكن TIKTOK_SECRET_WRITER لازمو صلاحية Secrets (Read and write).")


def set_channel_variable(channel):
    """يحاول يزيد YOUTUBE2_CHANNEL_ID وحدو. يرجّع True إذا نجح."""
    try:
        return _gh(["variable", "set", "YOUTUBE2_CHANNEL_ID", "--body", channel]).returncode == 0
    except (ConnectError, OSError, subprocess.TimeoutExpired):
        return False


# ── Google ────────────────────────────────────────────────────────────────
def auth_link(number, secret):
    query = {
        "client_id": secret["client_id"],
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent select_account",
        "state": f"yt2-{number}",
    }
    return f"{AUTH_URL}?{urlencode(query)}"


def parse_redirect(text):
    """من الرابط اللي نسختو: (رقم الملف، الكود)."""
    match = re.search(r"https?://(localhost|127\.0\.0\.1)\S*", text or "")
    if not match:
        raise ConnectError("هذا ماشي رابط localhost. انسخ الرابط كامل من فوق (يبدا بـ http://localhost).")
    query = parse_qs(urlparse(match.group(0)).query)
    if query.get("error"):
        raise ConnectError("ما وافقتش على الصلاحيات في Google. عاود افتح الرابط ووافق.")
    code = (query.get("code") or [""])[0].strip()
    state = (query.get("state") or [""])[0].strip()
    number = re.fullmatch(r"yt2-(\d+)", state)
    if not code or not number:
        raise ConnectError("الرابط ناقص (ما فيهش code). انسخو كامل من شريط العنوان.")
    return int(number.group(1)), code


def exchange(secret, code):
    response = requests.post(secret["token_uri"], data={
        "code": code, "client_id": secret["client_id"], "client_secret": secret["client_secret"],
        "redirect_uri": REDIRECT_URI, "grant_type": "authorization_code",
    }, timeout=30)
    data = response.json() if response.content else {}
    if response.status_code != 200:
        if data.get("error") == "invalid_grant":
            raise ConnectError("الرابط قديم ولا تستعمل من قبل (يخدم مرة وحدة وفي دقايق برك). عاود اضغط على المفتاح.")
        raise ConnectError(f"Google رفض: {data.get('error_description') or data.get('error') or response.status_code}")
    if not data.get("refresh_token"):
        raise ConnectError("Google ما عطاناش refresh_token. عاود افتح الرابط ووافق مرة أخرى.")
    return data


def channel_of(access_token):
    response = requests.get(CHANNELS_URL, params={"part": "snippet", "mine": "true"},
                            headers={"Authorization": f"Bearer {access_token}"}, timeout=30)
    items = (response.json() if response.content else {}).get("items") or []
    if response.status_code != 200 or not items:
        raise ConnectError("الحساب اللي اخترتو ما عندوش قناة يوتيوب.")
    return items[0]["id"], items[0]["snippet"]["title"]


def token_json(secret, data):
    """نفس شكل google.oauth2.credentials.Credentials.to_json() (البوت يقرا بيه)."""
    from datetime import datetime, timedelta, timezone

    expiry = datetime.now(timezone.utc) + timedelta(seconds=int(data.get("expires_in", 3600)))
    return json.dumps({
        "token": data.get("access_token", ""),
        "refresh_token": data["refresh_token"],
        "token_uri": secret["token_uri"],
        "client_id": secret["client_id"],
        "client_secret": secret["client_secret"],
        "scopes": SCOPES,
        "universe_domain": "googleapis.com",
        "account": "",
        "expiry": expiry.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
    })


# ── تيليغرام ──────────────────────────────────────────────────────────────
def send(text, buttons=None):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    print(text, flush=True)
    if not token or not chat_id:
        return
    payload = {"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": True}
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": buttons}
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json=payload, timeout=30)
    except requests.RequestException as error:
        print(f"⚠️ تيليغرام: {error}", flush=True)


def linked_numbers(tokens, channel):
    numbers = set()
    for name in tokens:
        match = TOKEN_NAME.match(name)
        if match and (not channel or match.group(2) == channel):
            numbers.add(int(match.group(1)))
    return numbers


def keyboard(secrets, linked):
    row, rows = [], []
    for number, secret in secrets.items():
        mark = "✅" if number in linked else "🔑"
        row.append({"text": f"{mark} {number}", "url": auth_link(number, secret)})
        if len(row) == 4:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return rows


HOW = (
    "1. اضغط على مفتاح (🔑) وادخل بحساب Google تاعك.\n"
    "2. اختار القناة 2 (ماشي قناة ضاري) ووافق. إذا قالك «Google hasn't verified this app»:"
    " Advanced ← Go to … (unsafe).\n"
    "3. يطلعلك «ما يمكن الوصول إلى الموقع»: هذا عادي. انسخ الرابط كامل من الفوق"
    " (يبدا بـ http://localhost) وابعثهولي هنا.\n"
    f"اربط {RECOMMENDED} مفاتيح على الأقل: كل مفتاح = حصة رفع يومية وحدها.\n"
    "إذا Google قالك redirect_uri_mismatch في مفتاح، فوتو وجرّب اللي بعدو."
)


def status_line(linked, secrets):
    done = ", ".join(str(n) for n in sorted(linked)) or "حتى واحد"
    return f"✅ مربوطين: {done} (من {len(secrets)})"


def run_links():
    secrets = client_secrets()
    channel = os.environ.get("YOUTUBE2_CHANNEL_ID", "").strip()
    linked = linked_numbers(load_tokens(), channel)
    send("📺 ربط قناة يوتيوب 2 من التيليفون\n\n" + HOW + "\n\n" + status_line(linked, secrets),
         keyboard(secrets, linked))


def run_code(text):
    for part in re.findall(r"code=([^&\s]+)", text or ""):
        for value in {part, unquote(part)}:
            print(f"::add-mask::{value}", flush=True)  # الكود ما يبانش في السجل
    secrets = client_secrets()
    number, code = parse_redirect(text)
    if number not in secrets:
        raise ConnectError(f"المفتاح {number} ماهوش في ملفات الأسرار.")
    secret = secrets[number]
    data = exchange(secret, code)
    channel_id, title = channel_of(data["access_token"])
    wanted = os.environ.get("YOUTUBE2_CHANNEL_ID", "").strip()
    if channel_id == MAIN_CHANNEL:
        raise ConnectError(f"اخترت قناة ضاري «{title}». عاود واختار القناة 2.")
    if wanted and channel_id != wanted:
        raise ConnectError(f"اخترت «{title}» ({channel_id}) بصح YOUTUBE2_CHANNEL_ID = {wanted}. "
                           "عاود واختار القناة الصحيحة، ولا بدّل المتغير في GitHub.")

    tokens = load_tokens()
    tokens[f"token_{number}_{channel_id}.json"] = token_json(secret, data)
    save_tokens(tokens)
    linked = linked_numbers(tokens, channel_id)
    lines = [f"✅ ربطت «{title}» بالمفتاح {number}.", status_line(linked, secrets)]
    if not wanted:
        if set_channel_variable(channel_id):
            lines.append(f"✅ زدت YOUTUBE2_CHANNEL_ID = {channel_id} في GitHub Variables: الرفع مشعول.")
        else:
            lines.append(f"⚠️ باقي تزيد في GitHub ← Variables: YOUTUBE2_CHANNEL_ID = {channel_id}")
    if len(linked) < RECOMMENDED:
        lines.append(f"➕ اربط مفتاح آخر ({RECOMMENDED - len(linked)} باقيين على الأقل):")
    else:
        lines.append("👌 هكا يكفي. تقدر تزيد مفاتيح أخرى إذا حبيت.")
    os.environ["YOUTUBE2_CHANNEL_ID"] = channel_id
    send("\n".join(lines), keyboard(secrets, linked))


def main():
    inputs = event_inputs()
    try:
        if inputs["mode"] == "code":
            run_code(inputs["url"])
        else:
            run_links()
    except ConnectError as error:
        buttons = None
        try:
            secrets = client_secrets()
            buttons = keyboard(secrets, linked_numbers(load_tokens(), os.environ.get("YOUTUBE2_CHANNEL_ID", "").strip()))
        except Exception:
            pass
        send(f"❌ {error}", buttons)
        sys.exit(1)


if __name__ == "__main__":
    main()
