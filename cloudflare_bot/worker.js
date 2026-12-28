/**
 * بوت تيليغرام تاع SnapScrap — يخدم على Cloudflare Workers (مجاني، 24/7).
 *
 * الأوامر:
 *   /run      تشعل workflow (تيليغرام، يوتيوب، ولا 🔁 عاود ابعث مقاطع اليوم)
 *   /status   واش راهو يخدم درك + آخر نتيجة لكل workflow
 *   /history  آخر 10 تشغيلات (السجل)
 *   /cancel   توقف تشغيل راهو يخدم
 *   /help     قائمة الأوامر
 *
 * التشغيل الليلي: Cron Trigger في Cloudflare (Settings ← Trigger events) بـ `0 1 * * *`
 * = 02:00 الجزائر. يشعّل يوتيوب + تيليغرام في الوقت بالضبط (GitHub schedule يتأخر ساعات).
 *
 * المتغيرات (Settings ← Variables and Secrets في Cloudflare):
 *   BOT_TOKEN       توكن البوت من BotFather            (Secret)
 *   OWNER_CHAT_ID   الرقم تاعك، البوت يجاوب غير عليك   (Secret)
 *   GITHUB_TOKEN    توكن GitHub بصلاحية Actions        (Secret)
 *   WEBHOOK_SECRET  كلمة سر عشوائية تحمي الـ webhook   (Secret)
 *   REPO            bakirLakaf/SnapScrapLocale          (Text)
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

// زر «📲 ابعثو لتيك توك» تحت كل مقطع → يشعل هذا الـ workflow (مقطع واحد)
const TIKTOK_ONE = { file: "tiktok_send.yml", label: "📲 تيك توك (مقطع واحد)" };

// تبعث فيديو (ولا رابط) للبوت → يتعدّل كامل بلا قص ويرجعلك بزر تيك توك
const MANUAL = { file: "manual_clip.yml", label: "🎞️ فيديو من عندك" };
const BOT_API_LIMIT = 20 * 1024 * 1024;
const FORCE_WORD = /(^|\s)(عاود|force)(?=\s|$)/gi;

const COMMANDS = [
  { command: "run", description: "شعّل workflow" },
  { command: "status", description: "واش راهو يخدم درك" },
  { command: "history", description: "آخر 10 تشغيلات" },
  { command: "cancel", description: "وقّف تشغيل راهو يخدم" },
  { command: "help", description: "قائمة الأوامر" },
];

const HELP = [
  "🤖 بوت SnapScrap",
  "",
  "/run — شعّل workflow (تيليغرام، يوتيوب، ولا 🔁 عاود ابعث مقاطع اليوم)",
  "/status — واش راهو يخدم درك وآخر نتيجة",
  "/history — آخر 10 تشغيلات",
  "/cancel — وقّف تشغيل راهو يخدم",
  "",
  "📲 تحت كل مقطع زر «ابعثو لتيك توك»: يبعثو لصندوق تيك توك وحدو.",
  "🎞️ ابعثلي فيديو تاع ضاري (ولا رابطو): نعدّلو كامل بلا قص ونرجّعهولك.",
  "   اكتب في الوصف ملاحظة للعنوان إذا حبيت، و«عاود» باش نعاودو فيديو تبعث من قبل.",
  "🌙 كل ليلة 02:00 نشعّل يوتيوب + تيليغرام وحدي.",
  "📋 التقرير الكامل تاع كل تشغيل يجيك هنا وحدو كي يكمل.",
].join("\n");

export default {
  // التشغيل الليلي (Cron Trigger)
  async scheduled(event, env, ctx) {
    ctx.waitUntil(nightlyRun(env));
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

    if (request.method !== "POST" || url.pathname !== "/webhook") {
      return new Response("SnapScrap bot ✅");
    }
    // نتأكدو بلي الطلب جاي من تيليغرام صح
    if (request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET) {
      return new Response("forbidden", { status: 403 });
    }

    const update = await request.json();
    try {
      await handleUpdate(update, env);
    } catch (error) {
      const chatId = update.message?.chat?.id ?? update.callback_query?.message?.chat?.id;
      if (String(chatId) === String(env.OWNER_CHAT_ID)) {
        await tg(env, "sendMessage", { chat_id: chatId, text: `❌ خطأ: ${error.message}` });
      }
    }
    // ديما نرجعو 200 باش تيليغرام ما يعاودش يبعث نفس الرسالة
    return new Response("ok");
  },
};

// ── تيليغرام ─────────────────────────────────────────────────────────────
async function tg(env, method, body) {
  const response = await fetch(`https://api.telegram.org/bot${env.BOT_TOKEN}/${method}`, {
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
  return response.status === 204 || response.status === 202 ? null : response.json();
}

async function listRuns(env, count) {
  const data = await gh(env, `/actions/runs?per_page=${Math.max(count, 50)}`);
  // نوريو غير الـ workflows اللي في WORKFLOWS (نخبّيو Pages والقدام اللي تنحّاو)
  const files = [...new Set([...Object.values(WORKFLOWS), TIKTOK_ONE, MANUAL].map((wf) => `.github/workflows/${wf.file}`))];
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
  const link = message.text.match(/https?:\/\/\S+/);
  if (link && !message.text.startsWith("/")) return manualLink(env, message, link[0]);

  const command = message.text.split(/[\s@]/)[0].toLowerCase();
  switch (command) {
    case "/start":
    case "/help":
      return send(env, chatId, HELP);
    case "/run":
      return send(env, chatId, "واش تحب نشعّل؟", {
        inline_keyboard: Object.entries(WORKFLOWS).map(([key, wf]) => [
          { text: wf.label, callback_data: `run:${key}` },
        ]),
      });
    case "/status":
      return send(env, chatId, await statusText(env));
    case "/history":
      return send(env, chatId, await historyText(env));
    case "/cancel":
      return cancelMenu(env, chatId);
    default:
      return send(env, chatId, "ما فهمتش 🤔\n\n" + HELP);
  }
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
      `🚀 تشعل ${wf.label}\nالتقرير يجيك هنا كي يكمل (${wf.inputs ? "غالبًا 10 حتى 20 دقيقة" : "غالبًا 20 حتى 60 دقيقة"}).\nتتبّعو بـ /status`);
  }

  if (action === "cancel") {
    await gh(env, `/actions/runs/${value}/cancel`, { method: "POST" });
    await tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "توقّف" });
    return send(env, chatId, "🛑 طلبت التوقيف. يوقف في ثواني.");
  }
}

// ── زر «📲 ابعثو لتيك توك» ─────────────────────────────────────────────
async function sendClipToTikTok(query, env, runId, clip) {
  const chatId = query.message.chat.id;
  const messageId = query.message.message_id;
  if (!/^\d+$/.test(runId || "") || !/^clip_\d{2}\.mp4$/.test(clip || "")) {
    return tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "زر غالط" });
  }
  try {
    await gh(env, `/actions/workflows/${TIKTOK_ONE.file}/dispatches`, {
      method: "POST",
      body: JSON.stringify({ ref: "main", inputs: { run_id: runId, clip, msg: String(messageId) } }),
    });
  } catch (error) {
    await tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "ما خدمش" });
    const hint = error.message.startsWith("GitHub 404") || error.message.startsWith("GitHub 422")
      ? `\nالملف ${TIKTOK_ONE.file} ماهوش في GitHub (فرع main). دير Merge للـ PR تاعو.`
      : "";
    return send(env, chatId, `❌ ${error.message}${hint}`);
  }
  await tg(env, "answerCallbackQuery", { callback_query_id: query.id, text: "⏳ راهو يتبعث لتيك توك" });
  // نبدّلو الزر باش تعرف بلي راهو يخدم (الـ workflow يبدّلو ✅ ولا ❌ كي يكمل)
  return tg(env, "editMessageReplyMarkup", {
    chat_id: chatId,
    message_id: messageId,
    reply_markup: { inline_keyboard: [[{ text: "⏳ راهو يتبعث لتيك توك…", callback_data: "noop" }]] },
  });
}

async function cancelMenu(env, chatId) {
  const running = (await listRuns(env, 20)).filter((run) => run.status !== "completed");
  if (!running.length) return send(env, chatId, "✅ ما كان حتى تشغيل راهو يخدم.");
  return send(env, chatId, "واش من تشغيل نوقّف؟", {
    inline_keyboard: running.map((run) => [
      { text: `🛑 ${run.name} — ${formatTime(run.created_at)}`, callback_data: `cancel:${run.id}` },
    ]),
  });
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

function send(env, chatId, text, replyMarkup) {
  return tg(env, "sendMessage", {
    chat_id: chatId,
    text: text.slice(0, 4000),
    disable_web_page_preview: true,
    ...(replyMarkup ? { reply_markup: replyMarkup } : {}),
  });
}

// ── فيديو من عندك ─────────────────────────────────────────────────────────
function splitNote(text) {
  const raw = String(text || "");
  const force = raw.search(FORCE_WORD) !== -1;
  const note = raw.replace(FORCE_WORD, " ").replace(/\s+/g, " ").trim().slice(0, 300);
  return { note, force };
}

async function dispatchManual(env, inputs) {
  await gh(env, `/actions/workflows/${MANUAL.file}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ ref: "main", inputs }),
  });
}

async function manualVideo(env, message, media) {
  const chatId = message.chat.id;
  const { note, force } = splitNote(message.caption);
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
    "يرجعلك هنا بالعنوان والترجمة وزر تيك توك (غالبًا 5 حتى 20 دقيقة).",
  ];
  if (size > BOT_API_LIMIT) {
    lines.push("ℹ️ الفيديو فوق 20 MB: لازم TELEGRAM_API_ID و TELEGRAM_API_HASH في GitHub Secrets.");
  }
  return tg(env, "sendMessage", {
    chat_id: chatId, text: lines.join("\n"), reply_to_message_id: message.message_id,
  });
}

async function manualLink(env, message, url) {
  const chatId = message.chat.id;
  const { note, force } = splitNote(message.text.replace(url, " "));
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
