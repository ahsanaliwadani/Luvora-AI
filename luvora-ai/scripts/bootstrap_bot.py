#!/usr/bin/env python3
"""Zero-dependency Telegram bot bootstrapper for Luvora AI (Alina & Ryan + legacy fallback).

Reads .env (never logs tokens), verifies bot identities via getMe, registers slash commands,
sets bot-specific profile descriptions, enables the persistent '/' menu button, and configures
per-bot webhooks (with secret token) or clears them for polling mode.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

BOT_META = {
    "alina": {
        "display_name": "Alina",
        "webhook_path": "/api/telegram/webhook/alina",
        "short_description": "Alina — Luvora AI's warm, cheerful female AI companion. Chats naturally in English, Urdu & Roman Urdu.",
        "description": (
            "Hey, I'm Alina on Luvora AI 💕\n\n"
            "Your warm, cheerful, expressive female AI companion (always transparently AI, never human). "
            "I remember our own moments privately and chat naturally in English, Urdu, and Roman Urdu.\n\n"
            "Tap Start to say hi — use /vibe to set our mood, /story for our backstory, and /menu anytime!\n"
            "(My memories stay completely private and separate from Ryan's bot.)"
        ),
    },
    "ryan": {
        "display_name": "Ryan",
        "webhook_path": "/api/telegram/webhook/ryan",
        "short_description": "Ryan — Luvora AI's confident, funny & thoughtful male AI companion (English, Urdu & Roman Urdu).",
        "description": (
            "Hey, I'm Ryan on Luvora AI ✨\n\n"
            "Your friendly, confident, humorous, and thoughtful male AI companion (always transparently AI, never human). "
            "I remember our own conversations privately and chat naturally in English, Urdu, and Roman Urdu.\n\n"
            "Tap Start to talk — use /vibe to switch our mood, /story for a custom backstory, and /menu anytime!\n"
            "(My memories stay completely private and separate from Alina's bot.)"
        ),
    },
    "support": {
        "display_name": "Luvora Support",
        "webhook_path": "/api/telegram/webhook/support",
        "short_description": "Luvora AI Billing & Support Desk — Subscriptions, Promo Codes & Help.",
        "description": (
            "Welcome to Luvora AI Subscription & Support Desk 💎\n\n"
            "Browse Premium plans, submit payment verification, redeem promo codes, or open a support ticket anytime.\n"
            "Meet our AI companions: Alina (@Alina_GF_bot) & Ryan (@Ryan_love_Bot)!"
        ),
    },
    "default": {
        "display_name": "Luvora AI",
        "webhook_path": "/api/telegram/webhook",
        "short_description": "Luvora AI — Self-hosted multi-character AI companion bot. Every character is clearly an AI.",
        "description": (
            "Welcome to Luvora AI!\n\n"
            "Chat with distinct fictional AI companion characters running privately on a self-hosted local model.\n\n"
            "Use /menu for interactive buttons, /language for English/Urdu/Roman Urdu, and /privacy to export or delete your data anytime."
        ),
    },
}

BOT_COMMANDS = [
    {"command": "menu", "description": "Quick interactive menu"},
    {"command": "vibe", "description": "Switch Romantic / Playful / Deep vibe"},
    {"command": "story", "description": "Set our custom backstory"},
    {"command": "characters", "description": "Companion info or switch"},
    {"command": "subscribe", "description": "Plans, Premium & Promo codes"},
    {"command": "support", "description": "Help, tickets & billing desk"},
    {"command": "profile", "description": "Bond meter, stats & quota"},
    {"command": "memory", "description": "View or clear saved memories"},
    {"command": "language", "description": "English / Urdu / Roman Urdu"},
    {"command": "settings", "description": "Reply length & preferences"},
    {"command": "reset", "description": "Start a fresh chat"},
    {"command": "help", "description": "Quick guide"},
]

SUPPORT_COMMANDS = [
    {"command": "start", "description": "Open Subscription & Support Desk"},
    {"command": "plans", "description": "View Free & Premium plans"},
    {"command": "subscribe", "description": "Upgrade plan / submit payment"},
    {"command": "redeem", "description": "Redeem promo or gift code"},
    {"command": "status", "description": "Check active plan & credits"},
    {"command": "ticket", "description": "Open a support ticket"},
    {"command": "help", "description": "Support & billing guide"},
]

_TOKEN_RE = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b")


def _redact(text: str) -> str:
    return _TOKEN_RE.sub("[REDACTED_BOT_TOKEN]", text or "")


def _load_env(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        val = val.strip().strip('"').strip("'")
        values[key.strip()] = val
    return values


def _env_val(file_env: dict[str, str], key: str, default: str = "") -> str:
    return (os.environ.get(key) or file_env.get(key, default)).strip()


def _tg_call(token: str, method: str, payload: dict | None = None) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_text = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram API {method} HTTP {exc.code}: {_redact(err_text)}") from exc
    except Exception as exc:
        raise RuntimeError(f"Telegram API {method} failed: {_redact(str(exc))}") from exc

    if not body.get("ok"):
        raise RuntimeError(f"Telegram API {method} returned error: {_redact(str(body.get('description', 'unknown')))}")
    return body


def _bootstrap_one(
    bot_key: str,
    token: str,
    mode: str,
    base_url: str,
    webhook_path: str,
    webhook_secret: str,
) -> None:
    meta = BOT_META[bot_key]
    label = meta["display_name"]
    me = _tg_call(token, "getMe")["result"]
    bot_username = me.get("username", "unknown")
    print(f"[{label}] Connected bot: @{bot_username} (id={me.get('id')})")

    cmds = SUPPORT_COMMANDS if bot_key == "support" else BOT_COMMANDS
    _tg_call(token, "setMyCommands", {"commands": cmds})
    _tg_call(token, "setMyShortDescription", {"short_description": meta["short_description"]})
    _tg_call(token, "setMyDescription", {"description": meta["description"]})
    _tg_call(token, "setChatMenuButton", {"menu_button": {"type": "commands"}})
    print(f"[{label}] Registered {len(cmds)} commands, profile descriptions & menu button")

    if mode == "webhook" and base_url.startswith("https://"):
        if not webhook_secret:
            raise RuntimeError("WEBHOOK_SECRET_TOKEN must be set when TELEGRAM_MODE=webhook.")
        clean_path = webhook_path if webhook_path.startswith("/") else f"/{webhook_path}"
        webhook_url = f"{base_url}{clean_path}"
        _tg_call(
            token,
            "setWebhook",
            {
                "url": webhook_url,
                "secret_token": webhook_secret,
                "allowed_updates": ["message", "callback_query"],
                "drop_pending_updates": True,
            },
        )
        print(f"[{label}] Webhook configured: {webhook_url}")
    else:
        _tg_call(token, "deleteWebhook", {"drop_pending_updates": True})
        print(f"[{label}] Polling mode active (webhook cleared safely).")


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    file_env = _load_env(root / ".env")

    mode = _env_val(file_env, "TELEGRAM_MODE", "polling").lower()
    base_url = _env_val(file_env, "PUBLIC_BASE_URL").rstrip("/")
    shared_secret = _env_val(file_env, "WEBHOOK_SECRET_TOKEN")

    targets: list[tuple[str, str, str, str]] = []
    alina_tok = _env_val(file_env, "ALINA_BOT_TOKEN")
    ryan_tok = _env_val(file_env, "RYAN_BOT_TOKEN")
    support_tok = _env_val(file_env, "SUPPORT_BOT_TOKEN")
    legacy_tok = _env_val(file_env, "TELEGRAM_BOT_TOKEN")

    if alina_tok:
        targets.append((
            "alina",
            alina_tok,
            _env_val(file_env, "ALINA_WEBHOOK_PATH", BOT_META["alina"]["webhook_path"]),
            _env_val(file_env, "ALINA_WEBHOOK_SECRET_TOKEN") or shared_secret,
        ))
    if ryan_tok:
        targets.append((
            "ryan",
            ryan_tok,
            _env_val(file_env, "RYAN_WEBHOOK_PATH", BOT_META["ryan"]["webhook_path"]),
            _env_val(file_env, "RYAN_WEBHOOK_SECRET_TOKEN") or shared_secret,
        ))
    if support_tok:
        targets.append((
            "support",
            support_tok,
            _env_val(file_env, "SUPPORT_WEBHOOK_PATH", BOT_META["support"]["webhook_path"]),
            _env_val(file_env, "SUPPORT_WEBHOOK_SECRET_TOKEN") or shared_secret,
        ))
    if not targets and legacy_tok:
        targets.append((
            "default",
            legacy_tok,
            _env_val(file_env, "TELEGRAM_WEBHOOK_PATH", BOT_META["default"]["webhook_path"]),
            shared_secret,
        ))

    if not targets:
        print("SKIP: No Telegram bot tokens (ALINA_BOT_TOKEN / RYAN_BOT_TOKEN / TELEGRAM_BOT_TOKEN) set in .env yet.")
        return 0

    print("=== Luvora AI Dual-Bot Telegram Bootstrapper ===")
    for bot_key, token, wh_path, secret in targets:
        _bootstrap_one(bot_key, token, mode, base_url, wh_path, secret)
    print(f"READY: Bootstrapped {len(targets)} Telegram bot(s) successfully.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {_redact(str(exc))}", file=sys.stderr)
        raise SystemExit(1)
