/**
 * بوت تيليغرام تاع SnapScrap — يخدم على Cloudflare Workers (مجاني، 24/7).
 *
 * الأوامر:
 *   /run      تشعل workflow (تيليغرام، يوتيوب، ولا 🔁 عاود ابعث مقاطع اليوم)
 *   /status   واش راهو يخدم درك + آخر نتيجة لكل workflow
 *   /history  آخر 10 تشغيلات (السجل)
 *   /cancel   توقف تشغيل راهو يخدم
 *   /youtube2 تربط قناة يوتيوب 2 من التيليفون (روابط Google، ومن بعد تبعث رابط localhost)
 *   /help     قائمة الأوامر
 *
 * التشغيل الليلي: Cron Trigger في Cloudflare (Settings ← Trigger events) بـ `0 1 * * *`
 * = 02:00 الجزائر. يشعّل يوتيوب + تيليغرام في الوقت بالضبط (GitHub schedule يتأخر ساعات).
 *
 * المتغيرات (Settings ← Variables and Secrets في Cloudflare):
 *   BOT_TOKEN       توكن البوت من BotFather            (Secret)
 *   OWNER_CHAT_ID   الرقم تاعك، البوت يجاوب عليك برك   (Secret)
 *   GITHUB_TOKEN    توكن GitHub بصلاحية Actions (+ Variables للبوت 2)  (Secret)
 *   WEBHOOK_SECRET  كلمة سر عشوائية تحمي الـ webhook   (Secret)
 *   REPO            bakirLakaf/SnapScrapLocale          (Text)
 *   BOT2_TOKEN      توكن البوت 2 (عدة حسابات Snapchat)  (Secret، اختياري)
 *
 * البوت 2: نفس الـ worker، webhook ثاني (/webhook2). تركّبو مرة وحدة:
 *   https://<worker>/setup2?key=WEBHOOK_SECRET
 * الحسابات والوقت يتحفظو في GitHub Variable اسمها BOT2_SETTINGS.
 * باش يتشعل في الوقت اللي تختارو بـ /time، الـ Cron لازم يكون كل ساعة: `0 * * * *`
 * (تشغيل ضاري يبقى على 02:00 برك).
 */

const WORKFLOWS = {
  telegram: { file: "daily_telegram.yml", label: "📨 تيليغرام (الشورتس)" },
  // للتجربة: يعاود يختار ويبعث مقاطع اليوم حتى لو تبعثو من قبل (الخانة force في الـ workflow)
  telegram_force: {
    file: "daily_telegram.yml", label: "🔁 تيليغرام: عاود ابعث مقاطع اليوم", inputs: { force: "true" },
  },
  youtube: { file: "daily_snap.yml", label: "▶️ يوتيوب (الرفع)" },
};

// اللي يتشعلو وحدهم كل ليلة 02:00 (زر 🔁 يدوي برك، ما يدخلش هنا)
const NIGHTLY = ["telegram", "youtube"];
const NIGHTLY_UTC_HOUR = 1; // = 02:00 الجزائر

// زر «📲 ابعثو لتيك توك» تحت كل مقطع → يشعل هذا الـ workflow (مقطع واحد)
const TIKTOK_ONE = { file: "tiktok_send.yml", label: "📲 تيك توك (مقطع واحد)" };
// زر «▶️ ابعث ليوتيوب» تحت فيديو من عندك → يرفعو لقناة يوتيوب 2 (مقطع واحد)
const YT2_ONE = { file: "yt2_send.yml", label: "▶️ يوتيوب 2 (مقطع واحد)" };

// تبعث فيديو (ولا رابط) للبوت → يتعدّل كامل بلا قص ويرجعلك بزر تيك توك
const MANUAL = { file: "manual_clip.yml", label: "🎞️ فيديو من عندك" };
const BOT_API_LIMIT = 20 * 1024 * 1024;
const FORCE_WORD = /(^|\s)(عاود|force)(?=[\s.,!?؟،]|$)/gi;  // «عاود» وحدها (حتى مع نقطة ولا فاصلة)

// ربط قناة يوتيوب 2 من التيليفون: /youtube2 ← روابط Google، ومن بعد تبعث رابط http://localhost…
const YT2_CONNECT = { file: "yt2_connect.yml", label: "📺 ربط يوتيوب 2" };
const LOCALHOST_LINK = /https?:\/\/(localhost|127\.0\.0\.1)[:/]\S*/i;

const COMMANDS = [
  { command: "menu", description: "القائمة بالأزرار" },
  { command: "run", description: "شعّل workflow" },
  { command: "status", description: "واش راهو يخدم درك" },
  { command: "history", description: "آخر 10 تشغيلات" },
  { command: "cancel", description: "وقّف تشغيل راهو يخدم" },
  { command: "youtube2", description: "اربط قناة يوتيوب 2 من التيليفون" },
  { command: "help", description: "قائمة الأوامر" },
];

const HELP = [
  "🤖 بوت SnapScrap",
  "",
  "/run — شعّل workflow (تيليغرام، يوتيوب، ولا 🔁 عاود ابعث مقاطع اليوم)",
  "/status — واش راهو يخدم درك وآخر نتيجة",
  "/history — آخر 10 تشغيلات",
  "/cancel — وقّف تشغيل راهو يخدم",
  "/youtube2 — اربط قناة يوتيوب 2 من التيليفون (بلا حاسوب)",
  "",
  "📲 تحت كل مقطع زر «ابعثو لتيك توك»: يبعثو لصندوق تيك توك وحدو.",
  "🎞️ ابعثلي فيديو تاع ضاري (ولا رابطو): نعدّلو كامل بلا قص ونرجّعهولك",
  "   بزوج أزرار تحتو: «📲 ابعث لتيك توك» و«▶️ ابعث ليوتيوب» (القناة 2).",
  "   اكتب في الوصف ملاحظة للعنوان إذا حبيت، و«عاود» باش نعاودو فيديو تبعث من قبل.",
  "🌙 كل ليلة 02:00 نشعّل يوتيوب + تيليغرام وحدي.",
  "📋 التقرير الكامل تاع كل تشغيل يجيك هنا وحدو كي يكمل.",
].join("\n");

