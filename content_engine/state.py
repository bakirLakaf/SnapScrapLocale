"""الحالة بين التشغيلات (مجلد state/ يتحفظ في كاش GitHub Actions):

- transcripts/<بصمة>.json : كلام كل سناب (إذا عاودت التشغيل ما نعاودوش Whisper).
- state.json → picks      : اختيارات كل نهار (إعادة التشغيل تعطي نفس المقاطع → ما يتعاودش الإرسال).
- state.json → episodes   : رقم الحلقة تاع كل مقطع (يبقى ثابت ويطلع مع كل مقطع جديد).
"""
import json
import time
from pathlib import Path

from . import config
from .pick import Clip, Part

KEEP_DAYS = 10
KEEP_PICK_DATES = 10


class State:
    def __init__(self, root=None):
        self.root = Path(root or config.STATE_DIR)
        self.file = self.root / "state.json"
        self.tdir = self.root / "transcripts"
        try:
            self.data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("episode", 0)
        self.data.setdefault("episodes", {})
        self.data.setdefault("picks", {})

    # ── الكلام ──
    def get_transcript(self, sha):
        try:
            return json.loads((self.tdir / f"{sha}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def save_transcript(self, sha, segments):
        self.tdir.mkdir(parents=True, exist_ok=True)
        (self.tdir / f"{sha}.json").write_text(json.dumps(segments, ensure_ascii=False), encoding="utf-8")

    # ── الاختيارات ──
    def get_picks(self, date_str, snaps):
        saved = self.data["picks"].get(date_str)
        if not saved:
            return None
        by_sha = {s.sha: s.idx for s in snaps}

        def part(p):
            if not p or p.get("sha") not in by_sha:
                raise KeyError
            return Part(by_sha[p["sha"]], p["start"], p["end"])

        clips = []
        try:
            for item in saved:
                data = dict(item)
                parts = [part(p) for p in data.pop("parts")]
                hook = part(data.pop("hook")) if data.get("hook") else None
                data.pop("hook", None)
                clips.append(Clip(parts=parts, hook=hook, **data))
        except (KeyError, TypeError):
            return None  # السنابات تبدّلو → نعاودو نختارو
        return clips or None

    def save_picks(self, date_str, clips, snaps):
        sha_of = {s.idx: s.sha for s in snaps}

        def part(p):
            return {"sha": sha_of[p.snap], "start": p.start, "end": p.end} if p else None

        items = []
        for clip in clips:
            data = clip.to_dict()
            data["parts"] = [part(p) for p in clip.parts]
            data["hook"] = part(clip.hook)
            items.append(data)
        self.data["picks"][date_str] = items

    # ── رقم الحلقة ──
    def episode_for(self, key):
        episodes = self.data["episodes"]
        if key not in episodes:
            self.data["episode"] += 1
            episodes[key] = self.data["episode"]
        return episodes[key]

    # ── الحفظ والتنظيف ──
    def save(self):
        self._prune()
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.file)

    def _prune(self):
        picks = self.data["picks"]
        for date_str in sorted(picks)[:-KEEP_PICK_DATES]:
            del picks[date_str]
        episodes = self.data["episodes"]
        if len(episodes) > 500:
            for key in sorted(episodes, key=episodes.get)[:-500]:
                del episodes[key]
        if self.tdir.is_dir():
            limit = time.time() - KEEP_DAYS * 86400
            for path in self.tdir.glob("*.json"):
                try:
                    if path.stat().st_mtime < limit:
                        path.unlink()
                except OSError:
                    pass
