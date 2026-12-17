"""الشبكة تاع SnapScrap: كيفاش نطلبو Snapchat بلا ما يسدّنا (403).

1) curl_cffi: نطلبو صفحة البروفايل ببصمة Chrome حقيقية (TLS fingerprint).
   مكتبة requests تاع Python عندها بصمة معروفة، والحمايات يرجّعولها 403
   حتى لو الـUser-Agent يقول Chrome. إذا curl_cffi ماهيش مثبّتة نرجعو لـrequests.

2) Tailscale (اختياري): إذا سيرفر GitHub مسدود، نمرّرو الطلب من PC تاع الدار
   (exit node). يخدم غير إذا TAILSCALE_EXIT_NODE كاين والـworkflow ربط Tailscale.
   الدار تخدم برك وقت طلب الصفحة؛ الفيديوهات تتحمّل مباشرة من CDN،
   وإذا الـCDN سدّ هو زادة نرجعو للدار.

الإعدادات (متغيرات البيئة):
  SNAP_IMPERSONATE     بصمة المتصفح (الافتراضي chrome). off = requests عادي
  TAILSCALE_EXIT_NODE  IP تاع PC الدار في Tailscale (100.x.y.z) — فارغ = ما نستعملوهش
"""
import atexit
import json
import os
import shutil
import subprocess
import time

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

try:
    from curl_cffi import requests as cffi_requests
except Exception:  # المكتبة ماهيش مثبّتة → نكمّلو بـrequests
    cffi_requests = None

IMPERSONATE = os.environ.get("SNAP_IMPERSONATE", "chrome").strip()
USE_CFFI = cffi_requests is not None and IMPERSONATE.lower() not in ("", "0", "off", "none", "false")
EXIT_NODE = os.environ.get("TAILSCALE_EXIT_NODE", "").strip()

# الأكواد اللي معناها «سدّوك»: إعادة الطلب من نفس الـIP ما تنفعش
BLOCK_CODES = (403, 429)

# ترويسات requests (للـCDN). curl_cffi يحط وحدو ترويسات Chrome المطابقة للبصمة،
# لهذا ما نعطيوهلوش User-Agent: لو نبدّلوه يولي ما يطابقش البصمة.
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}
PAGE_HEADERS = {"Accept-Language": "en-US,en;q=0.9,ar;q=0.8"}


def _requests_session():
    retry = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["HEAD", "GET", "OPTIONS"],
        raise_on_status=False,  # نرجّعو الرد الأخير بلاصة exception باش نجرّبو الحلول الأخرى
    )
    s = requests.Session()
    adapter = HTTPAdapter(max_retries=retry)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


session = _requests_session()


def _reset_session():
    """بعد ما يتبدّل الطريق (Tailscale) الاتصالات القديمة تولي ميتة: نبداو جلسة جديدة."""
    global session
    try:
        session.close()
    except Exception:
        pass
    session = _requests_session()


def client_name():
    return f"curl_cffi/{IMPERSONATE}" if USE_CFFI else "requests"


def fetch_page(url, timeout=20):
    """يطلب صفحة البروفايل. يرجّع (response, via)."""
    if USE_CFFI:
        try:
            r = cffi_requests.get(url, impersonate=IMPERSONATE, headers=PAGE_HEADERS,
                                  timeout=timeout, allow_redirects=True)
            return r, client_name()
        except Exception as e:
            print(f"   curl_cffi error ({e}) -> trying requests", flush=True)
    r = session.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
    return r, "requests"


