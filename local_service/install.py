"""تثبيت خدمة SnapScrap على Windows (يشعّلو install_service.bat).

  python local_service/install.py install --port 5000
  python local_service/install.py uninstall

واش يدير:
  1. مهمة في Task Scheduler «SnapScrap\\Service»: تشعل الخدمة (pythonw، بلا نافذة) كي تدخل للويندوز،
     وتعاود تشعلها إذا طاحت.
  2. مهمة «SnapScrap\\Wake»: تفيّق الحاسوب من النوم قبل RUN_AT بدقيقتين وتتأكد بلي الخدمة شاعلة.
  3. اختصارات على سطح المكتب: «ضاري - شغل درك» و «ضاري - السجل».
"""
import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import snapscrap_service as svc  # noqa: E402

SERVICE_SCRIPT = HERE / "snapscrap_service.py"
TASK_SERVICE = r"SnapScrap\Service"
TASK_WAKE = r"SnapScrap\Wake"
SHORTCUT_RUN = "ضاري - شغل درك"
SHORTCUT_LOG = "ضاري - السجل"


def say(text):
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode(), flush=True)


def pythonw_path():
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    return candidate if candidate.exists() else exe


def current_user():
    domain = os.environ.get("USERDOMAIN", "")
    user = os.environ.get("USERNAME", "")
    return f"{domain}\\{user}" if domain else user


def exec_action(arguments):
    return f"""  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(pythonw_path()))}</Command>
      <Arguments>{escape(arguments)}</Arguments>
      <WorkingDirectory>{escape(str(REPO))}</WorkingDirectory>
    </Exec>
  </Actions>"""


def settings(wake):
    return f"""  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>{'true' if wake else 'false'}</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>5</Count>
    </RestartOnFailure>
  </Settings>"""


def principal(user):
    return f"""  <Principals>
    <Principal id="Author">
      <UserId>{escape(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>"""


