"""Telegram Application builder supporting webhook (HTTPS) and polling modes with full auto-registration."""

from __future__ import annotations

import logging

from telegram import BotCommand, MenuButtonCommands, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from app.config import get_settings
from app.security.sanitize import redact_secrets
from app.telegram.handlers.commands import (
    cmd_characters,
    cmd_credits,
    cmd_help,
    cmd_language,
    cmd_memory,
    cmd_menu,
    cmd_privacy,
    cmd_profile,
    cmd_reset,
    cmd_select,
    cmd_settings,
    cmd_start,
    cmd_subscribe,
    cmd_support,
    error_handler,
    handle_callback_query,
    handle_text_message,
)

logger = logging.getLogger(__name__)

BOT_SHORT_DESCRIPTION = (
    "Luvora AI — Self-hosted multi-character AI companion bot. Every character is clearly an AI."
)
BOT_DESCRIPTION = (
    "Welcome to Luvora AI!\n\n"
    "Chat with distinct fictional AI companion characters (Mia, Alex, Sophia, Ryan, Luna) running privately on a self-hosted local model.\n\n"
    "Use /menu for interactive buttons, /characters to switch companions, /language for English/Urdu/Roman Urdu, and /privacy to export or delete your data anytime."
)

BOT_COMMANDS = [
    BotCommand("start", "Welcome and quick start"),
    BotCommand("menu", "Open navigation menu"),
    BotCommand("characters", "Browse AI characters"),
    BotCommand("select", "Switch active character"),
    BotCommand("profile", "View account profile and quota"),
    BotCommand("memory", "Inspect or manage saved memory"),
    BotCommand("settings", "Response mode and preferences"),
    BotCommand("language", "Choose English, Urdu, or Roman Urdu"),
    BotCommand("reset", "Reset current character chat"),
    BotCommand("privacy", "Privacy, export, and account deletion"),
    BotCommand("subscribe", "View Free and Premium plans"),
    BotCommand("credits", "Check credit balance"),
    BotCommand("support", "Contact support"),
    BotCommand("help", "Command reference"),
]


def build_telegram_application() -> Application | None:
    """Create and configure python-telegram-bot Application if token is configured."""
    settings = get_settings()
    if not settings.telegram_bot_token:
        logger.warning("TELEGRAM_BOT_TOKEN is not configured; Telegram bot disabled.")
        return None

    app = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .connect_timeout(settings.telegram_request_timeout)
        .read_timeout(settings.telegram_request_timeout)
        .write_timeout(settings.telegram_request_timeout)
        .concurrent_updates(4)
        .build()
    )

    command_map = {
        "start": cmd_start,
        "help": cmd_help,
        "menu": cmd_menu,
        "characters": cmd_characters,
        "select": cmd_select,
        "profile": cmd_profile,
        "memory": cmd_memory,
        "settings": cmd_settings,
        "language": cmd_language,
        "reset": cmd_reset,
        "privacy": cmd_privacy,
        "subscribe": cmd_subscribe,
        "credits": cmd_credits,
        "support": cmd_support,
    }
    for name, handler in command_map.items():
        app.add_handler(CommandHandler(name, handler))

    app.add_handler(CallbackQueryHandler(handle_callback_query))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
    app.add_error_handler(error_handler)
    return app


async def register_bot_commands(app: Application) -> None:
    """Auto-configure all 14 commands, bot profile descriptions, and persistent '/' menu button."""
    try:
        await app.bot.set_my_commands(BOT_COMMANDS)
        await app.bot.set_my_short_description(short_description=BOT_SHORT_DESCRIPTION)
        await app.bot.set_my_description(description=BOT_DESCRIPTION)
        await app.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
        logger.info("Registered %d Telegram commands, profile descriptions, and menu button.", len(BOT_COMMANDS))
    except Exception as exc:
        logger.warning("Could not complete Telegram bot auto-registration: %s", redact_secrets(str(exc)))


async def process_webhook_update(app: Application, payload: dict) -> None:
    update = Update.de_json(payload, app.bot)
    await app.process_update(update)


def run_polling() -> None:
    """Standalone entry point for polling mode (systemd or local testing without HTTPS domain)."""
    app = build_telegram_application()
    if not app:
        raise SystemExit("TELEGRAM_BOT_TOKEN must be set in .env to run polling mode.")
    logger.info("Starting Luvora AI Telegram bot in polling mode...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    run_polling()
