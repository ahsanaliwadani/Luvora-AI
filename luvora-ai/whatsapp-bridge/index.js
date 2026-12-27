/**
 * Luvora AI — ARM64-Native Lightweight WhatsApp Bridge (@whiskeysockets/baileys v7+)
 * Exposes WAHA-compatible endpoints strictly on 127.0.0.1:3000 (~60-80MB RAM on aarch64).
 */

import crypto from "crypto";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import express from "express";
import pino from "pino";
import QRCode from "qrcode";
import baileys, {
  DisconnectReason,
  downloadMediaMessage,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";

const makeWASocket = typeof baileys === "function" ? baileys : baileys.default;
const __dirname = path.dirname(fileURLToPath(import.meta.url));

// Zero-dependency .env loader so PM2 always stays in sync with .env keys even after restarts
function loadDotEnv(envPath) {
  if (!fs.existsSync(envPath)) return;
  const lines = fs.readFileSync(envPath, "utf8").split(/\r?\n/);
  const syncKeys = new Set([
    "WAHA_API_KEY",
    "WAHA_WEBHOOK_SECRET",
    "WAHA_WEBHOOK_URL",
    "WAHA_SESSION",
    "WAHA_PORT",
    "WAHA_HOST",
  ]);
  for (const raw of lines) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const eq = line.indexOf("=");
    if (eq === -1) continue;
    const key = line.slice(0, eq).trim();
    let val = line.slice(eq + 1).trim();
    if ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'"))) {
      val = val.slice(1, -1);
    }
    if (val !== "" && (!process.env[key] || syncKeys.has(key))) {
      process.env[key] = val;
    }
  }
}

loadDotEnv(path.resolve(__dirname, "..", ".env"));

const HOST = process.env.WAHA_HOST || "127.0.0.1";
const PORT = Number(process.env.WAHA_PORT || process.env.PORT || 3000);
const SESSION_NAME = (process.env.WAHA_SESSION || "default").trim();
const API_KEY = (process.env.WAHA_API_KEY || "").trim();
const WEBHOOK_URL = (process.env.WAHA_WEBHOOK_URL || "http://127.0.0.1:8000/api/webhooks/whatsapp").trim();
const WEBHOOK_SECRET = (process.env.WAHA_WEBHOOK_SECRET || "").trim();
const AUTH_DIR = path.resolve(process.env.AUTH_DIR || path.join(__dirname, "..", "waha_sessions", "baileys_auth"));
const MAX_MEDIA_BYTES = 5 * 1024 * 1024; // 5 MB cap
const MEDIA_TTL_MS = 10 * 60 * 1000; // 10 minutes
const WEBHOOK_TIMEOUT_MS = 90 * 1000; // 90s for 1-OCPU Ollama replies

fs.mkdirSync(AUTH_DIR, { recursive: true });

const logger = pino({ level: process.env.WA_LOG_LEVEL || "warn" });
const app = express();
app.use(express.json({ limit: "2mb" }));

// Per-chat promise queue so one slow AI reply preserves ordering without blocking other chats
const chatQueues = new Map();
function enqueueForChat(chatKey, fn) {
  const prev = chatQueues.get(chatKey) || Promise.resolve();
  const next = prev
    .catch(() => {})
    .then(fn)
    .catch((err) => {
      console.error(`[WA-Bridge] Handler error (${maskJid(chatKey)}):`, String(err && err.message));
    })
    .finally(() => {
      if (chatQueues.get(chatKey) === next) chatQueues.delete(chatKey);
    });
  chatQueues.set(chatKey, next);
}

function maskJid(jid) {
  const val = String(jid || "");
  if (!val.includes("@")) return val.slice(-4);
  const [local, domain] = val.split("@", 2);
  const tail = local.length > 4 ? `***${local.slice(-4)}` : local;
  return `${tail}@${domain}`;
}

// Runtime state
let sock = null;
let sessionStatus = "STARTING"; // STARTING | SCAN_QR_CODE | WORKING | STOPPED | FAILED
let latestQr = "";
let meInfo = { id: "", pushName: "" };
let reconnectTimer = null;
let isShuttingDown = false;
let isStarting = false;

