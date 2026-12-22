"""البوت 2: يقرا الحسابات من BOT2_SETTINGS (GitHub Variable، يكتبها بوت Cloudflare) ويحضّر الـ matrix.

BOT2_SETTINGS = {"hour": 23, "accounts": [{"user": "xxx", "name": "الاسم", "origin": "سعودي"}]}
WANTED = "all" ولا يوزرات مفرّقين بفاصلة (زر /run في البوت 2).
"""
import json
import os
import re

USER_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,29}$")


def entry(account):
    user = str(account.get("user", "")).strip().lower().lstrip("@")
    if not USER_RE.match(user):
        return None
    name = " ".join(str(account.get("name") or user).split())[:40] or user
    origin = str(account.get("origin") or "سعودي").strip()[:20] or "سعودي"
    dialect = f"ال{origin}ة" if origin.endswith("ي") else origin
    tag = re.sub(r"[^\w]+", "_", name).strip("_") or user
    return {
        "user": user,
        "name": name,
        "origin": origin,
        "series": f"يوميات {name}",
        "hashtags": f"#{tag} #سنابات #fyp",
        "whisper_prompt": f"سوالف باللهجة {dialect} بين {name} وربعه.",
        "context": f"يوميات وسوالف {name} مع ربعه",
    }


def main():
    try:
        settings = json.loads(os.environ.get("SETTINGS") or "{}")
    except ValueError:
        print("::warning::BOT2_SETTINGS ماهوش JSON صالح.")
        settings = {}
    accounts = [e for e in (entry(a) for a in settings.get("accounts", []) if isinstance(a, dict)) if e]
    wanted = {w.strip().lower().lstrip("@") for w in (os.environ.get("WANTED") or "all").split(",") if w.strip()}
    if wanted and "all" not in wanted:
        accounts = [a for a in accounts if a["user"] in wanted]
    seen, unique = set(), []
    for a in accounts:
        if a["user"] not in seen:
            seen.add(a["user"])
            unique.append(a)
    print(f"الحسابات: {', '.join(a['user'] for a in unique) or '(والو)'}")
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a", encoding="utf-8") as out:
        out.write(f"matrix={json.dumps(unique, ensure_ascii=False)}\n")
        out.write(f"count={len(unique)}\n")


if __name__ == "__main__":
    main()
