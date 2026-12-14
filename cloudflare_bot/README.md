# بوت تيليغرام تاع SnapScrap (Cloudflare Worker)

بوت يقبل أوامر من تيليغرام ويتحكم في GitHub Actions. يخدم 24/7 مجانًا على Cloudflare،
بلا ما يبقى الحاسوب شاعل.

| الأمر | واش يدير |
|---|---|
| `/run` | يشعّل workflow (تختار: تيليغرام، يوتيوب، ولا 🔁 عاود ابعث مقاطع اليوم) |
| `/status` | واش راهو يخدم درك + آخر نتيجة لكل workflow |
| `/history` | آخر 10 تشغيلات (🕒 مبرمج · 👆 يدوي) |
| `/cancel` | يوقّف تشغيل راهو يخدم |
| `/help` | قائمة الأوامر |

البوت يجاوب **غير عليك** (OWNER_CHAT_ID). أي واحد آخر يكتبلو يقولو «هذا البوت خاص».

## التركيب (مرة وحدة)

### 1. توكن GitHub للبوت
github.com/settings/personal-access-tokens/new
- Repository access ← Only select ← `SnapScrapLocale`
- Permissions ← **Actions: Read and write** (Metadata تتزاد وحدها)
- Generate ← انسخو

### 2. Worker في Cloudflare
1. ادخل لـ dash.cloudflare.com (اعمل حساب مجاني إذا ما عندكش).
2. **Workers & Pages** ← **Create** ← **Create Worker** ← سمّيه `snapscrap-bot` ← **Deploy**.
3. **Edit code** ← امسح كلش والصق محتوى `worker.js` ← **Deploy**.

### 3. المتغيرات
في الـ Worker: **Settings** ← **Variables and Secrets** ← **Add**:

| Name | Type | Value |
|---|---|---|
| `BOT_TOKEN` | Secret | توكن البوت من BotFather |
| `OWNER_CHAT_ID` | Secret | الرقم تاعك (نفس `TELEGRAM_CHAT_ID`) |
| `GITHUB_TOKEN` | Secret | التوكن تاع الخطوة 1 |
| `WEBHOOK_SECRET` | Secret | كلمة عشوائية طويلة، حروف وأرقام برك (مثال: `snap8Kq2xLm93Pw`) |
| `REPO` | Text | `bakirLakaf/SnapScrapLocale` |

اضغط **Deploy** من بعد.

### 4. ربط تيليغرام بالبوت
افتح في المتصفح (بدّل الرابط والكلمة):

```
https://snapscrap-bot.<اسمك>.workers.dev/setup?key=WEBHOOK_SECRET
```

إذا شفت «✅ الـ webhook تركّب» روح لتيليغرام واكتب `/help`.

## مشاكل محتملة

| المشكل | الحل |
|---|---|
| البوت ما يجاوبش | عاود افتح رابط `/setup`، وتأكد من `BOT_TOKEN` |
| «هذا البوت خاص» وأنت مولاه | `OWNER_CHAT_ID` غالط، جيبو من `@userinfobot` |
| `GitHub 403` | التوكن ما عندوش **Actions: Read and write**، ولا ماهوش على هذا الـ repo |
| `GitHub 404` | `REPO` مكتوب غالط، ولا ملف الـ workflow ماهوش في `main` |
| `GitHub 401` | التوكن فاتت مدتو، اعمل واحد جديد وبدّلو |

## التعديل
- **زيد workflow للقائمة:** بدّل `WORKFLOWS` في أول `worker.js`.
- **غيّر النصوص:** راهم كامل في `HELP` والدوال `statusText` و `historyText`.