// In-memory short-lived media cache for payment screenshots (bounded by count + TTL)
const mediaCache = new Map();

function pruneMediaCache() {
  const now = Date.now();
  for (const [id, entry] of mediaCache.entries()) {
    if (now - entry.createdAt > MEDIA_TTL_MS) mediaCache.delete(id);
  }
  while (mediaCache.size > 40) {
    const oldest = mediaCache.keys().next().value;
    if (!oldest) break;
    mediaCache.delete(oldest);
  }
}

function safeEqual(a, b) {
  const ab = Buffer.from(String(a || ""), "utf8");
  const bb = Buffer.from(String(b || ""), "utf8");
  if (ab.length !== bb.length) return false;
  return crypto.timingSafeEqual(ab, bb);
}

function requireApiKey(req, res, next) {
  if (!API_KEY) return next();
  const provided = req.get("X-Api-Key") || "";
  if (!provided || !safeEqual(provided, API_KEY)) {
    return res.status(401).json({ error: "Unauthorized" });
  }
  return next();
}

function statusPayload() {
  return {
    name: SESSION_NAME,
    status: sessionStatus,
    engine: { engine: "BAILEYS" },
    me: {
      id: meInfo.id || "",
      pushName: meInfo.pushName || "",
    },
    arch: process.arch,
  };
}

function normalizeJid(raw) {
  const val = String(raw || "").trim();
  if (!val) return "";
  if (val.endsWith("@c.us")) return val.replace("@c.us", "@s.whatsapp.net");
  if (val.includes("@")) return val;
  const digits = val.replace(/[^0-9]/g, "");
  return digits ? `${digits}@s.whatsapp.net` : "";
}

function toWahaFrom(jid) {
  let val = String(jid || "").trim();
  if (val.includes("@")) {
    const [local, domain] = val.split("@", 2);
    const cleanLocal = local.split(":", 1)[0];
    val = `${cleanLocal}@${domain}`;
  }
  if (val.endsWith("@s.whatsapp.net")) return val.replace("@s.whatsapp.net", "@c.us");
  return val;
}

async function forwardWebhook(body) {
  const fromMasked = maskJid(body && body.payload && body.payload.from);
  try {
    const headers = { "Content-Type": "application/json" };
    if (WEBHOOK_SECRET) headers["X-WAHA-Secret"] = WEBHOOK_SECRET;
    const resp = await fetch(WEBHOOK_URL, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(WEBHOOK_TIMEOUT_MS),
    });
    if (!resp.ok) {
      const errBody = await resp.text().catch(() => "");
      console.error(
        `[WA-Bridge] Webhook rejected HTTP ${resp.status} for ${fromMasked} -> ${errBody.slice(0, 240)}`
      );
      return;
    }
    const data = await resp.json().catch(() => null);
    console.log(
      `[WA-Bridge] Webhook OK (${resp.status}) from=${fromMasked} action=${(data && data.action) || (data && data.ignored) || "ok"} sent=${data && data.sent}`
    );
  } catch (err) {
    console.error(`[WA-Bridge] Webhook forward FAILED for ${fromMasked}:`, String(err && err.message));
  }
}

function unwrapMessageContent(rawMessage) {
  let content = rawMessage || null;
  for (let i = 0; i < 5 && content && typeof content === "object"; i++) {
    if (content.ephemeralMessage && content.ephemeralMessage.message) {
      content = content.ephemeralMessage.message;
      continue;
    }
    if (content.viewOnceMessage && content.viewOnceMessage.message) {
      content = content.viewOnceMessage.message;
      continue;
    }
    if (content.viewOnceMessageV2 && content.viewOnceMessageV2.message) {
      content = content.viewOnceMessageV2.message;
      continue;
    }
    if (content.viewOnceMessageV2Extension && content.viewOnceMessageV2Extension.message) {
      content = content.viewOnceMessageV2Extension.message;
      continue;
    }
    if (content.documentWithCaptionMessage && content.documentWithCaptionMessage.message) {
      content = content.documentWithCaptionMessage.message;
      continue;
    }
    if (content.deviceSentMessage && content.deviceSentMessage.message) {
      content = content.deviceSentMessage.message;
      continue;
    }
    if (content.editedMessage && content.editedMessage.message) {
      const inner = content.editedMessage.message;
      if (inner.protocolMessage && inner.protocolMessage.editedMessage) {
        content = inner.protocolMessage.editedMessage;
        continue;
      }
      content = inner;
      continue;
    }
    break;
  }
  return content && typeof content === "object" ? content : {};
}

