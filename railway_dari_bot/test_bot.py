#!/usr/bin/env python3
"""اختبار سريع بدون إنترنت ولا توكنات حقيقية:  python railway_dari_bot/test_bot.py"""
import base64
import io
import json
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import google.oauth2.credentials as gcreds  # noqa: E402
import googleapiclient.discovery as gdisc  # noqa: E402

import webapp.youtube_service as ys  # noqa: E402
import auto_dari  # noqa: E402

tmp = Path(tempfile.mkdtemp())
ys.get_token_health_file = lambda user_id=None: tmp / "token_health.json"


# 1. التوكن الذي يخص قناة أخرى يُرفض، وتوكن القناة الصحيحة يُقبل
class FakeCreds:
    valid = True


class FakeYouTube:
    builds = 0

    def __init__(self, owner):
        self.owner = owner
        FakeYouTube.builds += 1

    def channels(self):
        return self

    def list(self, **kw):
        return self

    def execute(self):
        return {"items": [{"id": self.owner}]}


gcreds.Credentials.from_authorized_user_info = staticmethod(lambda data, scopes: FakeCreds())
token = tmp / "token_99_UCmine.json"
token.write_text(json.dumps({"refresh_token": "fake"}))

gdisc.build = lambda *a, **k: FakeYouTube("UCother")
svc, err = ys.get_youtube_service(channel_id="UCmine", token_path_override=token)
assert svc is None and "another channel" in err, err
assert FakeYouTube.builds == 1, "must not retry the same token with every client secret"

gdisc.build = lambda *a, **k: FakeYouTube("UCmine")
svc, err = ys.get_youtube_service(channel_id="UCmine", token_path_override=token)
assert svc is not None and err is None, err

# 2. الحزمة تستبدل التوكن القديم على الـ Volume وتمسح حالته invalid
auto_dari.TOKENS_DIR = tmp / "tokens"
auto_dari.CLIENT_SECRETS_DIR = tmp / "client_secrets"
auto_dari.TOKENS_DIR.mkdir()
(auto_dari.TOKENS_DIR / "token_99_UCmine.json").write_text("OLD")
ys.save_token_health({"token_99_UCmine.json": {"status": "invalid"}})
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tar:
    data = b"NEW"
    info = tarfile.TarInfo("tokens/token_99_UCmine.json")
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))
auto_dari.os.environ["TOKENS_BUNDLE"] = base64.b64encode(buf.getvalue()).decode()
auto_dari.restore_tokens_bundle()
assert (auto_dari.TOKENS_DIR / "token_99_UCmine.json").read_text() == "NEW"
assert "token_99_UCmine.json" not in ys.load_token_health()


# 3. يوم السنابات ثابت حتى لو تأخر cron بعد منتصف الليل؛ الطويل 00:30، وأول شورت 08:00 اليوم التالي
def frozen_at(day, hour, minute):
    class FrozenDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, day, hour, minute, tzinfo=auto_dari.ALGERIA_TZ).astimezone(tz)
    return FrozenDT


auto_dari.datetime = frozen_at(3, 23, 30)
assert auto_dari.snap_date_str() == "2026-12-03"
auto_dari.datetime = frozen_at(4, 0, 40)  # تأخّر 70 دقيقة
assert auto_dari.snap_date_str() == "2026-12-03"
long_at, _ = auto_dari.compute_publish_at("2026-12-03")
assert long_at == "2026-12-03T23:30:00Z", long_at  # 00:30 الجزائر = 23:30 UTC
auto_dari.PUBLISH_HOUR_DZ, auto_dari.PUBLISH_MINUTE_DZ = 23, 0
assert auto_dari.compute_publish_at("2026-12-03")[0] == "2026-12-03T22:00:00Z"  # 23:00 نفس اليوم
shorts_base, first_dz = auto_dari.compute_shorts_publish_at("2026-12-03")
assert first_dz.strftime("%Y-%m-%d %H:%M") == "2026-12-04 08:00", first_dz

print("✅ كل الاختبارات نجحت")
