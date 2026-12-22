#!/usr/bin/env python3
"""SnapScrap - Download public Snapchat stories."""
__author__ = "https://codeberg.org/allendema"

import json
import os
import re
import subprocess
import sys
import time
from datetime import date
from time import sleep

from bs4 import BeautifulSoup

import snap_net  # الطلبات: بصمة Chrome (curl_cffi) + الرجوع لـPC الدار كي يسدّونا
from download_tracker import is_downloaded, mark_downloaded

# كود الخروج كي Snapchat يسدّ السيرفر (403/429) — auto_dari يفهمو وما يعاودش يطلب
BLOCKED_EXIT = 3
# الحساب كاين بصح ما عندوش ستوري درك (ماشي خطأ)
NO_STORY_EXIT = 4

# Fix Unicode print on Windows console
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

# English output if Arabic appears broken in CMD (use --en or set SNAPSCRAP_LANG=en)
USE_EN = os.environ.get("SNAPSCRAP_LANG", "").lower() == "en" or "--en" in sys.argv
if "--en" in sys.argv:
    sys.argv = [a for a in sys.argv if a != "--en"]

# Parse --skip-first N
SKIP_FIRST = 0
if "--skip-first" in sys.argv:
    idx = sys.argv.index("--skip-first")
    try:
        SKIP_FIRST = int(sys.argv[idx+1])
        sys.argv.pop(idx) # removed '--skip-first'
        sys.argv.pop(idx) # removed 'N'
    except (IndexError, ValueError):
        sys.argv.pop(idx)

# Parse --date YYYY-MM-DD
TARGET_DATE = date.today().strftime("%Y-%m-%d")
if "--date" in sys.argv:
    idx = sys.argv.index("--date")
    try:
        TARGET_DATE = sys.argv[idx+1]
        sys.argv.pop(idx) # removed '--date'
        sys.argv.pop(idx) # removed 'YYYY-MM-DD'
    except (IndexError, ValueError):
        sys.argv.pop(idx)

# Parse --today-only
TODAY_ONLY = False
if "--today-only" in sys.argv:
    TODAY_ONLY = True
    sys.argv.remove("--today-only")

# Parse --custom-links "link1,link2"
CUSTOM_LINKS = []
if "--custom-links" in sys.argv:
    idx = sys.argv.index("--custom-links")
    try:
        links_str = sys.argv[idx+1]
        CUSTOM_LINKS = [link.strip() for link in links_str.split(",") if link.strip()]
        sys.argv.pop(idx) # removed '--custom-links'
        sys.argv.pop(idx) # removed links string
    except IndexError:
        sys.argv.pop(idx)



def show_help():
    """عرض قائمة بجميع الأوامر المتاحة."""
    if USE_EN:
        h = """
SnapScrap - Command list
------------------------
1) Download stories:
   python SnapScrap.py <username>
   python SnapScrap.py <username> --merge   (download then merge)
   Example: python SnapScrap.py dary_1256 --merge
   Output folder: username\\YYYY-MM-DD\\

2) Merge videos (every 8 per file, or all in one):
   python merge_videos.py <username> [YYYY-MM-DD] [--all]
   Without --all: merged_1.mp4, merged_2.mp4, ...
   With --all:   merged_all.mp4 (single video)
   Example: python merge_videos.py dary_1256
            python merge_videos.py dary_1256 2025-02-15 --all
   Output: username\\YYYY-MM-DD\\merged\\

3) Upload to YouTube Shorts:
   python upload_youtube_shorts.py <username> [YYYY-MM-DD] [private|public|unlisted]
   Example: python upload_youtube_shorts.py dary_1256 private
   (Requires client_secret.json from Google Cloud)

Per-script help:
   python SnapScrap.py help
   python merge_videos.py --help
   python upload_youtube_shorts.py --help

From CMD: use run.bat (e.g. run.bat help, run.bat dary_1256 --merge)
Or: run.bat en help   for English output if Arabic looks wrong.

Do NOT type < > or [ ] - they are placeholders. Use real values:
  python merge_videos.py dary_1256 2026-02-15 --all
"""
    else:
        h = """
+------------------------------------------------------------------+
|              SnapScrap - Command list                             |
+------------------------------------------------------------------+
| 1) Download stories:                                              |
|    python SnapScrap.py <username>                                |
|    python SnapScrap.py <username> --merge                        |
|    Example: python SnapScrap.py dary_1256 --merge                 |
|    Output folder: username\\YYYY-MM-DD\\                          |
+------------------------------------------------------------------+
| 2) Merge videos:                                                  |
|    python merge_videos.py <username> [YYYY-MM-DD] [--all]         |
|    Without --all: merged_1, merged_2, ... (every 8 videos)       |
|    With --all: merged_all.mp4 (one video)                         |
|    Example: python merge_videos.py dary_1256 --all                |
+------------------------------------------------------------------+
| 3) Upload YouTube Shorts:                                         |
|    python upload_youtube_shorts.py <username> [date] [privacy]    |
|    Example: python upload_youtube_shorts.py dary_1256 private     |
+------------------------------------------------------------------+
| Per-script help: python SnapScrap.py help  |  merge_videos --help |
| From CMD: run.bat help  or  run.bat en help (English)             |
|                                                                  |
| Do NOT type the symbols < > or [ ] - use real values, e.g.:       |
|   python merge_videos.py dary_1256 2026-02-15 --all               |
+------------------------------------------------------------------+
"""
    print(h.strip())