// ── القائمة بالأزرار ──────────────────────────────────────────────────────
const MENU_TEXT = [
  "🤖 بوت SnapScrap",
  "اختار من الأزرار، ولا ابعثلي فيديو تاع ضاري (ولا رابطو) ونعدّلوه.",
].join("\n");

const MENU = {
  inline_keyboard: [
    [{ text: "🚀 شعّل خدمة", callback_data: "m:run" }],
    [{ text: "📊 الحالة", callback_data: "m:status" }, { text: "📜 السجل", callback_data: "m:history" }],
    [{ text: "🛑 وقّف تشغيل", callback_data: "m:cancel" }, { text: "📺 ربط يوتيوب 2", callback_data: "m:yt2" }],
    [{ text: "🎞️ كيفاش نبعث فيديو", callback_data: "m:video" }, { text: "❓ الأوامر", callback_data: "m:help" }],
  ],
};

const BACK = { text: "🏠 القائمة", callback_data: "m:menu" };

const VIDEO_HELP = [
  "🎞️ فيديو من عندك",
  "",
  "1. ابعثلي فيديو تاع ضاري (من الجاليري) ولا رابطو (فيسبوك، يوتيوب، تيك توك...).",
  "2. نعدّلوه كامل بلا قص: عنوان، ترجمة، وبداية قوية. يرجعلك بعد 3 حتى 10 دقايق.",
  "3. تحتو زوج أزرار: «📲 ابعث لتيك توك» و«▶️ ابعث ليوتيوب» (القناة 2، باللوغو، في أقرب وقت فارغ).",
  "",
  "✍️ في الوصف (Add a caption) تقدر تكتب:",
  "• ملاحظة للعنوان (مثلًا: مقلب الشطة في القهوة).",
  "• «عاود» باش نعاودو المونتاج تاع فيديو تبعث من قبل.",
  "🔁 ولا اضغط «عاود المونتاج» تحت الرسالة اللي تقول «تعدّل من قبل».",
  "",
  "ℹ️ فيديو فوق 20 MB يلزمو TELEGRAM_API_ID و TELEGRAM_API_HASH في GitHub Secrets.",
].join("\n");

function runKeyboard() {
  return {
    inline_keyboard: [
      ...Object.entries(WORKFLOWS).map(([key, wf]) => [{ text: wf.label, callback_data: `run:${key}` }]),
      [BACK],
    ],
  };
}

function refreshKeyboard(view) {
  return { inline_keyboard: [[{ text: "🔄 حدّث", callback_data: `m:${view}` }, BACK]] };
}

export default {
  // التشغيل الليلي (Cron Trigger)
  async scheduled(event, env, ctx) {
    const hourUtc = new Date(event.scheduledTime || Date.now()).getUTCHours();
    // ضاري: 02:00 الجزائر برك (حتى لو الـ Cron ولّى كل ساعة)
    if (hourUtc === NIGHTLY_UTC_HOUR) ctx.waitUntil(nightlyRun(env));
    // البوت 2: في الساعة اللي اخترتها بـ /time
    if (env.BOT2_TOKEN) ctx.waitUntil(bot2Scheduled(env, hourUtc).catch(() => null));
  },

  async fetch(request, env) {
    const url = new URL(request.url);

    // تركيب الـ webhook مرة وحدة: افتح https://<worker>/setup?key=WEBHOOK_SECRET
    if (url.pathname === "/setup") {
      if (url.searchParams.get("key") !== env.WEBHOOK_SECRET) {
        return new Response("مفتاح غالط", { status: 403 });
      }
      return new Response(await setup(env, url.origin), {
        headers: { "content-type": "text/plain; charset=utf-8" },
      });
    }

    // البوت 2: https://<worker>/setup2?key=WEBHOOK_SECRET
    if (url.pathname === "/setup2") {
      if (url.searchParams.get("key") !== env.WEBHOOK_SECRET) {
        return new Response("مفتاح غالط", { status: 403 });
      }
      if (!env.BOT2_TOKEN) return new Response("❌ زيد BOT2_TOKEN في Cloudflare (Secret) قبل.", { status: 400 });
      return new Response(await setup2(env, url.origin), {
        headers: { "content-type": "text/plain; charset=utf-8" },
      });
    }

    const isBot2 = url.pathname === "/webhook2";
    if (request.method !== "POST" || (url.pathname !== "/webhook" && !isBot2)) {
      return new Response("SnapScrap bot ✅");
    }
    // نتأكدو بلي الطلب جاي من تيليغرام صح
    if (request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET) {
      return new Response("forbidden", { status: 403 });
    }

    const update = await request.json();
    try {
      if (isBot2) await handleUpdate2(update, env);
      else await handleUpdate(update, env);
    } catch (error) {
      const chatId = update.message?.chat?.id ?? update.callback_query?.message?.chat?.id;
      if (String(chatId) === String(env.OWNER_CHAT_ID)) {
        await tg(env, "sendMessage", { chat_id: chatId, text: `❌ خطأ: ${error.message}` },
          isBot2 ? env.BOT2_TOKEN : env.BOT_TOKEN);
      }
    }
    // ديما نرجعو 200 باش تيليغرام ما يعاودش يبعث نفس الرسالة
    return new Response("ok");
  },
};

// ── تيليغرام ─────────────────────────────────────────────────────────────
async function tg(env, method, body, token = env.BOT_TOKEN) {
  const response = await fetch(`https://api.telegram.org/bot${token}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!data.ok) throw new Error(`تيليغرام: ${data.description}`);
  return data.result;
}

async function setup(env, origin) {
  await tg(env, "setWebhook", {
    url: `${origin}/webhook`,
    secret_token: env.WEBHOOK_SECRET,
    allowed_updates: ["message", "callback_query"],
    drop_pending_updates: true,
  });
  await tg(env, "setMyCommands", { commands: COMMANDS });
  return "✅ الـ webhook تركّب والأوامر تسجّلو. روح لتيليغرام واكتب /help";
}

// ── GitHub ───────────────────────────────────────────────────────────────
async function gh(env, path, options = {}) {
  const response = await fetch(`https://api.github.com/repos/${env.REPO}${path}`, {
    ...options,
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "snapscrap-telegram-bot",
      ...(options.body ? { "content-type": "application/json" } : {}),
    },
  });
  if (!response.ok) {
    let detail = "";
    try { detail = (await response.json()).message || ""; } catch (_) { /* رد فارغ */ }
    throw new Error(`GitHub ${response.status}: ${detail}`);
  }
  const text = await response.text();
  return text ? JSON.parse(text) : null; // 201/202/204 ساعات بلا محتوى
}

