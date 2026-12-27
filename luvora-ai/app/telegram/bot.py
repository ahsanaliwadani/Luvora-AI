"""Telegram Application builder supporting dual independent bots (Alina & Ryan) in webhook or polling mode."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal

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
from app.services.bot_registry import BOT_SPECS, normalize_bot_key
from app.telegram.handlers.commands import (
    cmd_ageverify,
    cmd_characters,
    cmd_credits,
    cmd_help,
    cmd_language,
    cmd_link,
    cmd_memory,
    cmd_menu,
    cmd_photo,
    cmd_privacy,
    cmd_profile,
    cmd_reset,
    cmd_select,
    cmd_settings,
    cmd_start,
    cmd_story,
    cmd_subscribe,
    cmd_support,
    cmd_vibe,
    cmd_voice,
    error_handler,
    handle_callback_query,
    handle_text_message,
)

logger = logging.getLogger(__name__)

BOT_SHORT_DESCRIPTION = BOT_SPECS["default"]["short_description"]
BOT_DESCRIPTION = BOT_SPECS["default"]["description"]

BOT_COMMANDS = [
    BotCommand("menu", "Quick interactive menu"),
    BotCommand("vibe", "Switch Romantic / Playful / Mature 18+ vibe"),
    BotCommand("photo", "Get a cute SFW photo from your companion"),
    BotCommand("voice", "Get a sweet voice note from your companion"),
    BotCommand("ageverify", "Verify 18+ age for Mature Romance"),
    BotCommand("story", "Set our custom backstory"),
    BotCommand("characters", "Companion info or switch"),
    BotCommand("subscribe", "Plans, Premium & Promo codes"),
    BotCommand("support", "Help, tickets & billing desk"),
    BotCommand("profile", "Bond meter, stats & quota"),
    BotCommand("memory", "View or clear saved memories"),
    BotCommand("language", "English / Urdu / Roman Urdu"),
    BotCommand("link", "Link WhatsApp to share VIP"),
    BotCommand("settings", "Reply length & preferences"),
    BotCommand("reset", "Start a fresh chat"),
    BotCommand("help", "Quick guide"),
]

SUPPORT_COMMANDS = [
    BotCommand("start", "Open Subscription & Support Desk"),
    BotCommand("plans", "View Free & Premium plans"),
    BotCommand("subscribe", "Upgrade plan / submit payment"),
    BotCommand("redeem", "Redeem promo or coupon code"),
    BotCommand("status", "Check active plan & credits"),
    BotCommand("link", "Link WhatsApp to share VIP"),
    BotCommand("human", "Talk to Human Admin"),
    BotCommand("ticket", "Open a support ticket"),
    BotCommand("help", "Support & billing guide"),
]


def _attach_handlers(app: Application, bot_key: str = "default") -> None:
    if bot_key == "support":
        from app.telegram.handlers.support_bot import (
            cmd_support_human,
            cmd_support_plans,
            cmd_support_redeem,
            cmd_support_start,
            cmd_support_status,
            cmd_support_ticket,
            handle_support_callback,
            handle_support_photo,
            handle_support_text,
        )

        support_map = {
            "start": cmd_support_start,
            "help": cmd_support_start,
            "plans": cmd_support_plans,
            "subscribe": cmd_support_plans,
            "redeem": cmd_support_redeem,
            "status": cmd_support_status,
            "credits": cmd_support_status,
            "ticket": cmd_support_ticket,
            "support": cmd_support_ticket,
            "human": cmd_support_human,
            "link": cmd_link,
        }
        for name, handler in support_map.items():
            app.add_handler(CommandHandler(name, handler))
        app.add_handler(CallbackQueryHandler(handle_support_callback))
        app.add_handler(MessageHandler(filters.PHOTO, handle_support_photo))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_support_text))
        app.add_error_handler(error_handler)
        return

    from app.telegram.handlers.commands import cmd_redeem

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
        "plans": cmd_subscribe,
        "redeem": cmd_redeem,
        "credits": cmd_credits,
        "support": cmd_support,
        "link": cmd_link,
        "vibe": cmd_vibe,
        "photo": cmd_photo,
        "voice": cmd_voice,
        "ageverify": cmd_ageverify,
        "story": cmd_story,
    }
    for name, handler in command_map.items():
        app.add_handler(CommandHandler(name, handler))

    app.add_handler(CallbackQueryHandler(handle_callback_query))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
    app.add_error_handler(error_handler)


def build_telegram_application(bot_key: str | None = None) -> Application | None:
    """Create and configure a python-telegram-bot Application for Alina, Ryan, or legacy default."""
    settings = get_settings()
    if bot_key is None:
        configured = settings.configured_bot_keys()
        if "default" in configured:
            key = "default"
        elif configured:
            key = configured[0]
        else:
            logger.warning("No Telegram bot tokens configured; Telegram bot disabled.")
            return None
    else:
        key = normalize_bot_key(bot_key)

    token = settings.bot_token_for(key)
    if not token:
        logger.warning("Telegram bot token for '%s' is not configured; skipping.", key)
        return None

    app = (
        Application.builder()
        .token(token)
        .connect_timeout(settings.telegram_request_timeout)
        .read_timeout(settings.telegram_request_timeout)
        .write_timeout(settings.telegram_request_timeout)
        .concurrent_updates(4)
        .build()
    )
    app.bot_data["bot_key"] = key
    app.bot_data["bot_display_name"] = BOT_SPECS.get(key, BOT_SPECS["default"])["display_name"]
    _attach_handlers(app, bot_key=key)
    return app


def build_all_telegram_applications(only_keys: list[str] | None = None) -> dict[str, Application]:
    """Build independent Application instances for all configured bots (Alina, Ryan, Support, or legacy)."""
    settings = get_settings()
    keys = only_keys if only_keys is not None else settings.configured_bot_keys()
    apps: dict[str, Application] = {}
    for raw_key in keys:
        key = normalize_bot_key(raw_key)
        app = build_telegram_application(key)
        if app is not None:
            apps[key] = app
    return apps


async def register_bot_commands(app: Application, bot_key: str | None = None) -> None:
    """Auto-configure commands, bot profile descriptions, and persistent '/' menu button."""
    key = normalize_bot_key(bot_key or (app.bot_data or {}).get("bot_key"))
    spec = BOT_SPECS.get(key, BOT_SPECS["default"])
    cmds = SUPPORT_COMMANDS if key == "support" else BOT_COMMANDS
    try:
        await app.bot.set_my_commands(cmds)
        await app.bot.set_my_short_description(short_description=spec["short_description"])
        await app.bot.set_my_description(description=spec["description"])
        await app.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
        logger.info("Registered Telegram commands & description for bot '%s'.", key)
    except Exception as exc:
        logger.warning(
            "Could not complete Telegram bot '%s' auto-registration: %s",
            key,
            redact_secrets(str(exc)),
        )


async def process_webhook_update(app: Application, payload: dict) -> None:
    update = Update.de_json(payload, app.bot)
    await app.process_update(update)


async def _run_polling_async(only_keys: list[str] | None = None) -> None:
    from app.config import load_telegram_tokens_from_db
    from app.database import init_db, session_scope
    from app.security.sanitize import SecretRedactingFilter
    from app.services.ai_engine import ai_engine
    from app.services.cloud_ai_router import cloud_ai_router

    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    redactor = SecretRedactingFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(redactor)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    init_db()
    with session_scope() as db:
        ai_engine.load_runtime_settings_from_db(db)
        cloud_ai_router.load_from_db(db)
        tokens_loaded = load_telegram_tokens_from_db(db)
    logger.info("Telegram polling worker loaded %d DB token override(s).", tokens_loaded)
    logger.info(
        "Telegram polling worker AI config loaded (mode=%s, keys=%d, tier1=%s, tier2=%s, tg_mode=%s, bots=%s)",
        cloud_ai_router.mode,
        cloud_ai_router.key_count,
        cloud_ai_router.primary_model,
        cloud_ai_router.fast_model,
        settings.effective_telegram_mode,
        ",".join(settings.configured_bot_keys()) or "none",
    )
    if settings.effective_telegram_mode == "webhook":
        logger.warning(
            "WARNING: TELEGRAM_MODE=webhook is active with PUBLIC_BASE_URL! "
            "Running luvora-bot-polling alongside webhook mode will conflict with Telegram getUpdates."
        )

    apps = build_all_telegram_applications(only_keys=only_keys)
    if not apps:
        raise SystemExit(
            "At least one Telegram token (ALINA_BOT_TOKEN, RYAN_BOT_TOKEN, SUPPORT_BOT_TOKEN, or TELEGRAM_BOT_TOKEN) must be set."
        )

    started: list[tuple[str, Application]] = []
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    try:
        for key, app in apps.items():
            try:
                await app.initialize()
                await app.start()
                if settings.effective_telegram_mode == "polling":
                    try:
                        await app.bot.delete_webhook(drop_pending_updates=False)
                    except Exception as wh_exc:
                        logger.warning(
                            "Could not clear webhook for '%s' before polling: %s",
                            key,
                            redact_secrets(str(wh_exc)),
                        )
                await register_bot_commands(app, bot_key=key)
                if app.updater is not None:
                    await app.updater.start_polling(
                        drop_pending_updates=False,
                        bootstrap_retries=-1,
                    )
                started.append((key, app))
                logger.info("Started Luvora AI Telegram bot '%s' in polling mode.", key)
            except Exception as exc:
                logger.error(
                    "Failed to start Telegram bot '%s' (other bots will continue): %s",
                    key,
                    redact_secrets(str(exc)),
                )
                try:
                    if app.updater is not None and app.updater.running:
                        await app.updater.stop()
                except Exception:
                    pass
                try:
                    await app.stop()
                except Exception:
                    pass
                try:
                    await app.shutdown()
                except Exception:
                    pass
        if not started:
            raise SystemExit("No Telegram bots could start in polling mode; check journalctl logs above.")
        await stop_event.wait()
    finally:
        for key, app in reversed(started):
            try:
                if app.updater is not None and app.updater.running:
                    await app.updater.stop()
            except Exception as exc:
                logger.warning("Error stopping polling updater for '%s': %s", key, redact_secrets(str(exc)))
            try:
                await app.stop()
                await app.shutdown()
            except Exception as exc:
                logger.warning("Error shutting down bot '%s': %s", key, redact_secrets(str(exc)))


def run_polling(only_keys: list[str] | None = None) -> None:
    """Standalone entry point running Alina, Ryan, or legacy polling bot(s) simultaneously."""
    asyncio.run(_run_polling_async(only_keys=only_keys))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Luvora AI Telegram bot(s) in polling mode.")
    parser.add_argument(
        "--bot",
        choices=["all", "alina", "ryan", "support", "default"],
        default="all",
        help="Run all configured bots simultaneously (default) or target a single bot.",
    )
    args = parser.parse_args()
    keys = None if args.bot == "all" else [args.bot]
    run_polling(only_keys=keys)