def user_input():
    """Get username from argument or user input."""
    args = [a for a in sys.argv[1:] if a not in ("--merge", "--en")]
    try:
        username = args[0]
    except IndexError:
        username = input("Enter a username: ")

    if args and args[0].lower() in ("help", "--help", "-h"):
        show_help()
        sys.exit(0)

    user_id = os.environ.get("SNAPSCRAP_USER_ID", "")
    # Removed user_id prefixing as requested to simplify paths
    path = os.path.join("stories", "not merged", username)
        
    date_str = TARGET_DATE
    date_folder = os.path.join(path, date_str)

    if os.path.exists(path):
        pass # removed this print statement to reduce console spam
    else:
        os.makedirs(path, exist_ok=True)
    os.makedirs(date_folder, exist_ok=True)
    os.chdir(date_folder)
    print(f"Download folder: {date_folder}" if USE_EN else f"التنزيل في مجلد: {date_folder}")
    return username


YELLOW = "\033[1;32;40m"
RED = "\033[31m"

# الطلبات والترويسات راهم في snap_net.py

base_url = "https://story.snapchat.com/@"
username = user_input()

mix = base_url + username  # (قديم — راهو في CANDIDATE_URLS درك)
print(mix)


# روابط بديلة: Snapchat بدّل الدومين أكثر من مرة، نجرّبهم بالترتيب
CANDIDATE_URLS = [
	f"https://www.snapchat.com/@{username}",
	f"https://www.snapchat.com/add/{username}",
	f"https://story.snapchat.com/@{username}",
]


def _extract_balanced(text, start):
	"""يقطع JSON متوازن ([..] ولا {..}) يبدا من start، مع احترام النصوص."""
	open_ch = text[start]
	close_ch = "]" if open_ch == "[" else "}"
	depth = 0
	in_str = False
	esc = False
	for i in range(start, len(text)):
		c = text[i]
		if in_str:
			if esc:
				esc = False
			elif c == "\\":
				esc = True
			elif c == '"':
				in_str = False
			continue
		if c == '"':
			in_str = True
		elif c == open_ch:
			depth += 1
		elif c == close_ch:
			depth -= 1
			if depth == 0:
				return text[start:i + 1]
	return None


def _find_key_json(text, key):
	"""يلقى أول قيمة JSON صالحة للمفتاح key في نص كبير."""
	needle = f'"{key}":'
	pos = 0
	while True:
		idx = text.find(needle, pos)
		if idx == -1:
			return None
		j = idx + len(needle)
		while j < len(text) and text[j] in " \t\n":
			j += 1
		if j < len(text) and text[j] in "[{":
			chunk = _extract_balanced(text, j)
			if chunk:
				try:
					return json.loads(chunk)
				except json.JSONDecodeError:
					pass
		pos = idx + 1


def _find_active_story_items(blob):
	"""يرجّع سنابات الستوري الحالية من الشكل الجديد كقائمة snapList متوافقة مع الكود القديم."""
	import re
	for m in re.finditer(r'"playback"\s*:\s*\{\s*"kind"\s*:\s*"story"', blob):
		start = blob.rfind("{", 0, m.start())
		if start == -1:
			continue
		chunk = _extract_balanced(blob, start)
		if not chunk:
			continue
		try:
			obj = json.loads(chunk)
		except json.JSONDecodeError:
			continue
		if "tile" in obj:  # highlight قديم — نتخطّاوه
			continue
		items = (obj.get("playback", {}).get("sequence", {}) or {}).get("items") or []
		snaps = []
		for it in items:
			src = it.get("src")
			if not src:
				continue
			snaps.append({
				"snapId": {"value": it.get("id", "")},
				"snapMediaType": 1 if it.get("kind") == "video" else 0,
				"snapUrls": {"mediaUrl": src},
			})
		if snaps:
			return snaps
	return None