async function listRuns(env, count) {
  const data = await gh(env, `/actions/runs?per_page=${Math.max(count, 50)}`);
  // نوريو غير الـ workflows اللي في WORKFLOWS (نخبّيو Pages والقدام اللي تنحّاو)
  const files = [...new Set([...Object.values(WORKFLOWS), TIKTOK_ONE, YT2_ONE, MANUAL, YT2_CONNECT].map((wf) => `.github/workflows/${wf.file}`))];
  return data.workflow_runs.filter((run) => files.includes(run.path));
}

// ── التشغيل الليلي ──────────────────────────────────────────────────────
async function dispatch(env, key) {
  const wf = WORKFLOWS[key];
  const running = (await listRuns(env, 20)).find(
    (run) => run.path?.endsWith(wf.file) && run.status !== "completed",
  );
  if (running) return `⏳ ${wf.label}: راهو يخدم من قبل، ما شعلتوش مرة أخرى.`;
  await gh(env, `/actions/workflows/${wf.file}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ ref: "main", ...(wf.inputs ? { inputs: wf.inputs } : {}) }),
  });
  return `🚀 ${wf.label}: تشعل.`;
}

async function nightlyRun(env) {
  const lines = ["🌙 خدمة الليل بدات"];
  for (const key of NIGHTLY) {
    try {
      lines.push(await dispatch(env, key));
    } catch (error) {
      lines.push(`❌ ${WORKFLOWS[key].label}: ${error.message}`);
    }
  }
  lines.push("", "📋 التقارير يجيوك هنا كي يكملو.");
  await send(env, env.OWNER_CHAT_ID, lines.join("\n"));
}

// ── معالجة الرسائل ──────────────────────────────────────────────────────
async function handleUpdate(update, env) {
  if (update.callback_query) return handleButton(update.callback_query, env);

  const message = update.message;
  if (!message) return;
  const chatId = message.chat.id;
  // البوت يجاوب على مولاه برك
  if (String(chatId) !== String(env.OWNER_CHAT_ID)) {
    return tg(env, "sendMessage", { chat_id: chatId, text: "⛔ هذا البوت خاص." });
  }

  // فيديو من عندك (كفيديو ولا كملف) ← المونتاج
  const media = message.video
    || (String(message.document?.mime_type || "").startsWith("video/") ? message.document : null);
  if (media) return manualVideo(env, message, media);
  if (!message.text) return;
  // الرابط اللي يرجعلك من Google (ربط يوتيوب 2) قبل روابط الفيديو
  const local = message.text.match(LOCALHOST_LINK);
  if (local) return yt2Code(env, message, local[0]);
  const link = message.text.match(/https?:\/\/\S+/);
  if (link && !message.text.startsWith("/")) return manualLink(env, message, link[0]);

  const command = message.text.split(/[\s@]/)[0].toLowerCase();
  switch (command) {
    case "/start":
    case "/menu":
      return send(env, chatId, MENU_TEXT, MENU);
    case "/help":
      return send(env, chatId, HELP, MENU);
    case "/run":
      return send(env, chatId, "واش تحب نشعّل؟", runKeyboard());
    case "/status":
      return send(env, chatId, await statusText(env), refreshKeyboard("status"));
    case "/history":
      return send(env, chatId, await historyText(env), refreshKeyboard("history"));
    case "/cancel":
      return cancelMenu(env, chatId);
    case "/youtube2":
      return yt2Links(env, chatId);
    default:
      return send(env, chatId, "ما فهمتش 🤔 اختار من الأزرار:", MENU);
  }
}

// زر من القائمة: نبدّلو نفس الرسالة (ما نعمّروش الشات)
async function editOrSend(env, chatId, messageId, text, keyboard) {
  try {
    return await tg(env, "editMessageText", {
      chat_id: chatId, message_id: messageId, text: text.slice(0, 4000),
      disable_web_page_preview: true, reply_markup: keyboard,
    });
  } catch (error) {
    if (String(error.message).includes("message is not modified")) return null;
    return send(env, chatId, text, keyboard);
  }
}

async function menuButton(query, env, view) {
  const chatId = query.message.chat.id;
  const messageId = query.message.message_id;
  const answer = (text = "") => tg(env, "answerCallbackQuery", { callback_query_id: query.id, text });
  switch (view) {
    case "menu":
      await answer();
      return editOrSend(env, chatId, messageId, MENU_TEXT, MENU);
    case "help":
      await answer();
      return editOrSend(env, chatId, messageId, HELP, { inline_keyboard: [[BACK]] });
    case "video":
      await answer();
      return editOrSend(env, chatId, messageId, VIDEO_HELP, { inline_keyboard: [[BACK]] });
    case "run":
      await answer();
      return editOrSend(env, chatId, messageId, "واش تحب نشعّل؟", runKeyboard());
    case "status":
    case "history": {
      const text = view === "status" ? await statusText(env) : await historyText(env);
      await answer("🔄");
      return editOrSend(env, chatId, messageId, text, refreshKeyboard(view));
    }
    case "cancel": {
      const view2 = await cancelView(env);
      await answer();
      return editOrSend(env, chatId, messageId, view2.text, view2.keyboard);
    }
    case "yt2":
      await answer("📺");
      return yt2Links(env, chatId);
    default:
      return answer("زر قديم");
  }
}

// ── زر «🔁 عاود المونتاج» (تحت «هاذ الفيديو تعدّل من قبل») ────────────────
async function reEdit(query, env) {
  const original = query.message.reply_to_message;
  const media = original && (original.video
    || (String(original.document?.mime_type || "").startsWith("video/") ? original.document : null));
  const link = original?.text?.match(/https?:\/\/\S+/);
  if (!original || (!media && !link)) {
    return tg(env, "answerCallbackQuery", {
      callback_query_id: query.id, show_alert: true,
      text: "ما لقيتش الفيديو الأصلي. عاود ابعثو واكتب «عاود» في الوصف.",
    });
  }
  await tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "🔁 راهو يتعاود" });
  const { markup } = pressedKeyboard(query, "⏳ راهو يتعاود المونتاج…");
  await tg(env, "editMessageReplyMarkup", {
    chat_id: query.message.chat.id, message_id: query.message.message_id,
    reply_markup: { inline_keyboard: markup },
  }).catch(() => null);
  return media ? manualVideo(env, original, media, true) : manualLink(env, original, link[0], true);
}

async function handleButton(query, env) {
  const chatId = query.message.chat.id;
  if (String(chatId) !== String(env.OWNER_CHAT_ID)) return;
  const [action, value, extra] = query.data.split(":");

  // زر ما يدير والو (مثلاً «✅ وصل لتيك توك»)
  if (action === "noop") {
    return tg(env, "answerCallbackQuery", { callback_query_id: query.id });
  }

  if (action === "tt") return sendClipToTikTok(query, env, value, extra);
  if (action === "y2") return sendClipToYouTube(query, env, value, extra);
  if (action === "m") return menuButton(query, env, value);
  if (action === "rf") return reEdit(query, env);

  if (action === "run") {
    const wf = WORKFLOWS[value];
    // ما نشعلوش زوج مرات نفس الـ workflow في نفس الوقت
    const running = (await listRuns(env, 20)).find(
      (run) => run.path?.endsWith(wf.file) && run.status !== "completed",
    );
    if (running) {
      await tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "راهو يخدم من قبل" });
      return send(env, chatId, `⏳ ${wf.label} راهو يخدم درك.\n${running.html_url}`);
    }
    try {
      await dispatch(env, value);
    } catch (error) {
      if (error.message.startsWith("GitHub 404")) {
        await tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "ماهوش في GitHub" });
        return send(env, chatId,
          `❌ الملف ${wf.file} ماهوش في GitHub (فرع main).\nزيدو في .github/workflows/ ومن بعد عاود /run`);
      }
      throw error;
    }
    await tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "تشعل ✅" });
    return send(env, chatId,
      `🚀 تشعل ${wf.label}\nالتقرير يجيك هنا كي يكمل (${wf.inputs ? "غالبًا 10 حتى 20 دقيقة" : "غالبًا 20 حتى 60 دقيقة"}).`,
      { inline_keyboard: [[{ text: "📊 تتبّع", callback_data: "m:status" }, BACK]] });
  }

  if (action === "cancel") {
    await gh(env, `/actions/runs/${value}/cancel`, { method: "POST" });
    await tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "توقّف" });
    return send(env, chatId, "🛑 طلبت التوقيف. يوقف في ثواني.",
      { inline_keyboard: [[{ text: "📊 الحالة", callback_data: "m:status" }, BACK]] });
  }
}

// ── زر «📲 ابعثو لتيك توك» ─────────────────────────────────────────────
// الأزرار تحت الفيديو: نبدّلو الزر اللي تضغط برك (⏳) ونخليو الباقي (فيديو من عندك فيه زوج).
// keep = نفس الأزرار والزر المضغوط {self: true}: الـ workflow يحط فيه النتيجة ✅ ولا ❌.
function pressedKeyboard(query, label) {
  const rows = query.message?.reply_markup?.inline_keyboard || [];
  const markup = [], keep = [];
  let found = false, count = 0;
  for (const row of rows) {
    const m = [], k = [];
    for (const button of row) {
      if (!button.callback_data) continue;
      count += 1;
      if (!found && button.callback_data === query.data) {
        found = true;
        m.push({ text: label, callback_data: "noop" });
        k.push({ self: true });
      } else {
        m.push({ text: button.text, callback_data: button.callback_data });
        k.push({ text: button.text, callback_data: button.callback_data });
      }
    }
    if (m.length) markup.push(m);
    if (k.length) keep.push(k);
  }
  if (!found) return { markup: [[{ text: label, callback_data: "noop" }]], keep: null };
  // زر واحد (مقاطع الليل): ما نبعثوش keep باش الـ workflow يخدم كيما قبل
  return { markup, keep: count > 1 ? JSON.stringify(keep) : null };
}

async function clipButton(query, env, wf, inputs, waitLabel, toast) {
  const chatId = query.message.chat.id;
  const messageId = query.message.message_id;
  const { markup, keep } = pressedKeyboard(query, waitLabel);
  try {
    await gh(env, `/actions/workflows/${wf.file}/dispatches`, {
      method: "POST",
      body: JSON.stringify({
        ref: "main",
        inputs: { ...inputs, msg: String(messageId), ...(keep ? { keep } : {}) },
      }),
    });
  } catch (error) {
    await tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "ما خدمش" });
    const hint = error.message.startsWith("GitHub 404") || error.message.startsWith("GitHub 422")
      ? `\nالملف ${wf.file} ماهوش في GitHub (فرع main)، ولا قديم. دير Merge للـ PR تاعو.`
      : "";
    return send(env, chatId, `❌ ${error.message}${hint}`);
  }
  await tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: toast });
  // نبدّلو الزر باش تعرف بلي راهو يخدم (الـ workflow يبدّلو ✅ ولا ❌ كي يكمل)
  return tg(env, "editMessageReplyMarkup", {
    chat_id: chatId, message_id: messageId, reply_markup: { inline_keyboard: markup },
  });
}

function validClip(runId, clip) {
  return /^\d+$/.test(runId || "") && /^clip_\d{2}\.mp4$/.test(clip || "");
}

async function sendClipToTikTok(query, env, runId, clip) {
  if (!validClip(runId, clip)) {
    return tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "زر غالط" });
  }
  return clipButton(query, env, TIKTOK_ONE, { run_id: runId, clip },
    "⏳ راهو يتبعث لتيك توك…", "⏳ راهو يتبعث لتيك توك");
}

// ── زر «▶️ ابعث ليوتيوب» (فيديو من عندك) ─────────────────────────────────
async function sendClipToYouTube(query, env, runId, clip) {
  if (!validClip(runId, clip)) {
    return tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "زر غالط" });
  }
  return clipButton(query, env, YT2_ONE, { run_id: runId, clip },
    "⏳ راهو يترفع ليوتيوب…", "⏳ راهو يترفع ليوتيوب 2");
}

async function cancelView(env) {
  const running = (await listRuns(env, 20)).filter((run) => run.status !== "completed");
  if (!running.length) {
    return { text: "✅ ما كان حتى تشغيل راهو يخدم.", keyboard: { inline_keyboard: [[BACK]] } };
  }
  return {
    text: "واش من تشغيل نوقّف؟",
    keyboard: {
      inline_keyboard: [
        ...running.map((run) => [
          { text: `🛑 ${run.name} — ${formatTime(run.created_at)}`, callback_data: `cancel:${run.id}` },
        ]),
        [BACK],
      ],
    },
  };
}

async function cancelMenu(env, chatId) {
  const view = await cancelView(env);
  return send(env, chatId, view.text, view.keyboard);
}

// ── النصوص ──────────────────────────────────────────────────────────────
function statusEmoji(run) {
  if (run.status !== "completed") return "⏳";
  return { success: "✅", failure: "❌", cancelled: "🛑", skipped: "⏭️" }[run.conclusion] || "⚪";
}

function statusWord(run) {
  if (run.status === "queued") return "في الطابور";
  if (run.status !== "completed") return "راهو يخدم";
  return {
    success: "نجح", failure: "طاح", cancelled: "توقّف", skipped: "تفات",
  }[run.conclusion] || run.conclusion;
}

function formatTime(iso) {
  return new Date(iso).toLocaleString("en-GB", {
    timeZone: "Africa/Algiers", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

function duration(run) {
  const start = new Date(run.run_started_at || run.created_at);
  const end = run.status === "completed" ? new Date(run.updated_at) : new Date();
  return `${Math.max(1, Math.round((end - start) / 60000))} د`;
}

function runLine(run) {
  const how = run.event === "schedule" ? "🕒" : "👆";
  return `${statusEmoji(run)} ${run.name}\n    ${how} ${formatTime(run.created_at)} · ${statusWord(run)} · ${duration(run)}\n    ${run.html_url}`;
}

async function statusText(env) {
  const runs = await listRuns(env, 30);
  const running = runs.filter((run) => run.status !== "completed");
  const lines = ["📊 الحالة درك", ""];
  lines.push(running.length ? "⏳ راهم يخدمو:" : "✅ ما كان حتى تشغيل راهو يخدم.");
  running.forEach((run) => lines.push(runLine(run)));
  lines.push("", "🧾 آخر نتيجة لكل workflow:");
  const seen = new Set();
  for (const run of runs) {
    if (run.status !== "completed" || seen.has(run.name)) continue;
    seen.add(run.name);
    lines.push(runLine(run));
  }
  return lines.join("\n");
}

async function historyText(env) {
  const runs = (await listRuns(env, 15)).slice(0, 10);
  if (!runs.length) return "ما كان حتى تشغيل.";
  return ["📜 آخر 10 تشغيلات", "🕒 = مبرمج · 👆 = يدوي", "", ...runs.map(runLine)].join("\n");
}

function send(env, chatId, text, replyMarkup, token = env.BOT_TOKEN) {
  return tg(env, "sendMessage", {
    chat_id: chatId,
    text: text.slice(0, 4000),
    disable_web_page_preview: true,
    ...(replyMarkup ? { reply_markup: replyMarkup } : {}),
  }, token);
}
// ═════════════════════════════════════════════════════════════════════════
// البوت 2: عدة حسابات Snapchat → مونتاج → زر تيك توك (حساب تيك توك الثاني)
// ═════════════════════════════════════════════════════════════════════════
const BOT2_WORKFLOW = { file: "bot2.yml", label: "🤖 البوت 2" };
const SETTINGS_VAR = "BOT2_SETTINGS";
const DEFAULT_HOUR = 3; // 03:00 الجزائر (بعد ضاري باش ما يتزاحموش)
const MAX_ACCOUNTS = 8;
const USER_RE = /^[a-z0-9][a-z0-9._-]{1,29}$/;

const COMMANDS2 = [
  { command: "add", description: "زيد حساب Snapchat" },
  { command: "remove", description: "نحّي حساب" },
  { command: "list", description: "الحسابات والوقت" },
  { command: "time", description: "وقت التشغيل كل نهار" },
  { command: "origin", description: "جنسية/لهجة حساب" },
  { command: "run", description: "شعّل درك" },
  { command: "status", description: "واش راهو يخدم" },
  { command: "cancel", description: "وقّف تشغيل" },
  { command: "help", description: "قائمة الأوامر" },
];

const HELP2 = [
  "🤖 البوت 2 — عدة حسابات Snapchat",
  "",
  "/add يوزر الاسم — زيد حساب (مثلاً: /add dary_1256 ضاري الفلاح)",
  "/remove — نحّي حساب",
  "/list — الحسابات ووقت التشغيل",
  "/time 3 — كل نهار على 03:00 (بتوقيت الجزائر)",
  "/origin يوزر جزائري — لهجة العناوين والترجمة (الافتراضي سعودي)",
  "/run — شعّل درك (الكل ولا حساب واحد)",
  "/status — واش راهو يخدم",
  "/cancel — وقّف تشغيل",
  "",
  "📲 تحت كل مقطع زر يبعثو لحساب تيك توك الثاني.",
  "💡 تيك توك يقبل قريب 5 مقاطع في النهار في الصندوق: اختار الأحسن.",
].join("\n");

function tg2(env, method, body) {
  return tg(env, method, body, env.BOT2_TOKEN);
}

function send2(env, chatId, text, replyMarkup) {
  return send(env, chatId, text, replyMarkup, env.BOT2_TOKEN);
}

async function setup2(env, origin) {
  await tg2(env, "setWebhook", {
    url: `${origin}/webhook2`,
    secret_token: env.WEBHOOK_SECRET,
    allowed_updates: ["message", "callback_query"],
    drop_pending_updates: true,
  });
  await tg2(env, "setMyCommands", { commands: COMMANDS2 });
  return "✅ البوت 2 تركّب. روح لتيليغرام واكتب /help في البوت 2";
}

// ── الإعدادات (GitHub Variable) ─────────────────────────────────────────
function normalizeSettings(raw) {
  const hour = Number.isInteger(raw?.hour) && raw.hour >= 0 && raw.hour < 24 ? raw.hour : DEFAULT_HOUR;
  const accounts = (Array.isArray(raw?.accounts) ? raw.accounts : [])
    .filter((a) => a && USER_RE.test(String(a.user || "")))
    .map((a) => ({ user: String(a.user), name: String(a.name || a.user), origin: String(a.origin || "سعودي") }));
  return { hour, accounts };
}

function variablesHint(error) {
  return error.message.startsWith("GitHub 403")
    ? "\n\n💡 توكن GitHub تاع Cloudflare لازم عندو صلاحية Variables: Read and write (GitHub ← Settings ← Developer settings ← Fine-grained tokens)."
    : "";
}

async function getSettings(env) {
  try {
    const variable = await gh(env, `/actions/variables/${SETTINGS_VAR}`);
    return normalizeSettings(JSON.parse(variable.value || "{}"));
  } catch (error) {
    if (error.message.startsWith("GitHub 404")) return normalizeSettings({});
    if (error instanceof SyntaxError) return normalizeSettings({});
    throw error;
  }
}

async function saveSettings(env, settings) {
  const body = JSON.stringify({ name: SETTINGS_VAR, value: JSON.stringify(settings) });
  try {
    await gh(env, `/actions/variables/${SETTINGS_VAR}`, { method: "PATCH", body });
  } catch (error) {
    if (!error.message.startsWith("GitHub 404")) throw error;
    await gh(env, "/actions/variables", { method: "POST", body });
  }
}

function hourText(hour) {
  return `${String(hour).padStart(2, "0")}:00`;
}

function listText(settings) {
  const lines = [`🗓️ كل نهار على ${hourText(settings.hour)} (الجزائر)`, ""];
  if (!settings.accounts.length) {
    lines.push("ما كان حتى حساب. زيد بـ /add يوزر الاسم");
  } else {
    settings.accounts.forEach((a, i) => lines.push(`${i + 1}. ${a.name} — @${a.user} (${a.origin})`));
  }
  return lines.join("\n");
}

// ── التشغيل ──────────────────────────────────────────────────────────────
async function listRuns2(env, count) {
  const data = await gh(env, `/actions/runs?per_page=${Math.max(count, 50)}`);
  const files = [BOT2_WORKFLOW, TIKTOK_ONE].map((wf) => `.github/workflows/${wf.file}`);
  return data.workflow_runs.filter((run) => files.includes(run.path));
}

async function dispatchBot2(env, accounts, force) {
  const running = (await listRuns2(env, 20)).find(
    (run) => run.path?.endsWith(BOT2_WORKFLOW.file) && run.status !== "completed",
  );
  await gh(env, `/actions/workflows/${BOT2_WORKFLOW.file}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ ref: "main", inputs: { accounts, force: force ? "true" : "false" } }),
  });
  return running ? "⏳ كاين تشغيل راهو يخدم: هذا يستنى حتى يكمل." : "";
}

