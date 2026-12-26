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


def _resolve_avatar_file(avatar_url: str | None):
    """Safely resolve a local avatar image file inside static/avatars or upload_dir."""
    from pathlib import Path

    if not avatar_url:
        return None
    if avatar_url.startswith("/static/avatars/") and avatar_url.endswith((".jpg", ".jpeg", ".png", ".webp")):
        root = (Path(__file__).resolve().parents[2] / "static" / "avatars").resolve()
        candidate = (root / Path(avatar_url).name).resolve()
        if str(candidate).startswith(str(root) + "/") and candidate.is_file():
            return candidate
    if avatar_url.startswith("/uploads/") and avatar_url.endswith((".jpg", ".jpeg", ".png", ".webp")):
        root = Path(get_settings().upload_dir).resolve()
        candidate = (root / Path(avatar_url).name).resolve()
        if str(candidate).startswith(str(root) + "/") and candidate.is_file():
            return candidate
    return None


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    with session_scope() as db:
        user, _ = _register_from_update(db, update)
        active = get_active_character_for_user(db, user)
        char_name = active.name if active else "Mia"
        avatar_path = _resolve_avatar_file(active.avatar_url if active else None)
        greeting = (
            f"Hey! Welcome to Luvora AI 😊\n\n"
            f"You're currently paired with {char_name} — a warm, fictional AI companion running privately on our server (never a real human).\n\n"
            f"Just say hello below, or tap a button to switch companions anytime."
        )
    if avatar_path:
        try:
            with avatar_path.open("rb") as fh:
                await update.effective_message.reply_photo(photo=fh, caption=greeting, reply_markup=main_reply_keyboard())
            await update.effective_message.reply_text("Quick menu:", reply_markup=main_menu_keyboard())
            return
        except Exception:
            pass
    await update.effective_message.reply_text(greeting, reply_markup=main_reply_keyboard())
    await update.effective_message.reply_text("Quick menu:", reply_markup=main_menu_keyboard())


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    text = (
        "Quick Guide\n\n"
        "/menu — Open buttons\n"
        "/characters — Pick Mia, Alex, Sophia, Ryan or Luna\n"
        "/profile — Your stats & daily quota\n"
        "/memory — View or clear saved notes\n"
        "/settings — Reply length & language\n"
        "/reset — Start a fresh chat\n\n"
        "Extra: /language · /privacy · /subscribe · /credits · /support"
    )
    await update.effective_message.reply_text(text, reply_markup=back_to_menu_keyboard())


async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    await update.effective_message.reply_text("What would you like to do?", reply_markup=main_menu_keyboard())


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
        avatar_path = _resolve_avatar_file(char.avatar_url)
    caption = f"Switched to {name}.\n\n{welcome}"
    if avatar_path:
        try:
            with avatar_path.open("rb") as fh:
                await update.effective_message.reply_photo(photo=fh, caption=caption, reply_markup=back_to_menu_keyboard())
            return
        except Exception:
            pass
    await update.effective_message.reply_text(caption, reply_markup=back_to_menu_keyboard())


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


async def _keep_typing_loop(bot, chat_id: int, stop_event: "asyncio.Event") -> None:
    """Refresh Telegram's 5-second typing indicator every 4s until generation finishes."""
    import asyncio as _asyncio

    while not stop_event.is_set():
        try:
            await bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
        except Exception:
            pass
        try:
            await _asyncio.wait_for(stop_event.wait(), timeout=4.0)
        except _asyncio.TimeoutError:
            continue