def open_media(url, timeout=30):
    """يفتح رابط فيديو/صورة من CDN تاع Snapchat.

    requests أولاً (stream). إذا رجّع 403: نجرّبو بصمة Chrome، ومن بعد الدار (Tailscale).
    """
    r = session.get(url, stream=True, headers=HEADERS, timeout=timeout)
    if r.status_code not in BLOCK_CODES:
        return r
    r.close()
    print(f"   media -> {r.status_code} with requests", flush=True)
    if USE_CFFI:
        try:
            r2 = cffi_requests.get(url, impersonate=IMPERSONATE, timeout=max(timeout, 180))
            if r2.status_code not in BLOCK_CODES:
                return r2
            print(f"   media -> {r2.status_code} with {client_name()}", flush=True)
            r = r2
        except Exception as e:
            print(f"   curl_cffi media error: {e}", flush=True)
    if not home.active and home.available() and home.enable():
        return open_media(url, timeout)  # مرة وحدة: درك home.active=True
    return r


def save_response(r, path):
    """يكتب الرد في ملف (requests: قطعة قطعة، curl_cffi: المحتوى كامل)."""
    with open(path, "wb") as f:
        if isinstance(r, requests.Response):
            for chunk in r.iter_content(65536):
                if chunk:
                    f.write(chunk)
        else:
            f.write(r.content)


class _Home:
    """PC تاع الدار كـ exit node في Tailscale."""

    def __init__(self):
        self.active = False
        self._ok = None
        atexit.register(self.disable)  # ما نخليوش الطريق مفتوح بعد ما نكمّلو

    def _run(self, *args, timeout=40):
        cmd = ["tailscale", *args]
        if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() != 0 and shutil.which("sudo"):
            cmd = ["sudo", "-n", *cmd]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)

    def available(self):
        if self._ok is None:
            self._ok = self._check()
        return self._ok

    def _check(self):
        if not EXIT_NODE:
            return False
        if not shutil.which("tailscale"):
            print("Home fallback: TAILSCALE_EXIT_NODE is set but Tailscale is not installed "
                  "(did the 'Connect Tailscale' step fail? check TS_AUTHKEY)", flush=True)
            return False
        try:
            st = self._run("status", "--json")
        except Exception as e:
            print(f"Home fallback: tailscale status failed: {e}", flush=True)
            return False
        if st.returncode != 0:
            print(f"Home fallback: Tailscale is not connected: {st.stderr.strip()[:200]}", flush=True)
            return False
        try:
            data = json.loads(st.stdout)
        except json.JSONDecodeError:
            return False
        peer = self._find(data)
        if not peer:
            print(f"Home fallback: exit node {EXIT_NODE} not found in the tailnet", flush=True)
            return False
        name = peer.get("HostName") or EXIT_NODE
        if not peer.get("Online"):
            print(f"Home fallback: home PC '{name}' is offline (asleep or no internet)", flush=True)
            return False
        if not peer.get("ExitNodeOption"):
            print(f"Home fallback: '{name}' is not an approved exit node "
                  "(Tailscale app: Run exit node + approve it in the admin console)", flush=True)
            return False
        return True

    @staticmethod
    def _find(data):
        want = EXIT_NODE.lower()
        for peer in (data.get("Peer") or {}).values():
            names = {
                (peer.get("HostName") or "").lower(),
                (peer.get("DNSName") or "").split(".")[0].lower(),
            }
            if EXIT_NODE in (peer.get("TailscaleIPs") or []) or want in names:
                return peer
        return None

    def enable(self):
        r = self._run("set", f"--exit-node={EXIT_NODE}", "--exit-node-allow-lan-access=true")
        if r.returncode != 0:
            print(f"Home fallback: could not switch to the exit node: {r.stderr.strip()[:200]}", flush=True)
            self._ok = False
            return False
        self.active = True
        time.sleep(3)  # نخليو الطريق الجديد يثبت
        _reset_session()
        print(f"HOME: requests now go through the home PC ({EXIT_NODE})", flush=True)
        return True

    def disable(self):
        if not self.active:
            return
        try:
            self._run("set", "--exit-node=")
            print("HOME: back to direct connection", flush=True)
        except Exception as e:
            print(f"Home fallback: could not switch back: {e}", flush=True)
        self.active = False
        _reset_session()


home = _Home()