async function bot2Scheduled(env, hourUtc) {
  const settings = await getSettings(env);
  if (!settings.accounts.length || (hourUtc + 1) % 24 !== settings.hour) return;
  let text;
  try {
    const note = await dispatchBot2(env, "all", false);
    text = `🌙 البوت 2 بدا: ${settings.accounts.length} حسابات.\n${note}\n📋 تقرير كل حساب يجيك هنا كي يكمل.`;
  } catch (error) {
    text = `❌ البوت 2 ما تشعلش: ${error.message}`;
  }
  await send2(env, env.OWNER_CHAT_ID, text.trim());
}

// ── الرسائل ──────────────────────────────────────────────────────────────
async function handleUpdate2(update, env) {
  if (update.callback_query) return handleButton2(update.callback_query, env);
  const message = update.message;
  if (!message?.text) return;
  const chatId = message.chat.id;
  if (String(chatId) !== String(env.OWNER_CHAT_ID)) {
    return tg2(env, "sendMessage", { chat_id: chatId, text: "⛔ هذا البوت خاص." });
  }
  const parts = message.text.trim().split(/\s+/);
  const command = parts[0].split("@")[0].toLowerCase();
  const args = parts.slice(1);

  try {
    switch (command) {
      case "/start":
      case "/help":
        return send2(env, chatId, HELP2);
      case "/add":
        return addAccount(env, chatId, args);
      case "/remove":
        return removeAccount(env, chatId, args[0]);
      case "/list":
        return send2(env, chatId, listText(await getSettings(env)));
      case "/time":
        return setTime(env, chatId, args[0]);
      case "/origin":
        return setOrigin(env, chatId, args);
      case "/run":
        return runMenu2(env, chatId);
      case "/status":
        return send2(env, chatId, await statusText2(env));
      case "/cancel":
        return cancelMenu2(env, chatId);
      default:
        return send2(env, chatId, "ما فهمتش 🤔\n\n" + HELP2);
    }
  } catch (error) {
    return send2(env, chatId, `❌ ${error.message}${variablesHint(error)}`);
  }
}

