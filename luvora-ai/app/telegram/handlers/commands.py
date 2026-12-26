"""All 14 required Telegram bot commands plus safe chunking and callback routing."""

from __future__ import annotations

import json
import logging
from io import BytesIO

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from app.config import get_settings
from app.database import session_scope
from app.services.character_service import get_character_by_slug, list_characters
from app.services.conversation_service import (
    get_active_character_for_user,
    get_or_register_telegram_user,
    handle_user_message,
    reset_user_conversation,
)
from app.services.language import language_display_name
from app.services.memory_service import delete_all_user_memories, list_user_memories
from app.services.usage_service import (
    check_daily_quota,
    delete_user_account,
    export_user_data,
    get_active_plan_for_user,
)
from app.telegram.keyboards.menus import (
    back_to_menu_keyboard,
    character_detail_keyboard,
    character_list_keyboard,
    confirm_keyboard,
    language_keyboard,
    main_menu_keyboard,
    main_reply_keyboard,
    memory_keyboard,
    settings_keyboard,
)

logger = logging.getLogger(__name__)


def split_telegram_message(text: str, limit: int = 4000) -> list[str]:
    """Safely split long responses to respect Telegram's 4096-character limit."""
    content = (text or "").strip()
    if not content:
        return []
    chunks: list[str] = []
    while len(content) > limit:
        cut = content.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = content.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(content[:cut].strip())
        content = content[cut:].strip()
    if content:
        chunks.append(content)
    return chunks