def _extract_flight_data(html_text):
	"""
	الصفحة الجديدة (Next.js App Router) ما فيهاش __NEXT_DATA__،
	البيانات راهي في سكريبتات self.__next_f.push([1,"..."]).
	نجمعو النصوص، نفكّو الترميز، ونحوّسو على snapList.
	"""
	import re
	parts = []
	for m in re.finditer(r'self\.__next_f\.push\(\[\s*\d+\s*,\s*("(?:[^"\\]|\\.)*")\s*\]\)', html_text):
		try:
			parts.append(json.loads(m.group(1)))
		except json.JSONDecodeError:
			continue
	# نزيدو الصفحة الخام زادة (ساعات البيانات تكون في سكريبت JSON عادي)
	blob = "".join(parts) + "\n" + html_text

	page_props = {}

	# البنية الجديدة (ديسمبر 2026): "playback":{"kind":"story","sequence":{"items":[...]}}
	# الستوري الحالية = الكتلة اللي ما فيهاش "tile" (اللي فيها tile هي highlights قدام)
	active_items = _find_active_story_items(blob)
	if active_items:
		page_props["story"] = {"snapList": active_items}
		print(f"Active story found (new format): {len(active_items)} snaps")

	snap_list = None if active_items else _find_key_json(blob, "snapList")
	if isinstance(snap_list, list) and snap_list:
		page_props["story"] = {"snapList": snap_list}
	user_profile = _find_key_json(blob, "userProfile")
	if isinstance(user_profile, dict):
		page_props["userProfile"] = user_profile
	highlights = _find_key_json(blob, "curatedHighlights")
	if isinstance(highlights, list):
		page_props["curatedHighlights"] = highlights

	# آخر حل: روابط ميديا مباشرة من cdn تاع Snapchat
	if "story" not in page_props:
		urls = []
		for m in re.finditer(r'"mediaUrl"\s*:\s*"(https?:[^"]+)"', blob):
			u = m.group(1).encode().decode("unicode_escape") if "\\u" in m.group(1) else m.group(1)
			if u not in urls:
				urls.append(u)
		if urls:
			page_props["story"] = {"snapList": [{"snapUrls": {"mediaUrl": u}} for u in urls]}

	if "story" in page_props or "userProfile" in page_props:
		return {"props": {"pageProps": page_props}}
	return None


def _extract_next_data(html):
	"""يستخرج البيانات: أولا __NEXT_DATA__ القديم، وإلا الشكل الجديد."""
	soup = BeautifulSoup(html, "html.parser")
	tag = soup.find("script", id="__NEXT_DATA__")
	if tag and tag.string:
		try:
			return json.loads(tag.string.strip())
		except json.JSONDecodeError:
			pass
	text = html.decode("utf-8", "replace") if isinstance(html, bytes) else html
	return _extract_flight_data(text)


def _save_debug(url, r):
	"""يحفظ الصفحة اللي فشلت باش نشوفو واش رجّع Snapchat بالضبط."""
	try:
		debug_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug")
		os.makedirs(debug_dir, exist_ok=True)
		safe = url.split("//", 1)[-1].replace("/", "_").replace("@", "")
		path = os.path.join(debug_dir, f"{safe}.html")
		with open(path, "wb") as f:
			f.write(r.content)
		soup = BeautifulSoup(r.content, "html.parser")
		title = soup.title.string.strip() if soup.title and soup.title.string else "-"
		print(f"   status={r.status_code} final_url={r.url} size={len(r.content)} title={title!r} -> {path}")
	except Exception as e:
		print(f"   (debug save failed: {e})")