function cleanUser(raw) {
  return String(raw || "").trim().toLowerCase().replace(/^@/, "").replace(/^https?:\/\/(www\.)?snapchat\.com\/(add\/|@)?/, "").split(/[/?]/)[0];
}

async function addAccount(env, chatId, args) {
  const user = cleanUser(args[0]);
  if (!USER_RE.test(user)) {
    return send2(env, chatId, "اكتب هكذا: /add يوزر الاسم\nمثلاً: /add dary_1256 ضاري الفلاح");
  }
  const name = args.slice(1).join(" ").trim().slice(0, 40) || user;
  const settings = await getSettings(env);
  const found = settings.accounts.find((a) => a.user === user);
  if (found) {
    found.name = name === user ? found.name : name;
  } else {
    if (settings.accounts.length >= MAX_ACCOUNTS) {
      return send2(env, chatId, `⚠️ وصلت ${MAX_ACCOUNTS} حسابات. نحّي واحد قبل (/remove).`);
    }
    settings.accounts.push({ user, name, origin: "سعودي" });
  }
  await saveSettings(env, settings);
  const extra = settings.accounts.length > 5
    ? "\n⚠️ أكثر من 5 حسابات: Gemini المجاني يقدر يكمّل، وتيك توك يقبل قريب 5 مقاطع في النهار برك."
    : "";
  return send2(env, chatId,
    `${found ? "✏️ تبدّل" : "✅ تزاد"}: ${found ? found.name : name} (@${user})\n` +
    `الحسابات: ${settings.accounts.length} · كل نهار على ${hourText(settings.hour)}${extra}\n` +
    "إذا الحساب ماشي سعودي: /origin يوزر جزائري",
    { inline_keyboard: [[{ text: `▶️ شعّل @${user} درك`, callback_data: `r2:${user}` }]] });
}

