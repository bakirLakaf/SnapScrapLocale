"""سجل الرفع: يمنع إعادة رفع نفس السنابات كي تعاود تشغيل الـ workflow.

الفكرة: كل مقطع مدموج مصنوع من مجموعة سنابات. نحسبو بصمة (sha256) لكل سنابة،
وكي يترفع المقطع نسجلو بصمات سناباتو تحت الوجهة (youtube_shorts, telegram, ...).
في التشغيل الجاي، إذا كل سنابات المقطع راهم في السجل → نفوتوه.

علاش بصمة السنابات ماشي اسم الملف؟ لأن merged_1.mp4 تاع اليوم ماهوش تاع غدوة،
ولأن السنابات تمشي بعد 24 ساعة فالترقيم يقدر يتزحزح.

السجل يتحفظ بين التشغيلات في GitHub Actions عبر actions/cache (شوف الـ workflows).
"""
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = Path(os.environ.get("UPLOAD_LOG_PATH", REPO_ROOT / "state" / "upload_log.json"))
# نمسحو من السجل البصمات القديمة (السنابات ما تعيشش أكثر من 24 ساعة أصلًا)
KEEP_DAYS = int(os.environ.get("UPLOAD_LOG_KEEP_DAYS", "30"))

_hash_cache = {}


def file_hash(path):
    path = Path(path)
    if path not in _hash_cache:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        _hash_cache[path] = digest.hexdigest()
    return _hash_cache[path]


def load():
    try:
        data = json.loads(LOG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data):
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = LOG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(LOG_PATH)  # كتابة آمنة: ما يتخربش السجل إذا طاح البرنامج في النص


def prune(data):
    limit = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    for entries in data.values():
        for key in [k for k, v in entries.items() if v.get("at", "") < limit]:
            del entries[key]
    return data


class UploadLog:
    """سجل وجهة وحدة (مثلًا telegram). sources(path) يرجع السنابات اللي فيها المقطع."""

    def __init__(self, destination, sources):
        self.destination = destination
        self.sources = sources
        self.data = prune(load())
        self.entries = self.data.setdefault(destination, {})

    def hashes(self, path):
        sources = self.sources(Path(path)) or [Path(path)]  # احتياط: بصمة الملف نفسو
        return [file_hash(source) for source in sources]

    def is_done(self, path):
        return all(h in self.entries for h in self.hashes(path))

    def mark_done(self, path, date_str, ref=""):
        now = datetime.now(timezone.utc).isoformat()
        for h in self.hashes(path):
            self.entries[h] = {"date": date_str, "file": Path(path).name, "ref": ref, "at": now}
        save(self.data)

    def pending(self, paths, log):
        """يرجع غير المقاطع اللي ما تبعثوش، ويكتب في الـ log اللي تفاتو."""
        result = []
        for path in paths:
            if self.is_done(path):
                log(f"⏭️ {Path(path).name}: تبعث من قبل لـ {self.destination}، نفوتوه.")
            else:
                result.append(path)
        return result


def chunk_sources(raw_dir, chunk_size):
    """يعاود يحسب كل merged_N.mp4 من أي سنابات تصنع (نفس منطق merge_videos.py)."""
    sys.path.insert(0, str(REPO_ROOT))
    from merge_videos import get_video_files

    videos = [Path(p) for _, p in get_video_files(str(raw_dir))]
    chunks = {f"merged_{i // chunk_size + 1}.mp4": videos[i:i + chunk_size]
              for i in range(0, len(videos), chunk_size)}

    def sources(path):
        if path.name == "merged_all.mp4":
            return videos
        return chunks.get(path.name, [])

    return sources
