"""خدمة SnapScrap على الحاسوب (Windows) — تخدم في الخلفية بلا نافذة cmd.

واش تدير:
  - تتشعل وحدها كي تدخل للويندوز (Task Scheduler، بـ pythonw = بلا نافذة).
  - كل ليلة على RUN_AT (00:00): يوتيوب، من بعد مقاطع تيليغرام (المونتاج) + تيك توك (أقوى 4).
  - إذا الحاسوب كان طافي ولا راقد على 00:00: تعوّض كي يشعل (حتى CATCHUP_HOURS ساعة)،
    إلا إذا تشغيل GitHub (الاحتياط) خدمها قبل.
  - تخبّر GitHub بلي الحاسوب خدم (متغيرات LOCAL_RUN_TELEGRAM / LOCAL_RUN_YOUTUBE)،
    باش التشغيل الاحتياطي على 02:00 يتخطّى وما يجيكش كلش مرتين.
  - التشغيل اليدوي: اختصار سطح المكتب (--run-now).

الأوامر:
  pythonw snapscrap_service.py              الخدمة (Task Scheduler يشعلها)
  python  snapscrap_service.py --console    نفس الشي في نافذة (للتجربة)
  pythonw snapscrap_service.py --run-now    شغّل درك (اختصار سطح المكتب)
  python  snapscrap_service.py --status     الحالة
  python  snapscrap_service.py --stop       حبس الخدمة
  pythonw snapscrap_service.py --open-log   افتح آخر سجل

الإعدادات في local_service/.env (انسخ .env.example).
"""
import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib import error as urlerror
from urllib import request as urlrequest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DATA = HERE / "data"
LOGS = HERE / "logs"
ENV_FILE = HERE / ".env"
CONFIG_FILE = DATA / "config.json"
STATE_FILE = DATA / "state.json"
AUTO_DARI = REPO / "railway_dari_bot" / "auto_dari.py"

IS_WINDOWS = os.name == "nt"
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0  # CREATE_NO_WINDOW: بلا نوافذ cmd للبرامج اللي نشعلوهم
WORKFLOWS = {"telegram": "daily_telegram.yml", "youtube": "daily_snap.yml"}
CONTROL_HEADER = "X-SnapScrap"  # المتصفحات ما يقدروش يبعثوه بلا إذن → صفحة ويب ما تقدرش تشعل الخدمة

log = logging.getLogger("snapscrap")


# ── الإعدادات ─────────────────────────────────────────────────────────────
def read_env_file(path=ENV_FILE):
    """يقرا ملف .env (KEY=VALUE). نخدمو بلا مكتبة باش الخدمة تشعل حتى لو dotenv ناقصة."""
    values = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key:
            values[key] = value
    return values


def setting(name, default=""):
    """البيئة أولاً، من بعد local_service/.env، من بعد القيمة الافتراضية."""
    value = os.environ.get(name)
    if value is None or value == "":
        value = read_env_file().get(name, "")
    return value if value != "" else default


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def control_port():
    port = os.environ.get("PORT") or read_json(CONFIG_FILE, {}).get("port") or 5000
    try:
        return int(port)
    except ValueError:
        return 5000


def run_at():
    """RUN_AT=HH:MM (الافتراضي 00:00)."""
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", setting("RUN_AT", "00:00").strip())
    if match and int(match.group(1)) < 24 and int(match.group(2)) < 60:
        return int(match.group(1)), int(match.group(2))
    log.warning("RUN_AT غالط، نستعملو 00:00")
    return 0, 0


def tasks():
    wanted = [t.strip().lower() for t in setting("LOCAL_TASKS", "youtube,telegram").split(",")]
    return [t for t in wanted if t in WORKFLOWS] or ["youtube", "telegram"]