def task_xml(description, trigger, wake):
    user = current_user()
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>{escape(description)}</Description>
  </RegistrationInfo>
  <Triggers>
{trigger.replace('{user}', escape(user))}
  </Triggers>
{principal(user)}
{settings(wake)}
{exec_action(f'"{SERVICE_SCRIPT}"')}
</Task>
"""


def service_task():
    trigger = """    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user}</UserId>
      <Delay>PT30S</Delay>
    </LogonTrigger>"""
    return task_xml("SnapScrap: background service (starts at logon, runs every night)", trigger, wake=False)


def wake_task():
    hour, minute = svc.run_at()
    run = datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0)
    wake = run - timedelta(minutes=2)
    if wake < datetime.now():
        wake += timedelta(days=1)
    trigger = f"""    <CalendarTrigger>
      <StartBoundary>{wake:%Y-%m-%dT%H:%M:%S}</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>"""
    return task_xml("SnapScrap: wake the PC before the nightly run and make sure the service is on",
                    trigger, wake=True)


def _run(cmd):
    """schtasks يكتب بترميز Windows (OEM، ويندوز بالفرنسية فيه حروف بالـaccents): ما نطيحوش على الترميز."""
    result = subprocess.run(cmd, capture_output=True)
    encoding = "oem" if os.name == "nt" else "utf-8"
    result.stdout = result.stdout.decode(encoding, errors="replace")
    result.stderr = result.stderr.decode(encoding, errors="replace")
    return result


def schtasks(*args):
    return _run(["schtasks", *args])


def register(name, xml):
    path = svc.DATA / f"{name.split(chr(92))[-1].lower()}_task.xml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(xml, encoding="utf-16")
    result = schtasks("/Create", "/TN", name, "/XML", str(path), "/F")
    if result.returncode:
        raise SystemExit(f"❌ ما قدرتش نسجّل المهمة {name}:\n{result.stderr or result.stdout}")
    say(f"✅ مهمة {name} تسجّلت.")


def powershell(script):
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    return _run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded])


def ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def create_shortcuts():
    pyw = pythonw_path()
    items = [
        (SHORTCUT_RUN, f'"{SERVICE_SCRIPT}" --run-now', "shell32.dll,137"),
        (SHORTCUT_LOG, f'"{SERVICE_SCRIPT}" --open-log', "shell32.dll,70"),
    ]
    lines = ["$desk = [Environment]::GetFolderPath('Desktop')", "$sh = New-Object -ComObject WScript.Shell"]
    for name, arguments, icon in items:
        lines += [
            f"$s = $sh.CreateShortcut((Join-Path $desk {ps_quote(name + '.lnk')}))",
            f"$s.TargetPath = {ps_quote(pyw)}",
            f"$s.Arguments = {ps_quote(arguments)}",
            f"$s.WorkingDirectory = {ps_quote(REPO)}",
            f"$s.IconLocation = {ps_quote('%SystemRoot%\\System32\\' + icon)}",
            "$s.Save()",
        ]
    result = powershell("\n".join(lines))
    if result.returncode:
        say(f"⚠️ ما قدرتش ندير الاختصارات: {result.stderr.strip()[:300]}")
    else:
        say(f"✅ اختصارات سطح المكتب: «{SHORTCUT_RUN}» و «{SHORTCUT_LOG}».")


def remove_shortcuts():
    names = ", ".join(ps_quote(n + ".lnk") for n in (SHORTCUT_RUN, SHORTCUT_LOG))
    powershell("$desk = [Environment]::GetFolderPath('Desktop')\n"
               f"foreach ($n in @({names})) {{ Remove-Item -LiteralPath (Join-Path $desk $n) -ErrorAction SilentlyContinue }}")


def stop_running_service():
    try:
        svc.call("/shutdown", "POST")
        time.sleep(3)
        say("ℹ️ النسخة القديمة من الخدمة تحبست.")
    except Exception:
        pass


def check_env():
    env_file = svc.ENV_FILE
    if not env_file.exists():
        shutil.copy(HERE / ".env.example", env_file)
        say(f"📝 درت {env_file} من .env.example — عمّر المفاتيح فيه (تيليغرام، Gemini، تيك توك).")
    values = svc.read_env_file()
    missing = [k for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "GEMINI_API_KEY") if not values.get(k)]
    if missing:
        say("⚠️ ناقصين في local_service\\.env: " + ", ".join(missing))
    return missing


def install(port):
    if os.name != "nt":
        raise SystemExit("هاذ التثبيت للويندوز برك.")
    if not (1024 <= port <= 65535):
        raise SystemExit("❌ البورت لازم بين 1024 و 65535.")
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            say(f"⚠️ {tool} ماهوش في PATH — المونتاج ما يخدمش بلاه.")
    stop_running_service()
    svc.write_json(svc.CONFIG_FILE, {"port": port})
    missing = check_env()
    register(TASK_SERVICE, service_task())
    register(TASK_WAKE, wake_task())
    create_shortcuts()

    result = schtasks("/Run", "/TN", TASK_SERVICE)
    status = None
    for _ in range(20):
        time.sleep(1)
        try:
            status = svc.call("/status")
            break
        except Exception:
            continue
    hour, minute = svc.run_at()
    if status:
        summary = (f"✅ الخدمة شاعلة في الخلفية (البورت {port}).\n\n"
                   f"• كل ليلة على {hour:02d}:{minute:02d}: {' ثم '.join(svc.tasks())}\n"
                   f"• تتشعل وحدها كي تدخل للويندوز\n"
                   f"• التشغيل اليدوي: «{SHORTCUT_RUN}» على سطح المكتب\n"
                   f"• السجل: «{SHORTCUT_LOG}»")
        if missing:
            summary += "\n\n⚠️ عمّر local_service\\.env قبل الليل: " + ", ".join(missing)
    else:
        summary = ("⚠️ المهام تسجّلت بصح الخدمة ما جاوبتش.\n"
                   f"{result.stderr.strip()}\nشوف local_service\\logs\\service.log")
    say(summary)
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, summary, "SnapScrap", 0x40 | 0x40000)
    except Exception:
        pass
    return 0 if status else 1


def uninstall():
    stop_running_service()
    for name in (TASK_SERVICE, TASK_WAKE):
        result = schtasks("/Delete", "/TN", name, "/F")
        say(f"{'✅ تنحّات' if result.returncode == 0 else 'ℹ️ ما كانتش'}: {name}")
    remove_shortcuts()
    say("✅ الخدمة تنحّات. الإعدادات (.env) والسجلات بقاو في local_service.")
    return 0


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_install = sub.add_parser("install")
    p_install.add_argument("--port", default=os.environ.get("PORT", "5000"))
    sub.add_parser("uninstall")
    args = parser.parse_args()
    if args.cmd == "install":
        try:
            port = int(str(args.port).strip())
        except ValueError:
            raise SystemExit("❌ البورت لازم رقم.") from None
        return install(port)
    return uninstall()


if __name__ == "__main__":
    sys.exit(main())