async function removeAccount(env, chatId, raw) {
  const settings = await getSettings(env);
  const user = cleanUser(raw);
  if (!user) {
    if (!settings.accounts.length) return send2(env, chatId, "ما كان حتى حساب.");
    return send2(env, chatId, "واش من حساب ننحّي؟", {
      inline_keyboard: settings.accounts.map((a) => [{ text: `🗑️ ${a.name} (@${a.user})`, callback_data: `rm:${a.user}` }]),
    });
  }
  const before = settings.accounts.length;
  settings.accounts = settings.accounts.filter((a) => a.user !== user);
  if (settings.accounts.length === before) return send2(env, chatId, `@${user} ماهوش في القائمة.`);
  await saveSettings(env, settings);
  return send2(env, chatId, `🗑️ تنحّى @${user}. بقاو ${settings.accounts.length} حسابات.`);
}

async function setTime(env, chatId, raw) {
  const settings = await getSettings(env);
  const match = /^(\d{1,2})(?::00)?$/.exec(String(raw || "").trim());
  const hour = match ? Number(match[1]) : NaN;
  if (!(hour >= 0 && hour < 24)) {
    return send2(env, chatId,
      `الوقت درك: كل نهار على ${hourText(settings.hour)} (الجزائر).\nباش تبدّلو: /time 23  (ساعة كاملة من 0 حتى 23)`);
  }
  settings.hour = hour;
  await saveSettings(env, settings);
  return send2(env, chatId,
    `✅ البوت 2 يخدم كل نهار على ${hourText(hour)} (الجزائر).\n` +
    "⚠️ لازم الـ Cron في Cloudflare يكون كل ساعة: 0 * * * * (Settings ← Trigger events).");
}