def _fetch_round(label):
	"""يجرّب كل الروابط مرة وحدة. يرجّع (data أو None، قائمة الأكواد)."""
	statuses = []
	for url in CANDIDATE_URLS:
		try:
			r, via = snap_net.fetch_page(url)
		except Exception as e:
			print(f"{RED} [{label}] {url} -> connection error: {e}")
			statuses.append(None)
			continue

		if not (200 <= r.status_code < 400):
			print(f"{RED} [{label}] {url} -> status {r.status_code} ({via})")
			statuses.append(r.status_code)
			continue

		data = _extract_next_data(r.content)
		if data and data.get("props", {}).get("pageProps"):
			print(f"OK: {url} ({via})")
			return data, statuses

		if _is_profile_page(r.content):
			# صفحة الحساب الصحيحة (العنوان فيه @username) بلا ستوري: ماشي حجب، ما نعاودوش
			print(f"[{label}] {url} -> profile found, no active story ({via})")
			statuses.append("nostory")
			return None, statuses
		print(f"{RED} [{label}] {url} -> no story data in page ({via})")
		_save_debug(url, r)
		statuses.append(r.status_code)
	return None, statuses


def _is_profile_page(content):
	"""صفحة Snapchat تاع الحساب نفسو؟ (العنوان فيه «(@username)»، ماشي صفحة Spotlight عامة)."""
	match = re.search(rb"<title[^>]*>(.*?)</title>", content or b"", re.S | re.I)
	title = match.group(1).decode("utf-8", "replace").lower() if match else ""
	return f"@{username.lower()}" in title


def get_json():
	"""Get json from the website — يجرّب عدة روابط وعدة محاولات.

	كي Snapchat يرجّع 403 لكل الروابط: نحبسو المحاولات (من نفس الـIP ما تنفعش وتزيد تأكد بلي حنا بوت)،
	ونجرّبو مرة وحدة من PC الدار إذا Tailscale مربوط.
	"""
	print(f"HTTP client: {snap_net.client_name()}")
	attempts = 3
	blocked = False
	for attempt in range(1, attempts + 1):
		data, statuses = _fetch_round(str(attempt))
		if data:
			return data
		if "nostory" in statuses:
			print("No active story on this account right now.")
			sys.exit(NO_STORY_EXIT)
		blocked = bool(statuses) and all(s in snap_net.BLOCK_CODES for s in statuses)
		if blocked:
			print(f"{RED} Snapchat blocked this server (HTTP {statuses[0]}) - no more retries from this IP.")
			break
		if attempt < attempts:
			wait = 10 * attempt
			print(f"Retrying in {wait}s...")
			sleep(wait)

	if blocked and snap_net.home.available() and snap_net.home.enable():
		try:
			data, _ = _fetch_round("home")
		finally:
			# الفيديوهات تتحمّل مباشرة من CDN (ما ناكلوش الإنترنت تاع الدار)
			snap_net.home.disable()
		if data:
			return data

	if blocked:
		print(f"{RED} BLOCKED: Snapchat returns 403 to this server (GitHub IPs).")
		sys.exit(BLOCKED_EXIT)
	sys.exit(f"{RED} Oh Snap! Could not find data on the page! (check debug/ folder)")


def profile_metadata(json_dict):
	"""Detect public profile, then print bio and bitmoji"""
	if "userProfile" not in json_dict["props"]["pageProps"]:
		print(f"Getting posts of: {username} (no profile block)\n")
		return
	# if public
	try:
		bitmoji = json_dict["props"]["pageProps"]["userProfile"]["publicProfileInfo"]["snapcodeImageUrl"]
		bio = json_dict["props"]["pageProps"]["userProfile"]["publicProfileInfo"]["bio"]

	# if not public
	except KeyError:
		info = json_dict["props"]["pageProps"]["userProfile"].get("userInfo")
		if not info:
			# بنية جديدة ما نعرفوهاش — نكمّلو التحميل بلا ما نطيحو
			print(f"Getting posts of: {username}\n")
			return
		bitmoji = info.get("snapcodeImageUrl", "")
		bio = info.get("displayName", "")

		print(f"{YELLOW}Here is the Bio: \n {bio}\n")
		print(f"Bitmoji:\n {bitmoji}\n")
		print(f"{RED} This user is private.")

		sys.exit(1)

	print(f"{YELLOW}\nBio of the user:\n", bio)
	print(f"\nHere is the Bitmoji:\n {bitmoji} \n")

	print(f"Getting posts of: {username}\n")


