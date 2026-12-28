#!/usr/bin/env python3
"""
connect_youtube.py — ربط قناتك على يوتيوب (أداة محلية، تُشغَّل على جهازك فقط).

لكل ملف webapp/client_secrets/client_secret_<N>.json يفتح المتصفح لتسجيل الدخول،
ثم يتأكد أن القناة المختارة هي CHANNEL_ID ويحفظ التوكن في:
    stories/tokens/token_<N>_<CHANNEL_ID>.json
كل ملف أسرار = مشروع Google مستقل = حصة رفع يومية مستقلة، لذا اربط القناة نفسها بكل ملف.

الاستخدام (من جذر المشروع):
    python railway_dari_bot/connect_youtube.py          # كل ملفات الأسرار
    python railway_dari_bot/connect_youtube.py 11 12    # ملفات محددة فقط
    python railway_dari_bot/connect_youtube.py --channel UCxxxx   # قناة أخرى (مثلاً قناة يوتيوب 2)
ثم: python railway_dari_bot/seed_tokens.py  ثم ضع الناتج في سر GitHub باسم TOKENS_BUNDLE.
"""
import os
import sys
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

# استخدم مخزن شهادات ويندوز (يلزم مع برامج تفحص HTTPS مثل Avast Web Shield): pip install truststore
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

from google_auth_oauthlib.flow import InstalledAppFlow  # noqa: E402
from googleapiclient.discovery import build  # noqa: E402

from webapp.youtube_service import (  # noqa: E402
    SCOPES, _get_client_secrets, _get_token_for_secret, load_token_health, save_token_health,
)

CHANNEL_ID = os.environ.get("CHANNEL_ID", "UCg5d06i5nWe5FihOOilC-Kg")


def connect(secret_path):
    print(f"\n🔑 {secret_path.name}: سيفتح المتصفح — اختر قناة {CHANNEL_ID} ووافق على الصلاحيات.")
    flow = InstalledAppFlow.from_client_secrets_file(str(secret_path), SCOPES)
    # prompt=consent يضمن refresh_token جديداً حتى لو سبق الربط
    creds = flow.run_local_server(port=0, prompt="consent")

    items = build("youtube", "v3", credentials=creds).channels().list(
        part="id,snippet", mine=True).execute().get("items", [])
    if not items:
        print("❌ هذا الحساب ليست له قناة يوتيوب. لم يُحفظ شيء.")
        return False
    ch_id, title = items[0]["id"], items[0]["snippet"]["title"]
    if ch_id != CHANNEL_ID:
        print(f"❌ اخترت قناة «{title}» ({ch_id}) وليست القناة المطلوبة {CHANNEL_ID}. لم يُحفظ التوكن.")
        print("   إن كانت هذه قناتك فعلاً: اضبط CHANNEL_ID بمعرّفها هنا وفي .github/workflows/daily_snap.yml ثم أعد التشغيل.")
        return False

    token_path = _get_token_for_secret(ch_id, None, secret_path)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    health = load_token_health()
    health.pop(token_path.name, None)  # توكن جديد: امسح أي حالة invalid/cooldown قديمة
    save_token_health(health)
    print(f"✅ رُبطت قناة «{title}» → {token_path.relative_to(REPO_ROOT)}")
    return True


def main():
    global CHANNEL_ID
    args = sys.argv[1:]
    if "--channel" in args:  # قناة أخرى غير قناة ضاري (مثلاً YOUTUBE2_CHANNEL_ID)
        i = args.index("--channel")
        if i + 1 >= len(args):
            print("❌ اكتب معرّف القناة بعد --channel (يبدا بـ UC).")
            sys.exit(1)
        CHANNEL_ID = args[i + 1].strip()
        del args[i:i + 2]
    print(f"📺 القناة المطلوبة: {CHANNEL_ID}")
    secrets = _get_client_secrets()
    wanted = set(args)
    if wanted:
        secrets = [s for s in secrets if s.stem.replace("client_secret_", "") in wanted]
    if not secrets:
        print("❌ لا توجد ملفات client_secret في webapp/client_secrets (أو لا تطابق الأرقام المطلوبة).")
        sys.exit(1)

    ok = 0
    for s in secrets:
        try:
            ok += connect(s)
        except Exception as e:  # مشروع معطّل/محذوف لا يوقف بقية المشاريع
            print(f"❌ {s.name}: {e}")
    print(f"\n📊 رُبطت القناة بـ {ok} من {len(secrets)} ملف أسرار.")
    if ok:
        print("📋 التالي: python railway_dari_bot/seed_tokens.py ثم ضع الناتج في سر GitHub باسم TOKENS_BUNDLE.")
        print("   (seed_tokens يجمع توكنات القناة الأولى + القناة 2 إذا YOUTUBE2_CHANNEL_ID مكتوب في البيئة ولا بعد الأمر)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
