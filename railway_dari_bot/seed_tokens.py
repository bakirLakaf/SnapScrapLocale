#!/usr/bin/env python3
"""
seed_tokens.py — أداة محلية (تُشغَّل على جهازك فقط).

تضغط كل توكنات اليوتيوب وملفات الأسرار في حزمة tar.gz مرمّزة base64،
ثم تطبعها / تحفظها في ملف لتضعها في سر GitHub Actions باسم TOKENS_BUNDLE.

الاستخدام:
    python railway_dari_bot/seed_tokens.py
    python railway_dari_bot/seed_tokens.py UCxxxx      # + توكنات قناة يوتيوب 2
    # → يُنشئ railway_dari_bot/tokens_bundle.txt  (انسخ محتواه إلى TOKENS_BUNDLE)

يشمل:
    stories/tokens/*_<CHANNEL_ID>.json → tokens/   (توكنات قناتك فقط)
    + توكنات القنوات المكتوبة بعد الأمر ولا في YOUTUBE2_CHANNEL_ID
    webapp/client_secrets/*.json       → client_secrets/
"""
import base64
import io
import os
import sys
import tarfile
from pathlib import Path

# إصلاح طباعة Unicode على كونسول ويندوز
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

REPO_ROOT = Path(__file__).resolve().parent.parent
TOKENS_DIR = REPO_ROOT / "stories" / "tokens"
CLIENT_SECRETS_DIR = REPO_ROOT / "webapp" / "client_secrets"
OUTPUT = Path(__file__).resolve().parent / "tokens_bundle.txt"
CHANNEL_ID = os.environ.get("CHANNEL_ID", "UCg5d06i5nWe5FihOOilC-Kg")


def add_dir(tar, src_dir: Path, arc_prefix: str, pattern: str = "*.json"):
    count = 0
    if not src_dir.exists():
        print(f"⚠️ غير موجود: {src_dir}")
        return 0
    for p in sorted(src_dir.glob(pattern)):
        if not p.is_file():
            continue
        tar.add(str(p), arcname=f"{arc_prefix}/{p.name}")
        count += 1
    return count


def main():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        channels = [CHANNEL_ID] + [c for c in sys.argv[1:] + [os.environ.get("YOUTUBE2_CHANNEL_ID", "")]
                                   if c.strip() and c.strip() != CHANNEL_ID]
        n_tokens = 0
        for channel in dict.fromkeys(c.strip() for c in channels):
            found = add_dir(tar, TOKENS_DIR, "tokens", f"*_{channel}.json")
            print(f"   📺 {channel}: {found} توكن")
            n_tokens += found
        n_secrets = add_dir(tar, CLIENT_SECRETS_DIR, "client_secrets")

    if n_tokens == 0:
        print(f"❌ لا توجد توكنات للقناة {CHANNEL_ID}. شغّل أولاً: python railway_dari_bot/connect_youtube.py")
        return

    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    OUTPUT.write_text(encoded, encoding="utf-8")

    size_kb = len(encoded) / 1024
    print(f"✅ تم تجميع {n_tokens} توكن + {n_secrets} ملف أسرار.")
    print(f"   الحجم المرمّز: {size_kb:.1f} KB")
    print(f"   حُفظ في: {OUTPUT}")
    print()
    print("📋 الخطوة التالية:")
    print("   من مجلد المشروع في PowerShell:")
    print("   Get-Content railway_dari_bot/tokens_bundle.txt | gh secret set TOKENS_BUNDLE")
    print("   (أو: GitHub → Settings → Secrets and variables → Actions → New repository secret)")
    print("   ⚠️ لا ترفع tokens_bundle.txt إلى git (مضاف إلى .gitignore).")


if __name__ == "__main__":
    main()
