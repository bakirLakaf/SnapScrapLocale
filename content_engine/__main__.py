"""تشغيل يدوي (للتجربة على الـPC):

    python -m content_engine "مجلد السنابات" [--out مجلد_المقاطع] [--date 2026-12-14] [--max 5]

يطلّع clip_01.mp4 + clip_01.txt ... في مجلد المقاطع (الافتراضي: <مجلد السنابات>/clips).
"""
import argparse
import sys
from datetime import date
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

try:  # ملف .env في جذر المشروع (اختياري)
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass


def main():
    parser = argparse.ArgumentParser(description="المونتاج الذكي لسنابات النهار")
    parser.add_argument("raw_dir", help="مجلد السنابات الخام (1.mp4، 2.mp4 ...)")
    parser.add_argument("--out", help="وين نحطو المقاطع (الافتراضي: raw_dir/clips)")
    parser.add_argument("--date", default=date.today().isoformat(), help="تاريخ السنابات")
    parser.add_argument("--max", type=int, help="أكبر عدد مقاطع")
    args = parser.parse_args()

    # الباكاج تقرا الإعدادات قبل ما نقراو .env → نعاودو نقراوهم
    import importlib

    from content_engine import config

    importlib.reload(config)
    if args.max:
        config.MAX_CLIPS = args.max
    raw_dir = Path(args.raw_dir.strip().strip('"'))
    if not raw_dir.is_dir():
        sys.exit(f"❌ المجلد ماهوش كاين: {raw_dir}")
    out_dir = Path(args.out) if args.out else raw_dir / "clips"

    from content_engine import build_clips

    result = build_clips(raw_dir, out_dir, args.date, log=lambda m: print(m, flush=True))
    if not result.clips:
        sys.exit("⚠️ ما طلع حتى مقطع.")
    print(f"\n📂 المقاطع في: {out_dir.resolve()}")


if __name__ == "__main__":
    main()