function extractText(content) {
  if (!content || typeof content !== "object") return "";
  if (content.conversation) return content.conversation;
  if (content.extendedTextMessage && content.extendedTextMessage.text) return content.extendedTextMessage.text;
  if (content.imageMessage && content.imageMessage.caption) return content.imageMessage.caption;
  if (content.videoMessage && content.videoMessage.caption) return content.videoMessage.caption;
  if (content.documentMessage && content.documentMessage.caption) return content.documentMessage.caption;
  if (content.buttonsResponseMessage && content.buttonsResponseMessage.selectedDisplayText) {
    return content.buttonsResponseMessage.selectedDisplayText;
  }
  if (content.listResponseMessage && content.listResponseMessage.title) {
    return content.listResponseMessage.title;
  }
  return "";
}

async function startSocket() {
  if (isStarting || isShuttingDown) return;
  isStarting = true;
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }

  try {
    sessionStatus = "STARTING";
    const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
    let version;
    try {
      const vRes = await fetchLatestBaileysVersion();
      version = vRes.version;
    } catch {
      version = undefined;
    }

    const nextSock = makeWASocket({
      ...(version ? { version } : {}),
      auth: state,
      logger,
      printQRInTerminal: false,
      browser: ["Luvora AI", "Chrome", "1.0.0"],
      syncFullHistory: false,
      markOnlineOnConnect: false,
      generateHighQualityLinkPreview: false,
      shouldIgnoreJid: (jid) =>
        !jid ||
        jid.endsWith("@g.us") ||
        jid.endsWith("@newsletter") ||
        jid.endsWith("@broadcast") ||
        jid === "status@broadcast",
      getMessage: async () => undefined,
    });

    // Explicitly ignore all incoming WhatsApp call events (anti-ban safety)
    nextSock.ev.on("call", () => {
      console.log("[WA-Bridge] Ignored incoming call event");
    });

    sock = nextSock;
    nextSock.ev.on("creds.update", saveCreds);

    nextSock.ev.on("connection.update", (update) => {
      const { connection, lastDisconnect, qr } = update;
      if (qr) {
        latestQr = qr;
        sessionStatus = "SCAN_QR_CODE";
      }
      if (connection === "open") {
        latestQr = "";
        sessionStatus = "WORKING";
        const u = nextSock.user || {};
        meInfo = {
          id: toWahaFrom(u.id || ""),
          pushName: u.name || u.notify || "",
        };
        console.log(`[WA-Bridge] Connected (WORKING) as ${maskJid(meInfo.id)} name="${meInfo.pushName}"`);
      }
      if (connection === "close") {
        const statusCode = lastDisconnect && lastDisconnect.error && lastDisconnect.error.output
          ? lastDisconnect.error.output.statusCode
          : 0;
        const loggedOut = statusCode === DisconnectReason.loggedOut;
        console.warn(`[WA-Bridge] Connection closed code=${statusCode} loggedOut=${loggedOut}`);
        meInfo = { id: "", pushName: "" };
        if (loggedOut) {
          latestQr = "";
          sessionStatus = "SCAN_QR_CODE";
          try {
            fs.rmSync(AUTH_DIR, { recursive: true, force: true });
            fs.mkdirSync(AUTH_DIR, { recursive: true });
          } catch {}
        } else {
          sessionStatus = "STOPPED";
        }
        if (!isShuttingDown) {
          reconnectTimer = setTimeout(() => {
            startSocket().catch(() => {});
          }, loggedOut ? 2000 : 4000);
        }
      }
    });

    nextSock.ev.on("messages.upsert", async ({ messages, type }) => {
      if (type !== "notify" || !Array.isArray(messages)) return;
      for (const msg of messages) {
        if (!msg || !msg.key) continue;
        if (msg.key.fromMe) continue;

        const rawRemoteJid = String(msg.key.remoteJid || "").trim();
        const remoteJidAlt = String(msg.key.remoteJidAlt || "").trim();
        if (
          !rawRemoteJid ||
          rawRemoteJid.endsWith("@g.us") ||
          rawRemoteJid.endsWith("@newsletter") ||
          rawRemoteJid.endsWith("@broadcast") ||
          rawRemoteJid === "status@broadcast"
        ) {
          continue;
        }

        // Prefer phone-number JID (@s.whatsapp.net) when Baileys provides remoteJidAlt alongside @lid
        const effectiveJid =
          remoteJidAlt && remoteJidAlt.endsWith("@s.whatsapp.net") ? remoteJidAlt : rawRemoteJid;

        const content = unwrapMessageContent(msg.message);
        const bodyText = String(extractText(content) || "").trim();
        const imageMsg = content && content.imageMessage ? content.imageMessage : null;
        let hasMedia = false;
        let media = undefined;

        if (imageMsg) {
          try {
            const mediaMsg = content === msg.message ? msg : { ...msg, message: content };
            const buf = await downloadMediaMessage(
              mediaMsg,
              "buffer",
              {},
              { logger, reuploadRequest: nextSock.updateMediaMessage }
            );
            if (buf && buf.length > 32 && buf.length <= MAX_MEDIA_BYTES) {
              pruneMediaCache();
              const mediaId = crypto.randomBytes(16).toString("hex");
              const mime = String(imageMsg.mimetype || "image/jpeg").toLowerCase();
              mediaCache.set(mediaId, { buffer: buf, mime, createdAt: Date.now() });
              hasMedia = true;
              media = {
                url: `http://${HOST}:${PORT}/api/media/${mediaId}`,
                mimetype: mime,
              };
            }
          } catch (err) {
            console.warn("[WA-Bridge] Failed to download image:", String(err && err.message));
          }
        }

        if (!bodyText && !hasMedia) {
          const keys = Object.keys(msg.message || {}).join(",") || "none";
          console.log(`[WA-Bridge] Ignored empty/non-text msg from=${maskJid(effectiveJid)} types=${keys}`);
          continue;
        }

        const wahaFrom = toWahaFrom(effectiveJid);
        console.log(
          `[WA-Bridge] Incoming msg from=${maskJid(wahaFrom)} (raw=${maskJid(rawRemoteJid)}) textLen=${bodyText.length} hasMedia=${hasMedia}`
        );

        enqueueForChat(wahaFrom, () =>
          forwardWebhook({
            event: "message",
            session: SESSION_NAME,
            payload: {
              from: wahaFrom,
              fromMe: false,
              body: bodyText,
              caption: bodyText,
              hasMedia,
              media,
              _data: {
                notifyName: msg.pushName || "",
              },
            },
          })
        );
      }
    });
  } catch (err) {
    sessionStatus = "FAILED";
    console.error("[WA-Bridge] Baileys start failed:", String(err && err.message));
    if (!isShuttingDown) {
      reconnectTimer = setTimeout(() => {
        startSocket().catch(() => {});
      }, 6000);
    }
  } finally {
    isStarting = false;
  }
}