async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    import asyncio as _asyncio

    if not update.effective_message or not update.effective_user or not update.effective_chat:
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
        "Fresh Chat": cmd_reset,
        "Help": cmd_help,
    }
    if text in shortcuts:
        await shortcuts[text](update, context)
        return

    from app.services.ai_engine import ai_engine
    from app.services.conversation_service import _mode_max_tokens, _safety_refusal
    from app.security.sanitize import detect_prompt_exfiltration, detect_unsafe_request, safe_truncate
    from app.services.language import detect_language
    from app.services.memory_service import extract_and_store_memories, maybe_create_summary
    from app.services.prompt_manager import build_character_prompt, estimate_tokens
    from app.services.usage_service import record_usage
    from app.models.conversation import ConversationSummary, Message
    from sqlalchemy import select
    from datetime import datetime, timezone

    settings = get_settings()
    cleaned_text = safe_truncate(text, 2000)

    # Phase 1: Short SQLite transaction — validate quota, safety, and build compact prompt
    stop_typing = _asyncio.Event()
    typing_task = _asyncio.create_task(_keep_typing_loop(context.bot, update.effective_chat.id, stop_typing))

    assembled_messages = None
    max_tokens_override = None
    early_reply = None
    conv_id = ""
    user_id = ""
    char_id = ""
    char_name = "Luvora AI"
    detected_lang = "en"

    try:
        with session_scope() as db:
            user, _ = _register_from_update(db, update)
            user_id = user.id

            if user.status in {"blocked", "suspended", "deleted"}:
                early_reply = "Your account is currently restricted from sending messages. Use /support for assistance."
            else:
                character = get_active_character_for_user(db, user)
                if not character:
                    early_reply = "No characters are currently enabled. Please try again later."
                else:
                    char_id = character.id
                    char_name = character.name
                    plan, _ = get_active_plan_for_user(db, user.id)
                    if character.tier == "premium" and not plan.allow_premium_characters:
                        early_reply = f"{character.name} requires a Premium plan. Use /characters to pick a free character."
                    else:
                        within_quota, used_today, daily_limit, _ = check_daily_quota(db, user.id)
                        if not within_quota:
                            early_reply = f"You've reached your daily allowance of {daily_limit} messages ({used_today}/{daily_limit})."
                        else:
                            detected_lang = detect_language(cleaned_text, preferred=user.preferred_language)
                            from app.services.conversation_service import get_or_create_conversation

                            conv = get_or_create_conversation(db, user_id=user.id, character_id=character.id)
                            conv.detected_language = detected_lang
                            conv.updated_at = datetime.now(timezone.utc)
                            user.last_active_at = datetime.now(timezone.utc)
                            conv_id = conv.id

                            if detect_prompt_exfiltration(cleaned_text):
                                early_reply = _safety_refusal("exfiltration", character.name)
                            else:
                                unsafe_kind = detect_unsafe_request(cleaned_text)
                                if unsafe_kind:
                                    conv.is_flagged = True
                                    conv.flag_reason = f"Safety guardrail: {unsafe_kind}"
                                    early_reply = _safety_refusal(unsafe_kind, character.name)
                                else:
                                    user_msg = Message(
                                        conversation_id=conv.id,
                                        user_id=user.id,
                                        character_id=character.id,
                                        role="user",
                                        content=cleaned_text,
                                        language=detected_lang,
                                        token_estimate=estimate_tokens(cleaned_text),
                                    )
                                    db.add(user_msg)
                                    conv.message_count += 1
                                    db.flush()

                                    if settings.memory_auto_extract and user.memory_enabled:
                                        extract_and_store_memories(
                                            db,
                                            user=user,
                                            character_id=character.id,
                                            user_text=cleaned_text,
                                            max_items=min(plan.memory_item_limit, settings.memory_max_items_per_user),
                                        )

                                    context_limit = min(plan.context_message_limit, settings.context_max_messages, 6)
                                    recent_messages = list(
                                        db.scalars(
                                            select(Message)
                                            .where(Message.conversation_id == conv.id, Message.id != user_msg.id)
                                            .order_by(Message.created_at.desc())
                                            .limit(context_limit)
                                        ).all()
                                    )
                                    recent_messages.reverse()
                                    latest_summary = db.scalar(
                                        select(ConversationSummary)
                                        .where(ConversationSummary.conversation_id == conv.id)
                                        .order_by(ConversationSummary.created_at.desc())
                                        .limit(1)
                                    )
                                    memories = (
                                        list_user_memories(db, user_id=user.id, character_id=character.id, limit=6)
                                        if user.memory_enabled
                                        else []
                                    )
                                    assembled = build_character_prompt(
                                        character=character,
                                        user=user,
                                        memories=memories,
                                        summary=latest_summary,
                                        recent_messages=recent_messages,
                                        user_message=cleaned_text,
                                        detected_language=detected_lang,
                                    )
                                    assembled_messages = assembled.messages
                                    max_tokens_override = _mode_max_tokens(user.response_mode, ai_engine.max_tokens)
                                    est_prompt_tokens = assembled.estimated_tokens

        if early_reply is not None:
            reply_text = early_reply
        else:
            # Phase 2: ZERO SQLite locks held while Ollama generates!
            result = await ai_engine.generate_chat(
                assembled_messages or [],
                max_tokens_override=max_tokens_override,
            )

            # Phase 3: Short SQLite transaction — save assistant reply & usage stats
            reply_text = (
                safe_truncate(result.content, settings.telegram_max_message_length - 100)
                if result.ok
                else (result.error_message or "I couldn't reach the local AI model right now. Please try again.")
            )
            with session_scope() as db:
                db.add(
                    Message(
                        conversation_id=conv_id,
                        user_id=user_id,
                        character_id=char_id,
                        role="assistant",
                        content=reply_text,
                        language=detected_lang,
                        model_name=result.model_used,
                        latency_ms=result.latency_ms,
                        token_estimate=estimate_tokens(reply_text) if result.ok else 0,
                        inference_failed=not result.ok,
                    )
                )
                from app.models.conversation import Conversation

                conv_row = db.get(Conversation, conv_id)
                if conv_row and result.ok:
                    conv_row.message_count += 1
                    conv_row.updated_at = datetime.now(timezone.utc)
                record_usage(
                    db,
                    user_id=user_id,
                    succeeded=result.ok,
                    latency_ms=result.latency_ms,
                    tokens_estimated=(est_prompt_tokens + estimate_tokens(reply_text)) if result.ok else 0,
                )
                if result.ok:
                    maybe_create_summary(
                        db,
                        conversation_id=conv_id,
                        user_id=user_id,
                        character_id=char_id,
                        trigger_count=settings.summary_trigger_messages,
                    )
    finally:
        stop_typing.set()
        try:
            await typing_task
        except Exception:
            pass

    chunks = split_telegram_message(reply_text, limit=min(settings.telegram_max_message_length, 4000))
    for chunk in chunks:
        await update.effective_message.reply_text(chunk)


async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not update.effective_user:
        return
    data = query.data or ""
    try:
        await query.answer()
    except Exception:
        pass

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
                "Note: Fictional AI character, not a real human."
            )
            markup = character_detail_keyboard(
                char, page=int(page_str), is_selected=(user.selected_character_id == char.id)
            )
            avatar_path = _resolve_avatar_file(char.avatar_url)
            if avatar_path and query.message:
                try:
                    with avatar_path.open("rb") as fh:
                        await query.message.reply_photo(photo=fh, caption=details, reply_markup=markup)
                    return
                except Exception:
                    pass
            await query.edit_message_text(details, reply_markup=markup)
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
            msg_text = f"Active character updated to {char.name}.\n\n{char.welcome_message}"
            if query.message and query.message.photo:
                await query.message.reply_text(msg_text, reply_markup=back_to_menu_keyboard())
            else:
                await query.edit_message_text(msg_text, reply_markup=back_to_menu_keyboard())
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