def download_media(json_dict):
	"""Print media URLs and download media."""
	from datetime import datetime
	date_str = TARGET_DATE
	skipped = 0
	downloaded = 0

	today_start_timestamp = int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
	file_index = 1

	# 1. Process custom links first
	for file_url in CUSTOM_LINKS:
		if file_url == "": continue
		if is_downloaded(username, date_str, file_url):
			skipped += 1
			file_index += 1
			continue

		try:
			r = snap_net.open_media(file_url)
			r.raise_for_status()
		except Exception as e:
			print(f"{RED} Cannot make connection to download custom link {file_index}: {e}")
			file_index += 1
			continue

		if "image" in r.headers.get('Content-Type', ''): ext = ".jpeg"
		elif "video" in r.headers.get('Content-Type', ''): ext = ".mp4"
		else: ext = ".bin"

		file_name = f"{file_index}{ext}"
		if os.path.isfile(file_name):
			mark_downloaded(username, date_str, file_url, file_name)
			skipped += 1
			file_index += 1
			continue

		print(f"[PROGRESS] {file_index}/(Custom)")
		print(file_name)
		sleep(0.3)

		if r.status_code == 200:
			snap_net.save_response(r, file_name)
			mark_downloaded(username, date_str, file_url, file_name)
			downloaded += 1
		else:
			print(f"{RED} Cannot download custom media {file_index}, Status: {r.status_code}")
		file_index += 1

	# 2. Process profile regular snaps
	try:
		story = json_dict["props"]["pageProps"].get("story")
		snap_list = story.get("snapList") if story else None
		if not snap_list:
			raise KeyError("No snaps found")

		total_snaps = len(snap_list)
		for num, i in enumerate(snap_list, start=1):
			if num <= SKIP_FIRST:
				print(f"[PROGRESS] {num}/{total_snaps}")
				print(f"Skipped (First {SKIP_FIRST} rule)...")
				skipped += 1
				continue

			if TODAY_ONLY:
				ts_val = i.get("timestampInSec", {}).get("value")
				if ts_val and int(ts_val) < today_start_timestamp:
					skipped += 1
					continue

			file_url = i["snapUrls"]["mediaUrl"]
			if file_url == "":
				print("There is a Story but no URL is provided by Snapchat.")
				continue

			if is_downloaded(username, date_str, file_url):
				skipped += 1
				continue

			try:
				r = snap_net.open_media(file_url)
				r.raise_for_status()
			except Exception as e:
				print(f"{RED} Cannot make connection to download media {file_index}: {e}")
				file_index += 1
				continue

			if "image" in r.headers.get('Content-Type', ''): ext = ".jpeg"
			elif "video" in r.headers.get('Content-Type', ''): ext = ".mp4"
			else: ext = ".bin"

			file_name = f"{file_index}{ext}"
			if os.path.isfile(file_name):
				mark_downloaded(username, date_str, file_url, file_name)
				skipped += 1
				file_index += 1
				continue

			print(f"[PROGRESS] {num}/{total_snaps}")
			print(file_name)
			sleep(0.3)

			if r.status_code == 200:
				snap_net.save_response(r, file_name)
				mark_downloaded(username, date_str, file_url, file_name)
				downloaded += 1
			else:
				print(f"{RED} Cannot download media {file_index}, Status: {r.status_code}")
			file_index += 1

	except KeyError:
		print(f"{RED}No user stories found for the last 24h.")
	else:
		if skipped > 0:
			print(f"\nSkipped {skipped} already downloaded stories.")
		if downloaded > 0:
			print(f"\nDownloaded {downloaded} new stories.")
		if downloaded == 0 and skipped == 0:
			print("\nNo new stories found.")
		else:
			print("\nAt least one Story found. Successfully Downloaded.")


def main():
	start = time.perf_counter()
	do_merge = "--merge" in sys.argv

	data = get_json()
	profile_metadata(data)
	download_media(data)

	if do_merge:
		script_dir = os.path.dirname(os.path.abspath(__file__))
		merge_script = os.path.join(script_dir, "merge_videos.py")
		date_str = TARGET_DATE
		merge_msg = f"\n{YELLOW}Merging videos (date: {date_str})..." if USE_EN else f"\n{YELLOW}دمج كل 6 فيديوهات (تاريخ اليوم: {date_str})..."
		print(merge_msg)
		env = os.environ.copy()
		if USE_EN:
			env["SNAPSCRAP_LANG"] = "en"
		subprocess.run([sys.executable, merge_script, username, date_str], cwd=script_dir, env=env)

	end = time.perf_counter()
	total = end - start

	print(f"\n\nTotal time: {total}")


if __name__ == "__main__":
	main()