async function restartSocket() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (sock) {
    try {
      sock.end(new Error("Admin restart"));
    } catch {}
    sock = null;
  }
  await new Promise((r) => setTimeout(r, 400));
  await startSocket();
}

// ==================== WAHA-COMPATIBLE API ROUTES ====================

app.get("/health", (_req, res) => {
  res.json({ ok: true, engine: "BAILEYS", arch: process.arch, status: sessionStatus });
});

app.get("/api/sessions", requireApiKey, (_req, res) => {
  res.json([statusPayload()]);
});

app.get("/api/sessions/:session", requireApiKey, (_req, res) => {
  res.json(statusPayload());
});

app.post("/api/sessions/start", requireApiKey, async (_req, res) => {
  await restartSocket();
  res.json({ ok: true, ...statusPayload() });
});

app.post("/api/sessions/:session/restart", requireApiKey, async (_req, res) => {
  await restartSocket();
  res.json({ ok: true, ...statusPayload() });
});

async function handleQrRequest(req, res) {
  if (!latestQr) {
    return res.status(404).json({
      error: sessionStatus === "WORKING" ? "Session already connected." : "QR code not ready yet. Retry in a few seconds.",
      status: sessionStatus,
    });
  }
  try {
    if (String(req.query.format || "").toLowerCase() === "json") {
      const dataUrl = await QRCode.toDataURL(latestQr, { width: 320, margin: 2 });
      return res.json({ status: sessionStatus, qr: latestQr, dataUrl });
    }
    const png = await QRCode.toBuffer(latestQr, { type: "png", width: 320, margin: 2 });
    res.setHeader("Content-Type", "image/png");
    res.setHeader("Cache-Control", "no-store");
    return res.send(png);
  } catch (err) {
    return res.status(500).json({ error: String(err && err.message) });
  }
}