async function setOrigin(env, chatId, args) {
  const user = cleanUser(args[0]);
  const origin = String(args[1] || "").trim().slice(0, 20);
  const settings = await getSettings(env);
  const account = settings.accounts.find((a) => a.user === user);
  if (!account || !origin) {
    return send2(env, chatId, "اكتب هكذا: /origin يوزر جزائري\n(سعودي، كويتي، إماراتي، جزائري، مصري...)");
  }
  account.origin = origin;
  await saveSettings(env, settings);
  return send2(env, chatId, `✅ @${user}: العناوين والترجمة باللهجة ${origin.endsWith("ي") ? `ال${origin}ة` : origin}.`);
}

async function runMenu2(env, chatId) {
  const settings = await getSettings(env);
  if (!settings.accounts.length) return send2(env, chatId, "ما كان حتى حساب. زيد بـ /add يوزر الاسم");
  return send2(env, chatId, "واش نشعّل؟", {
    inline_keyboard: [
      [{ text: `▶️ الكل (${settings.accounts.length})`, callback_data: "r2:all" }],
      ...settings.accounts.map((a) => [{ text: `▶️ ${a.name}`, callback_data: `r2:${a.user}` }]),
      [{ text: "🔁 الكل: عاود ابعث مقاطع اليوم", callback_data: "r2f:all" }],
    ],
  });
}

async function cancelMenu2(env, chatId) {
  const running = (await listRuns2(env, 20)).filter((run) => run.status !== "completed");
  if (!running.length) return send2(env, chatId, "✅ ما كان حتى تشغيل راهو يخدم.");
  return send2(env, chatId, "واش من تشغيل نوقّف؟", {
    inline_keyboard: running.map((run) => [
      { text: `🛑 ${run.name} — ${formatTime(run.created_at)}`, callback_data: `c2:${run.id}` },
    ]),
  });
}

async function statusText2(env) {
  const [runs, settings] = await Promise.all([listRuns2(env, 30), getSettings(env)]);
  const lines = [listText(settings), ""];
  const running = runs.filter((run) => run.status !== "completed");
  lines.push(running.length ? "⏳ راهم يخدمو:" : "✅ ما كان حتى تشغيل راهو يخدم.");
  running.forEach((run) => lines.push(runLine(run)));
  const last = runs.filter((run) => run.status === "completed").slice(0, 5);
  if (last.length) lines.push("", "🧾 آخر التشغيلات:", ...last.map(runLine));
  return lines.join("\n");
}

async function handleButton2(query, env) {
  const chatId = query.message.chat.id;
  if (String(chatId) !== String(env.OWNER_CHAT_ID)) return;
  const answer = (text) => tg2(env, "answerCallbackQuery", { callback_query_id: query.id, ...(text ? { text } : {}) });
  const [action, ...rest] = query.data.split(":");

  try {
    if (action === "noop") return answer();
    if (action === "t2") return sendClipToTikTok2(query, env, rest[0], rest[1], rest[2]);

    if (action === "r2" || action === "r2f") {
      const target = rest[0] === "all" ? "all" : cleanUser(rest[0]);
      if (target !== "all" && !USER_RE.test(target)) return answer("زر غالط");
      const note = await dispatchBot2(env, target, action === "r2f");
      await answer("تشعل ✅");
      return send2(env, chatId,
        `🚀 تشعل ${BOT2_WORKFLOW.label}: ${target === "all" ? "كل الحسابات" : "@" + target}` +
        `${action === "r2f" ? " (عاود ابعث)" : ""}\n${note}\nالتقرير يجيك هنا كي يكمل (غالبًا 20 حتى 60 دقيقة لكل حساب).`.trim());
    }

    if (action === "rm") {
      await answer();
      return removeAccount(env, chatId, rest[0]);
    }

    if (action === "c2") {
      if (!/^\d+$/.test(rest[0] || "")) return answer("زر غالط");
      await gh(env, `/actions/runs/${rest[0]}/cancel`, { method: "POST" });
      await answer("توقّف");
      return send2(env, chatId, "🛑 طلبت التوقيف. يوقف في ثواني.");
    }
    return answer();
  } catch (error) {
    await answer("ما خدمش").catch(() => null);
    return send2(env, chatId, `❌ ${error.message}${variablesHint(error)}`);
  }
}