def child_python():
    """python.exe (ماشي pythonw) باش نقدرو نسجّلو الخرجة، وNO_WINDOW يخبّي النافذة."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        candidate = exe.with_name("python.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


def github_repo():
    return setting("GITHUB_REPOSITORY", "bakirLakaf/SnapScrapLocale")


def snap_user():
    return setting("SNAP_USERNAME", "dary_1256")


# ── الوقت ─────────────────────────────────────────────────────────────────
def latest_slot(now=None):
    now = now or datetime.now()
    hour, minute = run_at()
    slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return slot if slot <= now else slot - timedelta(days=1)


def next_slot(now=None):
    return latest_slot(now) + timedelta(days=1)


def snap_date_for(moment):
    """نفس قاعدة auto_dari: قبل 06:00 يتحسب لليوم اللي قبل."""
    return (moment - timedelta(hours=6)).strftime("%Y-%m-%d")


# ── منع النوم وقت الخدمة ──────────────────────────────────────────────────
def keep_awake(on):
    """Windows ما يرقدش الحاسوب وهذا الـthread يخدم (ما يمنعش غلق الشاشة)."""
    if not IS_WINDOWS:
        return
    try:
        import ctypes
        flags = 0x80000000 | (0x00000001 if on else 0)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:
        pass


# ── GitHub (الاحتياط) ─────────────────────────────────────────────────────
def _github_api(method, path, body=None, token=None):
    url = f"https://api.github.com{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urlrequest.Request(url, data=data, method=method)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "snapscrap-local-service")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urlrequest.urlopen(req, timeout=20) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


_warned_no_github = False


def github_mark(dest, date, state):
    """يكتب LOCAL_RUN_<DEST> = "date|state|epoch" في GitHub باش التشغيل الاحتياطي يعرف."""
    global _warned_no_github
    name = f"LOCAL_RUN_{dest.upper()}"
    value = f"{date}|{state}|{int(time.time())}"
    repo = github_repo()
    token = setting("GITHUB_STATUS_TOKEN")
    try:
        if token:
            try:
                _github_api("PATCH", f"/repos/{repo}/actions/variables/{name}",
                            {"name": name, "value": value}, token)
            except urlerror.HTTPError as err:
                if err.code != 404:
                    raise
                _github_api("POST", f"/repos/{repo}/actions/variables",
                            {"name": name, "value": value}, token)
        elif shutil.which("gh"):
            result = subprocess.run(
                ["gh", "variable", "set", name, "--body", value, "--repo", repo],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=60, creationflags=NO_WINDOW,
            )
            if result.returncode:
                raise RuntimeError(result.stderr.strip()[:200])
        else:
            if not _warned_no_github:
                log.warning("ما قدرتش نخبّر GitHub (لا GITHUB_STATUS_TOKEN لا GitHub CLI): "
                            "التشغيل الاحتياطي على 02:00 يقدر يعاود يبعث نفس الحوايج.")
                _warned_no_github = True
            return
        log.info("GitHub: %s = %s", name, value)
    except Exception as err:  # ما يحبسش الخدمة
        log.warning("ما قدرتش نكتب %s في GitHub: %s", name, err)


def github_status(dest, since):
    """واش GitHub خدم هاذ الليلة؟ success / running / none."""
    since_utc = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    path = (f"/repos/{github_repo()}/actions/workflows/{WORKFLOWS[dest]}/runs"
            f"?created=%3E%3D{since_utc}&per_page=10")
    try:
        runs = _github_api("GET", path, token=setting("GITHUB_STATUS_TOKEN") or None).get("workflow_runs", [])
    except Exception as err:
        log.warning("ما قدرتش نشوف تشغيلات GitHub (%s): %s", dest, err)
        return "none"
    if any(r.get("conclusion") == "success" for r in runs):
        return "success"
    if any(r.get("status") in ("queued", "in_progress", "waiting", "requested", "pending") for r in runs):
        return "running"
    return "none"


# ── مجلدات السنابات ───────────────────────────────────────────────────────
def merged_dir(date):
    return REPO / "stories" / "merged" / snap_user() / date


def park_merged(date, dest, restore):
    """كل وجهة عندها مجلد merged تاعها (يوتيوب يدمج merged_*.mp4، تيليغرام يدير clip_*.mp4)
    باش ما يتخلطوش. قبل الخطوة نرجّعو مجلدها، ومن بعد نخبّوه باسم date.dest."""
    live = merged_dir(date)
    parked = live.with_name(f"{date}.{dest}")
    try:
        if restore:
            if live.exists():  # بقايا خطوة ما كملتش
                leftover = live.with_name(f"{date}.leftover-{int(time.time())}")
                live.rename(leftover)
            if parked.exists():
                parked.rename(live)
        elif live.exists():
            if parked.exists():
                shutil.rmtree(parked, ignore_errors=True)
            live.rename(parked)
    except OSError as err:
        log.warning("مشكل في مجلد merged (%s): %s", dest, err)


def prune_old(keep_days):
    """نمسحو مجلدات السنابات القديمة (نخليو آخر KEEP_DAYS أيام باش ما نعاودوش نحمّلو)."""
    limit = (datetime.now() - timedelta(days=keep_days)).strftime("%Y-%m-%d")
    for kind in ("merged", "not merged"):
        base = REPO / "stories" / kind / snap_user()
        if not base.is_dir():
            continue
        for folder in base.iterdir():
            day = folder.name[:10]
            if folder.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and day < limit:
                shutil.rmtree(folder, ignore_errors=True)
                log.info("حذف قديم: %s", folder.relative_to(REPO))


def prune_logs(keep=40):
    runs = sorted(LOGS.glob("run_*.log"))
    for old in runs[:-keep]:
        try:
            old.unlink()
        except OSError:
            pass


# ── التشغيل ───────────────────────────────────────────────────────────────
def build_env(dest, date, force):
    env = dict(os.environ)
    env.update(read_env_file())
    for key in ("GITHUB_ACTIONS", "GITHUB_RUN_ID", "SNAP_DOWNLOAD_ONLY", "PORT"):
        env.pop(key, None)
    env.update({
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1",
        "SNAP_DATE": date,
        "SNAP_UPLOAD_DESTINATION": dest,
        "GITHUB_REPOSITORY": github_repo(),
        # الخدمة هي اللي تمسح المجلدات القديمة (prune_old)، باش يوتيوب وتيليغرام يستعملو نفس السنابات
        "DELETE_AFTER_UPLOAD": "0",
    })
    if dest == "youtube":
        env.setdefault("PUBLISH_HOUR_DZ", "7")
        env.setdefault("PUBLISH_MINUTE_DZ", "30")
    else:
        env.setdefault("CONTENT_ENGINE", "1")
        has_tiktok = bool(env.get("TIKTOK_CLIENT_KEY"))
        env.setdefault("TIKTOK_UPLOAD", "1" if has_tiktok else "0")
        env.setdefault("TIKTOK_AUTO", "1")  # الحاسوب يبعث أقوى المقاطع وحدو (الأزرار تخدم في GitHub برك)
        env.setdefault("TIKTOK_MAX_PER_RUN", "4")
        env.setdefault("TIKTOK_TOKEN_FILE", str(DATA / "tiktok_refresh_token.txt"))
        env["FORCE_RESEND"] = "1" if force else env.get("FORCE_RESEND", "0")
    return env


class Runner:
    """يشغّل الخطوات وحدة بوحدة. تشغيل واحد في المرة."""

    def __init__(self, state):
        self.state = state
        self.lock = threading.Lock()
        self.current = None
        self.proc = None
        self.stop_job = threading.Event()

    def busy(self):
        return self.current is not None

    def start(self, reason, date, force=False, catchup_since=None):
        with self.lock:
            if self.current:
                return False, self.current
            self.current = {"reason": reason, "date": date, "force": force,
                            "started": datetime.now().isoformat(timespec="seconds"), "step": None}
            self.stop_job.clear()
            self.state["active"] = dict(self.current)
            save_state(self.state)
        threading.Thread(target=self._job, args=(reason, date, force, catchup_since),
                         name="job", daemon=True).start()
        return True, self.current

    def _job(self, reason, date, force, catchup_since):
        keep_awake(True)
        results = {}
        log.info("▶️ بداية التشغيل (%s) لليلة %s%s", reason, date, " [force]" if force else "")
        try:
            prune_old(int(setting("KEEP_DAYS", "2") or 2))
            for dest in tasks():
                if self.stop_job.is_set():
                    results[dest] = "stopped"
                    continue
                if catchup_since is not None:
                    status = self._wait_github(dest, catchup_since)
                    if status == "success":
                        log.info("⏭️ %s: GitHub خدمها هاذ الليلة — ما نعاودوش.", dest)
                        results[dest] = "github"
                        continue
                self.current["step"] = dest
                github_mark(dest, date, "running")
                code = self._run_step(dest, date, force)
                github_mark(dest, date, "done" if code == 0 else "failed")
                results[dest] = code
        except Exception as err:
            log.exception("خطأ في التشغيل: %s", err)
            results["error"] = str(err)[:300]
        finally:
            keep_awake(False)
            finished = datetime.now().isoformat(timespec="seconds")
            entry = {**(self.current or {}), "finished": finished, "results": results}
            entry.pop("step", None)
            with self.lock:
                history = self.state.setdefault("history", [])
                history.append(entry)
                del history[:-30]
                self.state.pop("active", None)
                save_state(self.state)
                self.current = None
                self.proc = None
            prune_logs()
            log.info("⏹️ انتهى التشغيل: %s", results)

    def _wait_github(self, dest, since):
        """تعويض: إذا GitHub راهو يخدم هاذ الليلة، نستناوه (حتى 90 دقيقة) قبل ما نقرّرو."""
        deadline = time.time() + 90 * 60
        while True:
            status = github_status(dest, since)
            if status != "running" or time.time() > deadline or self.stop_job.is_set():
                return status
            log.info("⏳ %s: تشغيل GitHub راهو يخدم، نستناوه...", dest)
            self.stop_job.wait(120)

    def _run_step(self, dest, date, force):
        park_merged(date, dest, restore=True)
        LOGS.mkdir(parents=True, exist_ok=True)
        log_path = LOGS / f"run_{datetime.now():%Y-%m-%d_%H%M}_{dest}.log"
        timeout = float(setting("LOCAL_STEP_TIMEOUT_MIN", "240") or 240) * 60
        log.info("— %s: بدات (السجل: %s)", dest, log_path.name)
        started = time.time()
        code = -1
        try:
            with open(log_path, "w", encoding="utf-8", errors="replace") as out:
                self.proc = subprocess.Popen(
                    [child_python(), str(AUTO_DARI)], cwd=str(REPO), env=build_env(dest, date, force),
                    stdout=out, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                )
                while True:
                    try:
                        code = self.proc.wait(timeout=5)
                        break
                    except subprocess.TimeoutExpired:
                        if self.stop_job.is_set() or time.time() - started > timeout:
                            why = "توقيف" if self.stop_job.is_set() else "فات الوقت"
                            log.warning("— %s: %s، نحبسو العملية.", dest, why)
                            self.proc.kill()
                            code = self.proc.wait()
                            break
        except OSError as err:
            log.error("— %s: ما قدرتش نشعل auto_dari: %s", dest, err)
        finally:
            park_merged(date, dest, restore=False)
        log.info("— %s: انتهت بالكود %s في %d دقيقة", dest, code, (time.time() - started) / 60)
        return code

    def stop(self):
        self.stop_job.set()
        proc = self.proc
        if proc and proc.poll() is None:
            proc.kill()


def save_state(state):
    write_json(STATE_FILE, state)


# ── الجدولة ───────────────────────────────────────────────────────────────
class Scheduler:
    def __init__(self, runner, state):
        self.runner = runner
        self.state = state
        self.holding = False

    def first_start(self):
        """أول مرة: ما نشعلوش وحدنا مباشرة بعد التثبيت (نستناو 00:00 الجاية)."""
        if "last_slot" not in self.state:
            self.state["last_slot"] = latest_slot().isoformat()
            save_state(self.state)
            log.info("أول تشغيل للخدمة. التشغيل الجاي: %s", next_slot().strftime("%Y-%m-%d %H:%M"))
        active = self.state.get("active")
        if active:  # الحاسوب طفى (ولا الخدمة تحبست) وسط تشغيل
            started = datetime.fromisoformat(active.get("started"))
            hours = (datetime.now() - started).total_seconds() / 3600
            self.state.pop("active", None)
            save_state(self.state)
            if hours <= float(setting("CATCHUP_HOURS", "12") or 12):
                log.warning("التشغيل اللي بدا %s ما كملش — نعاودوه (السجلات تمنع التكرار).", active.get("started"))
                self.runner.start("resume", active["date"], bool(active.get("force")))

    def tick(self):
        now = datetime.now()
        slot = latest_slot(now)
        until_next = (next_slot(now) - now).total_seconds()
        # قبل 00:00 بشوية: نمنعو النوم (منبّه Task Scheduler يفيّق الحاسوب على 23:58)
        hold = until_next < 10 * 60 or (now - slot).total_seconds() < 120
        if hold != self.holding:
            keep_awake(hold)
            self.holding = hold

        if self.state.get("last_slot") == slot.isoformat() or self.runner.busy():
            return
        late_hours = (now - slot).total_seconds() / 3600
        self.state["last_slot"] = slot.isoformat()
        save_state(self.state)
        date = snap_date_for(slot)
        if late_hours * 60 < 5:
            self.runner.start("scheduled", date)
        elif late_hours <= float(setting("CATCHUP_HOURS", "12") or 12):
            log.info("فات تشغيل %s (الحاسوب كان طافي/راقد) — نعوّضوه درك.", slot.strftime("%Y-%m-%d %H:%M"))
            self.runner.start("catchup", date, catchup_since=slot)
        else:
            log.info("فات تشغيل %s بزاف (%.0f ساعة) — نخليوه.", slot.strftime("%Y-%m-%d %H:%M"), late_hours)


# ── التحكم (localhost برك) ────────────────────────────────────────────────
def make_handler(service):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _ok_request(self):
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in ("127.0.0.1", "localhost") and self.headers.get(CONTROL_HEADER) == "1"

        def _send(self, code, data):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self._ok_request():
                return self._send(403, {"error": "forbidden"})
            if self.path == "/status":
                return self._send(200, service.status())
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._ok_request():
                return self._send(403, {"error": "forbidden"})
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                body = {}
            if self.path == "/run":
                date = snap_date_for(datetime.now())
                ok, current = service.runner.start("manual", date, bool(body.get("force")))
                return self._send(200, {"started": ok, "current": current})
            if self.path == "/stop-job":
                service.runner.stop()
                return self._send(200, {"stopping": True})
            if self.path == "/shutdown":
                self._send(200, {"bye": True})
                service.shutdown()
                return None
            self._send(404, {"error": "not found"})

    return Handler


class Service:
    def __init__(self, port):
        self.port = port
        self.state = read_json(STATE_FILE, {})
        self.runner = Runner(self.state)
        self.scheduler = Scheduler(self.runner, self.state)
        self.quit = threading.Event()
        self.server = None

    def status(self):
        return {
            "running": self.runner.busy(),
            "current": self.runner.current,
            "next_run": next_slot().isoformat(timespec="minutes"),
            "tasks": tasks(),
            "last": (self.state.get("history") or [None])[-1],
            "pid": os.getpid(),
        }

    def shutdown(self):
        log.info("توقيف الخدمة...")
        self.runner.stop()
        self.quit.set()
        if self.server:
            threading.Thread(target=self.server.shutdown, daemon=True).start()

    def serve(self):
        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", self.port), make_handler(self))
        except OSError:
            log.info("الخدمة راهي تخدم من قبل (البورت %s مشغول) — نخرجو.", self.port)
            return 0
        threading.Thread(target=self.server.serve_forever, name="control", daemon=True).start()
        log.info("✅ الخدمة بدات (PID %s، البورت %s، المهام: %s، التشغيل الجاي: %s)",
                 os.getpid(), self.port, ", ".join(tasks()), next_slot().strftime("%Y-%m-%d %H:%M"))
        self.scheduler.first_start()
        while not self.quit.is_set():
            try:
                self.scheduler.tick()
            except Exception as err:
                log.exception("خطأ في الجدولة: %s", err)
            self.quit.wait(20)
        keep_awake(False)
        log.info("الخدمة تحبست.")
        return 0


# ── أوامر سطح المكتب ──────────────────────────────────────────────────────
def call(path, method="GET", body=None, timeout=5):
    data = json.dumps(body or {}).encode("utf-8") if method == "POST" else None
    req = urlrequest.Request(f"http://127.0.0.1:{control_port()}{path}", data=data, method=method)
    req.add_header(CONTROL_HEADER, "1")
    req.add_header("Content-Type", "application/json")
    with urlrequest.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read() or b"{}")


def message(text, title="SnapScrap", error=False):
    if IS_WINDOWS and Path(sys.executable).name.lower() == "pythonw.exe":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text, title, (0x10 if error else 0x40) | 0x40000)
            return
        except Exception:
            pass
    print(text)


def start_background():
    """يشعل الخدمة في الخلفية (إذا ما كانتش شاعلة)."""
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe") if IS_WINDOWS else exe
    if not pythonw.exists():
        pythonw = exe
    # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP: تبقى تخدم حتى بعد ما يتسكّر الاختصار
    flags = (0x00000008 | 0x00000200) if IS_WINDOWS else 0
    subprocess.Popen([str(pythonw), str(Path(__file__).resolve())], cwd=str(REPO),
                     creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True, start_new_session=not IS_WINDOWS)
    for _ in range(30):
        time.sleep(1)
        try:
            return call("/status")
        except Exception:
            continue
    return None


def cli_run_now(force):
    try:
        call("/status")
    except Exception:
        if start_background() is None:
            message("ما قدرتش نشعل الخدمة.\nافتح السجل: local_service\\logs\\service.log", error=True)
            return 1
    try:
        result = call("/run", "POST", {"force": force})
    except Exception as err:
        message(f"الخدمة ما جاوبتش: {err}", error=True)
        return 1
    current = result.get("current") or {}
    if result.get("started"):
        message("✅ بدا التشغيل في الخلفية.\n\n"
                f"الليلة: {current.get('date')}\n"
                f"المهام: {' ثم '.join(tasks())}\n\n"
                "التقرير يجيك في تيليغرام كي يكمّل.")
    else:
        step = current.get("step") or "التحضير"
        message("⏳ راهو يخدم من قبل.\n\n"
                f"بدا: {current.get('started', '').replace('T', ' ')}\n"
                f"درك: {step}")
    return 0


def cli_status():
    try:
        status = call("/status")
    except Exception:
        print("الخدمة طافية. شعلها بـ install_service.bat ولا اختصار «شغل درك».")
        return 1
    print(json.dumps(status, ensure_ascii=False, indent=2))
    return 0


def cli_stop():
    try:
        call("/shutdown", "POST")
        print("الخدمة تحبست.")
    except Exception:
        print("الخدمة ماهيش شاعلة.")
    return 0


def cli_open_log():
    runs = sorted(LOGS.glob("run_*.log"), key=lambda p: p.stat().st_mtime)
    target = runs[-1] if runs else LOGS / "service.log"
    if not target.exists():
        message("ما كان حتى سجل مازال.")
        return 1
    if IS_WINDOWS:
        os.startfile(str(target))  # noqa: S606 — يفتح الملف في Notepad
    else:
        print(target)
    return 0


def setup_logging(console):
    LOGS.mkdir(parents=True, exist_ok=True)
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s  %(message)s", "%Y-%m-%d %H:%M:%S")
    handler = RotatingFileHandler(LOGS / "service.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(fmt)
    log.addHandler(handler)
    if console and sys.stdout:
        stream = logging.StreamHandler(sys.stdout)
        stream.setFormatter(fmt)
        log.addHandler(stream)


def main(argv=None):
    parser = argparse.ArgumentParser(description="SnapScrap local service")
    parser.add_argument("--console", action="store_true", help="run the service in this window")
    parser.add_argument("--run-now", action="store_true", help="start a run now (desktop shortcut)")
    parser.add_argument("--force", action="store_true", help="with --run-now: resend today's clips")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--open-log", action="store_true")
    args = parser.parse_args(argv)

    if args.run_now:
        return cli_run_now(args.force)
    if args.status:
        return cli_status()
    if args.stop:
        return cli_stop()
    if args.open_log:
        return cli_open_log()
    if IS_WINDOWS and sys.stdout:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    setup_logging(console=args.console)
    return Service(control_port()).serve()


if __name__ == "__main__":
    sys.exit(main())