app.get("/api/:session/auth/qr", requireApiKey, handleQrRequest);
app.get("/api/sessions/:session/auth/qr", requireApiKey, handleQrRequest);

// Anti-ban outgoing sliding window rate limiters (max 12/min per user, 30/min global)
const MAX_PER_USER_PER_MIN = Number(process.env.WAHA_RATE_LIMIT_PER_USER_PER_MINUTE || 12);
const MAX_GLOBAL_PER_MIN = Number(process.env.WAHA_GLOBAL_RATE_LIMIT_PER_MINUTE || 30);
const userSendTimestamps = new Map();
const globalSendTimestamps = [];

function allowOutgoingSend(jid) {
  const now = Date.now();
  const cutoff = now - 60 * 1000;
  while (globalSendTimestamps.length && globalSendTimestamps[0] < cutoff) {
    globalSendTimestamps.shift();
  }
  if (globalSendTimestamps.length >= Math.max(1, MAX_GLOBAL_PER_MIN)) {
    return false;
  }
  const bucket = userSendTimestamps.get(jid) || [];
  while (bucket.length && bucket[0] < cutoff) {
    bucket.shift();
  }
  if (bucket.length >= Math.max(1, MAX_PER_USER_PER_MIN)) {
    userSendTimestamps.set(jid, bucket);
    return false;
  }
  bucket.push(now);
  userSendTimestamps.set(jid, bucket);
  globalSendTimestamps.push(now);
  return true;
}

app.post("/api/sendText", requireApiKey, async (req, res) => {
  const jid = normalizeJid(req.body && req.body.chatId);
  const text = String((req.body && req.body.text) || "").slice(0, 4000);
  if (!jid || !text) {
    return res.status(400).json({ error: "chatId and text are required." });
  }
  if (
    jid.endsWith("@g.us") ||
    jid.endsWith("@newsletter") ||
    jid.endsWith("@broadcast") ||
    jid === "status@broadcast"
  ) {
    return res.json({ ok: true, ignored: "group_or_status" });
  }
  if (!sock || sessionStatus !== "WORKING") {
    console.warn(`[WA-Bridge] sendText refused (status=${sessionStatus}) to=${maskJid(jid)}`);
    return res.status(503).json({ error: `WhatsApp session not connected (${sessionStatus}).` });
  }
  if (!allowOutgoingSend(jid)) {
    console.warn(`[WA-Bridge] Anti-ban rate limit hit for to=${maskJid(jid)}`);
    return res.status(429).json({ error: "Anti-ban rate limit exceeded. Please slow down." });
  }
  try {
    const sent = await sock.sendMessage(jid, { text });
    console.log(`[WA-Bridge] Sent reply to=${maskJid(jid)} len=${text.length}`);
    return res.json({ ok: true, id: sent && sent.key ? sent.key.id : "" });
  } catch (err) {
    console.error(`[WA-Bridge] sendText FAILED to=${maskJid(jid)}:`, String(err && err.message));
    return res.status(500).json({ error: String(err && err.message) });
  }
});