// زر «📲 ابعثو لتيك توك» في البوت 2: t2:<التشغيل>:<الحساب>:<المقطع>
async function sendClipToTikTok2(query, env, runId, user, clip) {
  const chatId = query.message.chat.id;
  const messageId = query.message.message_id;
  if (!/^\d+$/.test(runId || "") || !USER_RE.test(user || "") || !/^clip_\d{2}\.mp4$/.test(clip || "")) {
    return tg2(env, "answerCallbackQuery", { callback_query_id: query.id, text: "زر غالط" });
  }
  await gh(env, `/actions/workflows/${TIKTOK_ONE.file}/dispatches`, {
    method: "POST",
    body: JSON.stringify({
      ref: "main",
      inputs: {
        run_id: runId, clip, msg: String(messageId),
        artifact: `clips-${user}`, profile: "bot2", account: user,
      },
    }),
  });
  await tg2(env, "answerCallbackQuery", { callback_query_id: query.id, text: "⏳ راهو يتبعث لتيك توك" });
  return tg2(env, "editMessageReplyMarkup", {
    chat_id: chatId,
    message_id: messageId,
    reply_markup: { inline_keyboard: [[{ text: "⏳ راهو يتبعث لتيك توك…", callback_data: "noop" }]] },
  });
}

// ── ربط يوتيوب 2 من التيليفون ─────────────────────────────────────────────
async function dispatchYt2(env, inputs) {
  await gh(env, `/actions/workflows/${YT2_CONNECT.file}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ ref: "main", inputs }),
  });
}

function yt2Error(error) {
  return `❌ ما قدرتش نشعّل ${YT2_CONNECT.label}: ${error.message}` +
    (error.message.startsWith("GitHub 404") || error.message.startsWith("GitHub 422")
      ? `\n💡 لازم ${YT2_CONNECT.file} يكون في main (ادمج الـ PR).` : "");
}

async function yt2Links(env, chatId) {
  try {
    await dispatchYt2(env, { mode: "links", url: "" });
  } catch (error) {
    return send(env, chatId, yt2Error(error));
  }
  return send(env, chatId, "⏳ نجيبلك روابط الربط (قريب دقيقة)…");
}

async function yt2Code(env, message, url) {
  const chatId = message.chat.id;
  try {
    await dispatchYt2(env, { mode: "code", url: url.slice(0, 2000) });
  } catch (error) {
    return send(env, chatId, yt2Error(error));
  }
  // الكود يخدم مرة وحدة برك، بصح نمسحو الرسالة باش ما يبقاش في الشات
  await tg(env, "deleteMessage", { chat_id: chatId, message_id: message.message_id }).catch(() => null);
  return send(env, chatId, "⏳ وصل الرابط. راني نربط القناة (قريب دقيقة)…");
}

// ── فيديو من عندك ─────────────────────────────────────────────────────────
function splitNote(text) {
  const raw = String(text || "");
  const force = raw.search(FORCE_WORD) !== -1;
  const note = raw.replace(FORCE_WORD, " ").replace(/\s+/g, " ").trim()
    .replace(/^[.,!?؟،\s]+$/, "").slice(0, 300);  // «عاود.» ما تخليش «.» كملاحظة
  return { note, force };
}

async function dispatchManual(env, inputs) {
  await gh(env, `/actions/workflows/${MANUAL.file}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ ref: "main", inputs }),
  });
}

async function manualVideo(env, message, media, forceAgain = false) {
  const chatId = message.chat.id;
  const split = splitNote(message.caption);
  const note = split.note;
  const force = split.force || forceAgain;
  const size = Number(media.file_size || 0);
  try {
    await dispatchManual(env, {
      source: "telegram", file_id: media.file_id, file_size: String(size),
      message_id: String(message.message_id), url: "", note, force: force ? "true" : "false",
    });
  } catch (error) {
    return send(env, chatId, `❌ ما قدرتش نشعّل المونتاج: ${error.message}` +
      (error.message.startsWith("GitHub 404") ? "\n💡 لازم manual_clip.yml يكون في main (ادمج الـ PR)." : ""));
  }
  const mb = size ? `${(size / 1e6).toFixed(0)} MB` : "?";
  const lines = [
    `📥 وصل الفيديو (${mb}). راهو يتعدّل كامل بلا قص${force ? " (عاود)" : ""}…`,
    "يرجعلك هنا بالعنوان والترجمة وزوج أزرار: تيك توك ويوتيوب 2 (غالبًا 5 حتى 20 دقيقة).",
  ];
  if (size > BOT_API_LIMIT) {
    lines.push("ℹ️ الفيديو فوق 20 MB: لازم TELEGRAM_API_ID و TELEGRAM_API_HASH في GitHub Secrets.");
  }
  return tg(env, "sendMessage", {
    chat_id: chatId, text: lines.join("\n"), reply_to_message_id: message.message_id,
  });
}

async function manualLink(env, message, url, forceAgain = false) {
  const chatId = message.chat.id;
  const split = splitNote(message.text.replace(url, " "));
  const note = split.note;
  const force = split.force || forceAgain;
  try {
    await dispatchManual(env, {
      source: "url", file_id: "", file_size: "0", message_id: String(message.message_id),
      url: url.slice(0, 1000), note, force: force ? "true" : "false",
    });
  } catch (error) {
    return send(env, chatId, `❌ ما قدرتش نشعّل المونتاج: ${error.message}`);
  }
  return tg(env, "sendMessage", {
    chat_id: chatId, reply_to_message_id: message.message_id,
    text: `🔗 نحمّلو الفيديو من الرابط ونعدّلوه كامل بلا قص${force ? " (عاود)" : ""}…\n` +
      "ℹ️ فيسبوك ويوتيوب ساعات يسدّو سيرفرات GitHub: إذا طاح، حمّل الفيديو في تيليفونك وابعثو نفسو.",
  });
}
