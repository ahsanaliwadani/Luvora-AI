#!/usr/bin/env python3
"""Zero-dependency one-click Telegram bot bootstrapper for Luvora AI.

Reads .env (never logs tokens), verifies bot identity via getMe, registers all 14
required slash commands, sets profile descriptions, enables the persistent '/' menu
button, and configures webhook (with secret token) or clears it for polling mode.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

BOT_SHORT_DESCRIPTION = (
    "Luvora AI — Self-hosted multi-character AI companion bot. Every character is clearly an AI."
)
BOT_DESCRIPTION = (
    "Welcome to Luvora AI!\n\n"
    "Chat with distinct fictional AI companion characters (Mia, Alex, Sophia, Ryan, Luna) running privately on a self-hosted local model.\n\n"
    "Use /menu for interactive buttons, /characters to switch companions, /language for English/Urdu/Roman Urdu, and /privacy to export or delete your data anytime."
)

BOT_COMMANDS = [
    {"command": "start", "description": "Welcome and quick start"},
    {"command": "menu", "description": "Open navigation menu"},
    {"command": "characters", "description": "Browse AI characters"},
    {"command": "select", "description": "Switch active character"},
    {"command": "profile", "description": "View account profile and quota"},
    {"command": "memory", "description": "Inspect or manage saved memory"},
    {"command": "settings", "description": "Response mode and preferences"},
    {"command": "language", "description": "Choose English, Urdu, or Roman Urdu"},
    {"command": "reset", "description": "Reset current character chat"},
    {"command": "privacy", "description": "Privacy, export, and account deletion"},
    {"command": "subscribe", "description": "View Free and Premium plans"},
    {"command": "credits", "description": "Check credit balance"},
    {"command": "support", "description": "Contact support"},
    {"command": "help", "description": "Command reference"},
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


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    env_file = root / ".env"
    file_env = _load_env(env_file)

    token = os.environ.get("TELEGRAM_BOT_TOKEN") or file_env.get("TELEGRAM_BOT_TOKEN", "")
    mode = (os.environ.get("TELEGRAM_MODE") or file_env.get("TELEGRAM_MODE", "polling")).lower().strip()
    base_url = (os.environ.get("PUBLIC_BASE_URL") or file_env.get("PUBLIC_BASE_URL", "")).rstrip("/")
    webhook_secret = os.environ.get("WEBHOOK_SECRET_TOKEN") or file_env.get("WEBHOOK_SECRET_TOKEN", "")

    if not token:
        print("SKIP: TELEGRAM_BOT_TOKEN is not set in .env yet.")
        return 0

    print("=== Luvora AI One-Click Telegram Bot Bootstrapper ===")
    me = _tg_call(token, "getMe")["result"]
    bot_username = me.get("username", "unknown")
    print(f"[1/5] Connected bot: @{bot_username} (id={me.get('id')})")

    _tg_call(token, "setMyCommands", {"commands": BOT_COMMANDS})
    print(f"[2/5] Registered {len(BOT_COMMANDS)} slash commands")

    _tg_call(token, "setMyShortDescription", {"short_description": BOT_SHORT_DESCRIPTION})
    _tg_call(token, "setMyDescription", {"description": BOT_DESCRIPTION})
    print("[3/5] Updated bot short description and welcome description")

    _tg_call(token, "setChatMenuButton", {"menu_button": {"type": "commands"}})
    print("[4/5] Enabled persistent Telegram '/' command menu button")

    if mode == "webhook" and base_url.startswith("https://"):
        if not webhook_secret:
            raise RuntimeError("WEBHOOK_SECRET_TOKEN must be set when TELEGRAM_MODE=webhook.")
        webhook_url = f"{base_url}/api/telegram/webhook"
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
        print(f"[5/5] Webhook configured with secret verification: {webhook_url}")
    else:
        _tg_call(token, "deleteWebhook", {"drop_pending_updates": True})
        print("[5/5] Polling mode active (webhook cleared safely).")

    print(f"READY: @{bot_username} is fully configured and ready to chat.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {_redact(str(exc))}", file=sys.stderr)
        raise SystemExit(1)