app.post("/api/sendImage", requireApiKey, async (req, res) => {
  const jid = normalizeJid(req.body && req.body.chatId);
  const imageBase64 = String((req.body && req.body.imageBase64) || "");
  const mimetype = String((req.body && req.body.mimetype) || "image/jpeg");
  const caption = String((req.body && req.body.caption) || "").slice(0, 1000);
  if (!jid || !imageBase64) {
    return res.status(400).json({ error: "chatId and imageBase64 are required." });
  }
  if (
    jid.endsWith("@g.us") ||
    jid.endsWith("@newsletter") ||
    jid.endsWith("@broadcast") ||
    jid === "status@broadcast"
  ) {
    return res.json({ ok: true, ignored: "group_or_status" });
  }
  if (!["image/jpeg", "image/png", "image/webp"].includes(mimetype.toLowerCase())) {
    return res.status(400).json({ error: "Unsupported image mimetype." });
  }
  if (!sock || sessionStatus !== "WORKING") {
    console.warn(`[WA-Bridge] sendImage refused (status=${sessionStatus}) to=${maskJid(jid)}`);
    return res.status(503).json({ error: `WhatsApp session not connected (${sessionStatus}).` });
  }
  if (!allowOutgoingSend(jid)) {
    console.warn(`[WA-Bridge] Anti-ban rate limit hit for to=${maskJid(jid)}`);
    return res.status(429).json({ error: "Anti-ban rate limit exceeded. Please slow down." });
  }
  try {
    const buffer = Buffer.from(imageBase64, "base64");
    if (!buffer.length || buffer.length > 6 * 1024 * 1024) {
      return res.status(400).json({ error: "Image buffer invalid or exceeds 6 MB." });
    }
    const sent = await sock.sendMessage(jid, { image: buffer, mimetype, caption });
    console.log(`[WA-Bridge] Sent image to=${maskJid(jid)} bytes=${buffer.length}`);
    return res.json({ ok: true, id: sent && sent.key ? sent.key.id : "" });
  } catch (err) {
    console.error(`[WA-Bridge] sendImage FAILED to=${maskJid(jid)}:`, String(err && err.message));
    return res.status(500).json({ error: String(err && err.message) });
  }
});

app.post("/api/startTyping", requireApiKey, async (req, res) => {
  const jid = normalizeJid(req.body && req.body.chatId);
  if (sock && sessionStatus === "WORKING" && jid) {
    try {
      await sock.sendPresenceUpdate("composing", jid);
    } catch {}
  }
  res.json({ ok: true });
});

app.post("/api/stopTyping", requireApiKey, async (req, res) => {
  const jid = normalizeJid(req.body && req.body.chatId);
  if (sock && sessionStatus === "WORKING" && jid) {
    try {
      await sock.sendPresenceUpdate("paused", jid);
    } catch {}
  }
  res.json({ ok: true });
});

app.get("/api/media/:mediaId", requireApiKey, (req, res) => {
  pruneMediaCache();
  const id = String(req.params.mediaId || "");
  if (!/^[a-f0-9]{32}$/.test(id)) {
    return res.status(400).json({ error: "Invalid media ID." });
  }
  const entry = mediaCache.get(id);
  if (!entry) return res.status(404).json({ error: "Media expired or not found." });
  res.setHeader("Content-Type", entry.mime || "image/jpeg");
  res.setHeader("Cache-Control", "no-store");
  return res.send(entry.buffer);
});

const server = app.listen(PORT, HOST, () => {
  console.log(
    `[WA-Bridge] Listening on http://${HOST}:${PORT} (arch=${process.arch}) webhook=${WEBHOOK_URL} hasApiKey=${Boolean(API_KEY)} hasWebhookSecret=${Boolean(WEBHOOK_SECRET)}`
  );
  startSocket().catch(() => {});
});

function shutdown() {
  isShuttingDown = true;
  if (reconnectTimer) clearTimeout(reconnectTimer);
  if (sock) {
    try {
      sock.end(new Error("Shutdown"));
    } catch {}
  }
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 2000).unref();
}

process.on("SIGINT", shutdown);
process.on("SIGTERM", shutdown);