def _register_from_update(db, update: Update):
    tg_user = update.effective_user
    chat = update.effective_chat
    assert tg_user is not None
    return get_or_register_telegram_user(
        db,
        telegram_user_id=tg_user.id,
        chat_id=chat.id if chat else None,
        username=tg_user.username,
        first_name=tg_user.first_name or "",
        last_name=tg_user.last_name or "",
        language_code=tg_user.language_code,
        is_bot=bool(tg_user.is_bot),
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    with session_scope() as db:
        user, _ = _register_from_update(db, update)
        active = get_active_character_for_user(db, user)
        char_name = active.name if active else "Mia"
        greeting = (
            f"Welcome to Luvora AI!\n\n"
            f"I host fictional, friendly AI companion characters running privately on a self-hosted local model. "
            f"Every character is clearly an AI — never a real human.\n\n"
            f"Currently selected: {char_name}\n"
            f"Send a message anytime to chat, or use /menu to explore characters, memory, language, and settings."
        )
    await update.effective_message.reply_text(greeting, reply_markup=main_reply_keyboard())
    await update.effective_message.reply_text("Quick navigation:", reply_markup=main_menu_keyboard())


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    text = (
        "Luvora AI Commands\n\n"
        "/start — Welcome & quick start\n"
        "/menu — Interactive navigation menu\n"
        "/characters — Browse AI companion characters\n"
        "/select <name> — Switch active character (e.g. /select alex)\n"
        "/profile — Your account, active character & quota\n"
        "/memory — View, toggle, or delete saved memories\n"
        "/settings — Response length, language & memory preferences\n"
        "/language — Switch English, Urdu, Roman Urdu, or Auto\n"
        "/reset — Clear current character chat history\n"
        "/privacy — Privacy summary, data export & account deletion\n"
        "/subscribe — View Free & Premium plans\n"
        "/credits — Check your credit balance\n"
        "/support — Contact support\n"
        "/help — Show this guide"
    )
    await update.effective_message.reply_text(text, reply_markup=back_to_menu_keyboard())


async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    await update.effective_message.reply_text("Luvora AI Menu — choose an option below:", reply_markup=main_menu_keyboard())


async def cmd_characters(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    with session_scope() as db:
        user, _ = _register_from_update(db, update)
        chars = list_characters(db, enabled_only=True)
        plan, _ = get_active_plan_for_user(db, user.id)
        markup = character_list_keyboard(
            chars,
            selected_id=user.selected_character_id,
            page=0,
            allow_premium=plan.allow_premium_characters,
        )
    await update.effective_message.reply_text(
        "Choose an AI companion character. Each keeps its own personality and separate conversation history:",
        reply_markup=markup,
    )


async def cmd_select(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    args = context.args or []
    if not args:
        await cmd_characters(update, context)
        return
    slug = args[0].lower().strip()
    with session_scope() as db:
        user, _ = _register_from_update(db, update)
        char = get_character_by_slug(db, slug)
        if not char or not char.is_enabled:
            await update.effective_message.reply_text(
                f"Character '{slug}' was not found. Use /characters to see available options."
            )
            return
        plan, _ = get_active_plan_for_user(db, user.id)
        if char.tier == "premium" and not plan.allow_premium_characters:
            await update.effective_message.reply_text(
                f"{char.name} is on the Premium tier. Use /subscribe to review plans or /characters to choose a free character."
            )
            return
        user.selected_character_id = char.id
        welcome = char.welcome_message
        name = char.name
    await update.effective_message.reply_text(f"Switched to {name}.\n\n{welcome}", reply_markup=back_to_menu_keyboard())


async def cmd_profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    with session_scope() as db:
        user, _ = _register_from_update(db, update)
        active = get_active_character_for_user(db, user)
        _, used_today, daily_limit, plan = check_daily_quota(db, user.id)
        mem_count = len(list_user_memories(db, user_id=user.id, limit=200))
        text = (
            "Your Luvora AI Profile\n\n"
            f"Name: {user.preferred_nickname or user.display_name}\n"
            f"Account status: {user.status}\n"
            f"Active character: {active.name if active else 'None'}\n"
            f"Plan: {plan.name}\n"
            f"Daily messages: {used_today} / {daily_limit}\n"
            f"Credits: {user.credit_balance}\n"
            f"Language: {language_display_name(user.preferred_language)}\n"
            f"Response mode: {user.response_mode}\n"
            f"Saved memory items: {mem_count} ({'ON' if user.memory_enabled else 'OFF'})"
        )
    await update.effective_message.reply_text(text, reply_markup=back_to_menu_keyboard())


async def cmd_memory(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    with session_scope() as db:
        user, _ = _register_from_update(db, update)
        mems = list_user_memories(db, user_id=user.id, limit=20)
        enabled = user.memory_enabled
        if not mems:
            body = "You have no saved memories yet."
        else:
            lines = [f"• {m.category}: {m.memory_key} = {m.memory_value}" for m in mems]
            body = "\n".join(lines)
        text = (
            f"Your Saved Memory ({'Enabled' if enabled else 'Disabled'})\n\n"
            f"{body}\n\n"
            "Sensitive info (emails, phone numbers, IDs, passwords, addresses) is never saved automatically."
        )
        markup = memory_keyboard(has_memories=bool(mems))
    await update.effective_message.reply_text(text, reply_markup=markup)


async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    with session_scope() as db:
        user, _ = _register_from_update(db, update)
        markup = settings_keyboard(
            memory_enabled=user.memory_enabled,
            response_mode=user.response_mode,
            language=language_display_name(user.preferred_language),
        )
    await update.effective_message.reply_text(
        "Adjust your conversation preferences below:",
        reply_markup=markup,
    )


async def cmd_language(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    with session_scope() as db:
        user, _ = _register_from_update(db, update)
        markup = language_keyboard(user.preferred_language)
    await update.effective_message.reply_text(
        "Choose your preferred language (Auto detects English, Urdu script, and Roman Urdu):",
        reply_markup=markup,
    )


async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    await update.effective_message.reply_text(
        "Reset conversation history with your currently selected character? Saved profile preferences stay intact.",
        reply_markup=confirm_keyboard("reset:confirm", "menu:home", "Yes, reset chat"),
    )


async def cmd_privacy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    text = (
        "Privacy & Data Controls\n\n"
        "• Conversations are isolated per user and stored locally on the self-hosted server.\n"
        "• Private messages are not displayed in the admin dashboard by default.\n"
        "• Exceptional moderation access requires a logged reason.\n"
        "• You can inspect/delete memory via /memory, export your data as JSON, or delete your account permanently."
    )
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    markup = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Export My Data (JSON)", callback_data="privacy:export")],
            [InlineKeyboardButton("Delete My Account", callback_data="privacy:delete_confirm")],
            [InlineKeyboardButton("← Back to Menu", callback_data="menu:home")],
        ]
    )
    await update.effective_message.reply_text(text, reply_markup=markup)


async def cmd_subscribe(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    with session_scope() as db:
        user, _ = _register_from_update(db, update)
        plan, sub = get_active_plan_for_user(db, user.id)
        expiry = sub.expires_at.strftime("%Y-%m-%d UTC") if sub and sub.expires_at else "No expiry"
    text = (
        "Luvora AI Plans\n\n"
        f"Your current plan: {plan.name} ({expiry})\n\n"
        "Free Plan\n"
        "• Daily message allowance (configured by admin, default 25/day)\n"
        "• Access to Mia, Alex, and Sophia\n"
        "• Standard context memory\n\n"
        "Premium Plan\n"
        "• Higher daily message allowance (default 120/day)\n"
        "• Access to Ryan and Luna plus all free characters\n"
        "• Extended context window where server RAM permits\n\n"
        "Automated payment checkout is not enabled in v1. Contact /support for manual plan activation."
    )
    await update.effective_message.reply_text(text, reply_markup=back_to_menu_keyboard())


async def cmd_credits(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    with session_scope() as db:
        user, _ = _register_from_update(db, update)
        _, used_today, daily_limit, plan = check_daily_quota(db, user.id)
        balance = user.credit_balance
    text = (
        "Credits & Daily Usage\n\n"
        f"Credit balance: {balance}\n"
        f"Plan: {plan.name}\n"
        f"Messages used today: {used_today} / {daily_limit}\n"
        "Quotas reset daily at 00:00 UTC. Every credit adjustment is recorded in an audit ledger."
    )
    await update.effective_message.reply_text(text, reply_markup=back_to_menu_keyboard())


async def cmd_support(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    settings = get_settings()
    await update.effective_message.reply_text(
        f"Need help with Luvora AI? Reach the server operator at {settings.support_contact}.",
        reply_markup=back_to_menu_keyboard(),
    )


async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    text = (update.effective_message.text or "").strip()
    if not text:
        return

    # Route reply keyboard shortcut labels cleanly
    shortcuts = {
        "Characters": cmd_characters,
        "Profile": cmd_profile,
        "Memory": cmd_memory,
        "Settings": cmd_settings,
        "Credits": cmd_credits,
        "Help": cmd_help,
    }
    if text in shortcuts:
        await shortcuts[text](update, context)
        return

    try:
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
    except Exception:
        pass

    with session_scope() as db:
        user, _ = _register_from_update(db, update)
        turn = await handle_user_message(db, user=user, text=text)

    settings = get_settings()
    chunks = split_telegram_message(turn.reply_text, limit=min(settings.telegram_max_message_length, 4000))
    for chunk in chunks:
        await update.effective_message.reply_text(chunk)


async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not update.effective_user:
        return
    data = query.data or ""
    await query.answer()

    if data == "noop":
        return

    with session_scope() as db:
        user, _ = _register_from_update(db, update)

        if data == "menu:home":
            await query.edit_message_text("Luvora AI Menu — choose an option below:", reply_markup=main_menu_keyboard())
            return

        if data.startswith("menu:characters:"):
            page = int(data.split(":")[-1])
            chars = list_characters(db, enabled_only=True)
            plan, _ = get_active_plan_for_user(db, user.id)
            markup = character_list_keyboard(
                chars,
                selected_id=user.selected_character_id,
                page=page,
                allow_premium=plan.allow_premium_characters,
            )
            await query.edit_message_text("Choose an AI companion character:", reply_markup=markup)
            return

        if data.startswith("char:view:"):
            _, _, slug, page_str = data.split(":", 3)
            char = get_character_by_slug(db, slug)
            if not char:
                await query.edit_message_text("Character not found.", reply_markup=back_to_menu_keyboard())
                return
            details = (
                f"{char.name} — {char.tagline}\n"
                f"Tier: {char.tier.title()}\n\n"
                f"{char.description}\n\n"
                f"Interests: {char.interests}\n"
                f"Languages: {char.language_preferences}\n\n"
                "Note: This is a fictional AI character, not a real person."
            )
            await query.edit_message_text(
                details,
                reply_markup=character_detail_keyboard(
                    char, page=int(page_str), is_selected=(user.selected_character_id == char.id)
                ),
            )
            return

        if data.startswith("char:select:"):
            slug = data.split(":", 2)[2]
            char = get_character_by_slug(db, slug)
            if not char or not char.is_enabled:
                await query.edit_message_text("Character is unavailable.", reply_markup=back_to_menu_keyboard())
                return
            plan, _ = get_active_plan_for_user(db, user.id)
            if char.tier == "premium" and not plan.allow_premium_characters:
                await query.edit_message_text(
                    f"{char.name} requires a Premium plan. Use /subscribe for details.",
                    reply_markup=back_to_menu_keyboard(),
                )
                return
            user.selected_character_id = char.id
            await query.edit_message_text(
                f"Active character updated to {char.name}.\n\n{char.welcome_message}",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        if data == "menu:profile":
            active = get_active_character_for_user(db, user)
            _, used_today, daily_limit, plan = check_daily_quota(db, user.id)
            await query.edit_message_text(
                f"Profile\nCharacter: {active.name if active else 'None'}\n"
                f"Plan: {plan.name}\nToday: {used_today}/{daily_limit}\n"
                f"Credits: {user.credit_balance}\nLanguage: {language_display_name(user.preferred_language)}",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        if data == "menu:memory":
            mems = list_user_memories(db, user_id=user.id, limit=20)
            body = "\n".join(f"• {m.category}: {m.memory_key} = {m.memory_value}" for m in mems) or "No saved memories yet."
            await query.edit_message_text(
                f"Saved Memory ({'ON' if user.memory_enabled else 'OFF'})\n\n{body}",
                reply_markup=memory_keyboard(has_memories=bool(mems)),
            )
            return

        if data == "memory:delete_confirm":
            await query.edit_message_text(
                "Delete all saved memory items permanently?",
                reply_markup=confirm_keyboard("memory:delete_yes", "menu:memory", "Delete Memory"),
            )
            return

        if data == "memory:delete_yes":
            removed = delete_all_user_memories(db, user_id=user.id)
            await query.edit_message_text(
                f"Deleted {removed} saved memory item(s).",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        if data == "menu:settings":
            await query.edit_message_text(
                "Conversation Settings:",
                reply_markup=settings_keyboard(
                    memory_enabled=user.memory_enabled,
                    response_mode=user.response_mode,
                    language=language_display_name(user.preferred_language),
                ),
            )
            return

        if data == "settings:toggle_memory":
            user.memory_enabled = not user.memory_enabled
            await query.edit_message_text(
                f"Auto-memory is now {'ENABLED' if user.memory_enabled else 'DISABLED'}.",
                reply_markup=settings_keyboard(
                    memory_enabled=user.memory_enabled,
                    response_mode=user.response_mode,
                    language=language_display_name(user.preferred_language),
                ),
            )
            return

        if data.startswith("settings:mode:"):
            mode = data.split(":")[-1]
            if mode in {"short", "normal", "detailed"}:
                user.response_mode = mode
            await query.edit_message_text(
                f"Response mode set to {user.response_mode}.",
                reply_markup=settings_keyboard(
                    memory_enabled=user.memory_enabled,
                    response_mode=user.response_mode,
                    language=language_display_name(user.preferred_language),
                ),
            )
            return

        if data == "menu:language":
            await query.edit_message_text("Select your preferred language:", reply_markup=language_keyboard(user.preferred_language))
            return

        if data.startswith("lang:set:"):
            lang = data.split(":")[-1]
            if lang in {"auto", "en", "ur", "roman_ur"}:
                user.preferred_language = lang
            await query.edit_message_text(
                f"Language preference updated to {language_display_name(user.preferred_language)}.",
                reply_markup=language_keyboard(user.preferred_language),
            )
            return

        if data == "menu:reset_confirm":
            await query.edit_message_text(
                "Reset your chat history with your current character?",
                reply_markup=confirm_keyboard("reset:confirm", "menu:home", "Yes, reset"),
            )
            return

        if data == "reset:confirm":
            removed = reset_user_conversation(db, user=user, character_id=user.selected_character_id)
            await query.edit_message_text(
                f"Cleared {removed} message(s) from your current character conversation.",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        if data == "menu:subscribe":
            plan, _ = get_active_plan_for_user(db, user.id)
            await query.edit_message_text(
                f"Current plan: {plan.name}\nCredits: {user.credit_balance}\nUse /subscribe for full plan comparison.",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        if data == "menu:privacy":
            await query.edit_message_text(
                "Use /privacy to export your data as JSON or delete your account.",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        if data == "privacy:export":
            payload = export_user_data(db, user.id)
            buf = BytesIO(json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"))
            buf.name = "luvora-ai-data-export.json"
            if query.message:
                await query.message.reply_document(document=buf, caption="Your Luvora AI data export.")
            return

        if data == "privacy:delete_confirm":
            await query.edit_message_text(
                "This permanently deletes your account, conversations, and saved memories. Continue?",
                reply_markup=confirm_keyboard("privacy:delete_yes", "menu:home", "Delete Forever"),
            )
            return

        if data == "privacy:delete_yes":
            delete_user_account(db, user.id)
            await query.edit_message_text("Your account and all associated data have been permanently deleted.")
            return


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Unhandled Telegram bot error: %s", context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "Something went wrong while handling your request. Please try again in a moment."
            )
        except Exception:
            pass
