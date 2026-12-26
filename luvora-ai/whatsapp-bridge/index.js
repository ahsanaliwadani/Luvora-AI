"use strict";

/**
 * Luvora AI — ARM64-Native Lightweight WhatsApp Bridge (@whiskeysockets/baileys)
 * Exposes WAHA-compatible endpoints strictly on 127.0.0.1:3000 (~60-80MB RAM on aarch64).
 */

const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const express = require("express");
const pino = require("pino");
const QRCode = require("qrcode");
const {
  default: makeWASocket,
  DisconnectReason,
  downloadMediaMessage,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
} = require("@whiskeysockets/baileys");

// Zero-dependency .env loader so PM2 always inherits WAHA_API_KEY / WAHA_WEBHOOK_SECRET
function loadDotEnv(envPath) {
  if (!fs.existsSync(envPath)) return;
  const lines = fs.readFileSync(envPath, "utf8").split(/\r?\n/);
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
    if (!process.env[key] && val !== "") {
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

fs.mkdirSync(AUTH_DIR, { recursive: true });

const logger = pino({ level: process.env.WA_LOG_LEVEL || "warn" });
const app = express();
app.use(express.json({ limit: "2mb" }));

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
  const val = String(jid || "").trim();
  if (val.endsWith("@s.whatsapp.net")) return val.replace("@s.whatsapp.net", "@c.us");
  return val;
}

async function forwardWebhook(body) {
  try {
    const headers = { "Content-Type": "application/json" };
    if (WEBHOOK_SECRET) headers["X-WAHA-Secret"] = WEBHOOK_SECRET;
    await fetch(WEBHOOK_URL, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(25000),
    });
  } catch (err) {
    logger.warn({ err: String(err && err.message) }, "Webhook forward failed");
  }
}

function extractText(msg) {
  const content = msg && msg.message ? msg.message : {};
  if (content.conversation) return content.conversation;
  if (content.extendedTextMessage && content.extendedTextMessage.text) return content.extendedTextMessage.text;
  if (content.imageMessage && content.imageMessage.caption) return content.imageMessage.caption;
  if (content.videoMessage && content.videoMessage.caption) return content.videoMessage.caption;
  if (content.documentMessage && content.documentMessage.caption) return content.documentMessage.caption;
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
      }
      if (connection === "close") {
        const statusCode = lastDisconnect && lastDisconnect.error && lastDisconnect.error.output
          ? lastDisconnect.error.output.statusCode
          : 0;
        const loggedOut = statusCode === DisconnectReason.loggedOut;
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
        if (!msg || !msg.key || msg.key.fromMe) continue;
        const remoteJid = String(msg.key.remoteJid || "");
        if (!remoteJid || remoteJid.endsWith("@g.us") || remoteJid === "status@broadcast") continue;

        const bodyText = String(extractText(msg) || "").trim();
        const imageMsg = msg.message && msg.message.imageMessage ? msg.message.imageMessage : null;
        let hasMedia = false;
        let media = undefined;

        if (imageMsg) {
          try {
            const buf = await downloadMediaMessage(
              msg,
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
            logger.warn({ err: String(err && err.message) }, "Failed to download WhatsApp image");
          }
        }

        if (!bodyText && !hasMedia) continue;

        await forwardWebhook({
          event: "message",
          session: SESSION_NAME,
          payload: {
            from: toWahaFrom(remoteJid),
            fromMe: false,
            body: bodyText,
            caption: bodyText,
            hasMedia,
            media,
            _data: {
              notifyName: msg.pushName || "",
            },
          },
        });
      }
    });
  } catch (err) {
    sessionStatus = "FAILED";
    logger.error({ err: String(err && err.message) }, "Baileys start failed");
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

app.post("/api/sendText", requireApiKey, async (req, res) => {
  const jid = normalizeJid(req.body && req.body.chatId);
  const text = String((req.body && req.body.text) || "").slice(0, 4000);
  if (!jid || !text) {
    return res.status(400).json({ error: "chatId and text are required." });
  }
  if (!sock || sessionStatus !== "WORKING") {
    return res.status(503).json({ error: `WhatsApp session not connected (${sessionStatus}).` });
  }
  try {
    const sent = await sock.sendMessage(jid, { text });
    return res.json({ ok: true, id: sent && sent.key ? sent.key.id : "" });
  } catch (err) {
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
  console.log(`Luvora ARM64 WhatsApp Bridge (Baileys) listening on http://${HOST}:${PORT} (arch=${process.arch})`);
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
