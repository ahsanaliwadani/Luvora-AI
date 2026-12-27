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
from app.services.bot_registry import (
    BOT_SPECS,
    DUAL_BOT_KEYS,
    get_bot_runtime_config,
    normalize_bot_key,
)
from app.services.character_service import get_character_by_slug, list_characters
from app.services.conversation_service import (
    get_active_character_for_user,
    get_or_create_conversation,
    get_or_register_telegram_user,
    handle_user_message,
    reset_user_conversation,
    set_active_character_for_user,
)
from app.services.language import language_display_name
from app.services.memory_service import delete_all_user_memories, list_user_memories
from app.services.relationship_service import (
    VALID_DYNAMIC_MODES,
    format_affection_meter,
    normalize_dynamic_mode,
    update_relationship_state,
)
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


def _bot_key(context: ContextTypes.DEFAULT_TYPE) -> str:
    app_data = getattr(getattr(context, "application", None), "bot_data", None) or {}
    return normalize_bot_key(app_data.get("bot_key"))


def _register_from_update(db, update: Update, bot_key: str = "default"):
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
        bot_key=bot_key,
    )


def _resolve_avatar_file(avatar_url: str | None, *, fallback_bot_key: str | None = None):
    """Safely resolve a local raster avatar image (JPG/PNG/WebP) inside static/avatars or upload_dir."""
    from pathlib import Path

    root_static = (Path(__file__).resolve().parents[2] / "static" / "avatars").resolve()
    if avatar_url:
        if avatar_url.startswith("/static/avatars/") and avatar_url.endswith((".jpg", ".jpeg", ".png", ".webp")):
            candidate = (root_static / Path(avatar_url).name).resolve()
            if str(candidate).startswith(str(root_static) + "/") and candidate.is_file():
                return candidate
        if avatar_url.startswith("/uploads/") and avatar_url.endswith((".jpg", ".jpeg", ".png", ".webp")):
            root = Path(get_settings().upload_dir).resolve()
            candidate = (root / Path(avatar_url).name).resolve()
            if str(candidate).startswith(str(root) + "/") and candidate.is_file():
                return candidate
    if fallback_bot_key:
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            candidate = (root_static / f"{fallback_bot_key.lower()}{ext}").resolve()
            if str(candidate).startswith(str(root_static) + "/") and candidate.is_file():
                return candidate
    return None


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    bot_key = _bot_key(context)
    settings = get_settings()
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        bot_cfg = get_bot_runtime_config(db, bot_key)
        active = get_active_character_for_user(db, user, bot_key=bot_key)
        char_name = active.name if active else BOT_SPECS.get(bot_key, BOT_SPECS["default"])["display_name"]
        show_photo = bool(bot_cfg.get("show_start_photo", True))
        avatar_path = (
            _resolve_avatar_file(
                active.avatar_url if active else None,
                fallback_bot_key=bot_key if bot_key in DUAL_BOT_KEYS else None,
            )
            if show_photo
            else None
        )
        custom_welcome = str(bot_cfg.get("welcome_message") or "").strip()
        if custom_welcome:
            greeting = custom_welcome
        elif bot_key in DUAL_BOT_KEYS:
            peer_key = "ryan" if bot_key == "alina" else "alina"
            peer_name = BOT_SPECS[bot_key]["peer_name"]
            peer_username = settings.bot_username_for(peer_key)
            peer_handle = f"@{peer_username}" if peer_username else peer_name
            first_name = (update.effective_user.first_name or "").strip()
            hi_name = f" {first_name}" if first_name else ""
            intro_peer_on = bool(bot_cfg.get("introduce_peer", True))
            if bot_key == "alina":
                intro_line = (
                    f"Hey{hi_name}! 💕 Main Alina hoon — tumhari warm, cheerful & thodi si teasing companion on Luvora AI.\n\n"
                    "Mujhse bilkul real life girl friend / girlfriend ki tarah baat karo — English, Urdu ya Roman Urdu mein. "
                    "Tumhari har baat aur yaadein sirf mere aur tumhare darmiyan private rehti hain (always transparently AI, never a real human)."
                )
                peer_line = (
                    f"\n\n✨ Waise, agar kabhi confident & funny guy vibe chahiye ho toh {peer_name} ({peer_handle}) se bhi mil sakte ho — "
                    f"woh mera fellow companion hai Luvora AI par, magar uski aur meri chats bilkul alag hain!"
                    if intro_peer_on
                    else ""
                )
            else:
                intro_line = (
                    f"Hey{hi_name}! ✨ Main Ryan hoon — tumhara confident, funny & caring companion on Luvora AI.\n\n"
                    "Bilkul real life ladkon wali easy vibe mein baat karo — English, Urdu ya Roman Urdu mein. "
                    "Hamari baatein aur memories 100% private rehti hain (always transparently AI, never a real human)."
                )
                peer_line = (
                    f"\n\n💕 Aur haan, agar ek sweet & expressive girl vibe se baat karni ho toh {peer_name} ({peer_handle}) bhi hai Luvora AI par — "
                    f"uska bot aur uski chats mujhse bilkul separate hain!"
                    if intro_peer_on
                    else ""
                )
            greeting = f"{intro_line}{peer_line}\n\nBatao aaj din kaisa ja raha hai? Ya neeche /menu tap karo."
        else:
            greeting = (
                f"Hey! Welcome to Luvora AI 😊\n\n"
                f"You're paired with {char_name} — a warm, fictional AI companion running privately on our server (never a real human).\n\n"
                f"Say hello in English, Urdu, or Roman Urdu anytime — or tap /menu below."
            )
    if avatar_path:
        try:
            with avatar_path.open("rb") as fh:
                await update.effective_message.reply_photo(photo=fh, caption=greeting[:1020], reply_markup=main_reply_keyboard())
            await update.effective_message.reply_text("Quick menu:", reply_markup=main_menu_keyboard())
            return
        except Exception as exc:
            logger.warning("Failed to send /start photo for bot '%s': %s", bot_key, exc)
    await update.effective_message.reply_text(greeting, reply_markup=main_reply_keyboard())
    await update.effective_message.reply_text("Quick menu:", reply_markup=main_menu_keyboard())


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    text = (
        "Quick Guide\n\n"
        "/menu — Open buttons\n"
        "/characters — View or switch companions\n"
        "/vibe — Switch Romantic / Playful / Deep / Friendly mode\n"
        "/story — Set a custom backstory with your companion\n"
        "/profile — Your bond meter, stats & daily quota\n"
        "/settings — Reply length, vibe, memory & language\n"
        "/reset — Start a fresh chat\n\n"
        "Extra: /memory · /language · /privacy · /subscribe · /credits · /support"
    )
    await update.effective_message.reply_text(text, reply_markup=back_to_menu_keyboard())


async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    await update.effective_message.reply_text("What would you like to do?", reply_markup=main_menu_keyboard())


async def cmd_characters(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    bot_key = _bot_key(context)
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        bot_cfg = get_bot_runtime_config(db, bot_key)
        active = get_active_character_for_user(db, user, bot_key=bot_key)
        if not bot_cfg.get("allow_character_switching", True):
            char_name = active.name if active else BOT_SPECS.get(bot_key, BOT_SPECS["default"])["display_name"]
            await update.effective_message.reply_text(
                f"This bot is dedicated exclusively to {char_name}. Your chat and memories stay private with {char_name} here.",
                reply_markup=back_to_menu_keyboard(),
            )
            return
        chars = list_characters(db, enabled_only=True)
        plan, _ = get_active_plan_for_user(db, user.id)
        markup = character_list_keyboard(
            chars,
            selected_id=active.id if active else user.selected_character_id,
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
    bot_key = _bot_key(context)
    slug = args[0].lower().strip()
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        bot_cfg = get_bot_runtime_config(db, bot_key)
        if not bot_cfg.get("allow_character_switching", True):
            active = get_active_character_for_user(db, user, bot_key=bot_key)
            await update.effective_message.reply_text(
                f"Character switching is disabled on this bot — you're paired exclusively with {active.name if active else 'your bot companion'}.",
                reply_markup=back_to_menu_keyboard(),
            )
            return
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
        set_active_character_for_user(db, user=user, character=char, bot_key=bot_key)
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
    bot_key = _bot_key(context)
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        active = get_active_character_for_user(db, user, bot_key=bot_key)
        _, used_today, daily_limit, plan = check_daily_quota(db, user.id)
        mem_count = len(list_user_memories(db, user_id=user.id, bot_key=bot_key, limit=200))
        bond_line = ""
        if active:
            conv = get_or_create_conversation(
                db,
                user_id=user.id,
                character_id=active.id,
                bot_key=bot_key,
                default_dynamic=getattr(user, "default_relationship_mode", "") or getattr(active, "default_dynamic", "romantic"),
            )
            bond_line = (
                f"\nRelationship vibe: {conv.dynamic_mode.title()} (Mood: {conv.current_mood})\n"
                f"Affection: {format_affection_meter(conv.affection_score)}"
            )
        bot_label = BOT_SPECS.get(bot_key, BOT_SPECS["default"])["display_name"]
        text = (
            f"Your Luvora AI Profile ({bot_label})\n\n"
            f"Name: {user.preferred_nickname or user.display_name}\n"
            f"Active companion: {active.name if active else 'None'}"
            f"{bond_line}\n"
            f"Plan: {plan.name}\n"
            f"Daily messages: {used_today} / {daily_limit}\n"
            f"Credits: {user.credit_balance}\n"
            f"Language: {language_display_name(user.preferred_language)}\n"
            f"Response mode: {user.response_mode}\n"
            f"Saved memory items (this bot): {mem_count} ({'ON' if user.memory_enabled else 'OFF'})"
        )
    await update.effective_message.reply_text(text, reply_markup=back_to_menu_keyboard())


async def cmd_memory(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    bot_key = _bot_key(context)
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        mems = list_user_memories(db, user_id=user.id, bot_key=bot_key, limit=20)
        enabled = user.memory_enabled
        if not mems:
            body = "You have no saved memories yet."
        else:
            lines = [f"• {m.category}: {m.memory_key} = {m.memory_value}" for m in mems]
            body = "\n".join(lines)
        bot_label = BOT_SPECS.get(bot_key, BOT_SPECS["default"])["display_name"]
        text = (
            f"Saved Memory for {bot_label} ({'Enabled' if enabled else 'Disabled'})\n\n"
            f"{body}\n\n"
            "Memories stay strictly isolated to this bot. Sensitive info (emails, phone numbers, IDs, passwords, addresses) is never saved automatically."
        )
        markup = memory_keyboard(has_memories=bool(mems))
    await update.effective_message.reply_text(text, reply_markup=markup)


async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    bot_key = _bot_key(context)
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        active = get_active_character_for_user(db, user, bot_key=bot_key)
        dyn = getattr(user, "default_relationship_mode", "romantic")
        if active:
            conv = get_or_create_conversation(
                db, user_id=user.id, character_id=active.id, bot_key=bot_key, default_dynamic=dyn
            )
            dyn = conv.dynamic_mode
        markup = settings_keyboard(
            memory_enabled=user.memory_enabled,
            response_mode=user.response_mode,
            language=language_display_name(user.preferred_language),
            dynamic_mode=dyn,
        )
    await update.effective_message.reply_text(
        "Adjust your companion vibe, reply length, memory & language:",
        reply_markup=markup,
    )


async def cmd_vibe(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    from app.services.age_verification import get_age_verification_status

    args = context.args or []
    mode_arg = args[0].lower().strip() if args else ""
    if mode_arg not in VALID_DYNAMIC_MODES:
        await update.effective_message.reply_text(
            "Choose a relationship vibe:\n"
            "• /vibe romantic — Sweet girlfriend/boyfriend closeness\n"
            "• /vibe playful — Flirty banter & teasing fun\n"
            "• /vibe deep — Heart-to-heart emotional connection\n"
            "• /vibe friendly — Warm close-companion mode\n"
            "• /vibe mature — Bold 18+ Mature Romance (flirty & passionate, strictly non-explicit; requires /ageverify)",
            reply_markup=back_to_menu_keyboard(),
        )
        return
    bot_key = _bot_key(context)
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        if mode_arg == "mature":
            age_status = get_age_verification_status(db, user.id)
            if not age_status["verified"]:
                if age_status["under_18_blocked"]:
                    await update.effective_message.reply_text(
                        "🔒 Mature Romance (18+) mode is locked on this account because age verification indicated under 18.\n"
                        "You can keep using /vibe friendly, /vibe playful, or /vibe deep.",
                        reply_markup=back_to_menu_keyboard(),
                    )
                else:
                    await update.effective_message.reply_text(
                        "🔞 Mature Romance (18+) is gated for verified adults only (non-explicit bold romance — no nudity/NSFW).\n"
                        "Verify your Date of Birth first using:\n"
                        "/ageverify DD-MM-YYYY (example: /ageverify 15-08-2002)",
                        reply_markup=back_to_menu_keyboard(),
                    )
                return
        user.default_relationship_mode = mode_arg
        active = get_active_character_for_user(db, user, bot_key=bot_key)
        char_name = active.name if active else "your companion"
        if active:
            conv = get_or_create_conversation(
                db, user_id=user.id, character_id=active.id, bot_key=bot_key, default_dynamic=mode_arg
            )
            conv.dynamic_mode = mode_arg
    label = "Mature Romance (18+)" if mode_arg == "mature" else mode_arg.title()
    await update.effective_message.reply_text(
        f"Updated relationship vibe with {char_name} to {label}.",
        reply_markup=back_to_menu_keyboard(),
    )


async def cmd_ageverify(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    from app.services.age_verification import get_age_verification_status, verify_user_dob

    bot_key = _bot_key(context)
    raw_dob = " ".join(context.args or []).strip()
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        if not raw_dob:
            status = get_age_verification_status(db, user.id)
            if status["verified"]:
                age_note = f" ({status['age']}+)" if status.get("age") else ""
                await update.effective_message.reply_text(
                    f"✅ Your account is already 18+ verified{age_note}.\n"
                    "Use /vibe mature anytime for Mature Romance (bold & flirty, strictly non-explicit).",
                    reply_markup=back_to_menu_keyboard(),
                )
                return
            if status["under_18_blocked"]:
                await update.effective_message.reply_text(
                    "🔒 18+ Mature Romance mode is restricted on this account because age verification indicated under 18.",
                    reply_markup=back_to_menu_keyboard(),
                )
                return
            context.user_data["companion_sub_state"] = "awaiting_age_dob"
            await update.effective_message.reply_text(
                "🔞 *18+ Age Verification*\n"
                "Please reply with your Date of Birth to unlock Mature Romance (18+) mode:\n"
                "Format: `DD-MM-YYYY` (example: `15-08-2002`) or `YYYY-MM-DD`\n\n"
                "_Note: Mature Romance is bold, flirty & romantic — strictly non-explicit (no nudity or NSFW content)._",
                parse_mode="Markdown",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        res = verify_user_dob(db, user.id, raw_dob, source="telegram_dob")
        await update.effective_message.reply_text(
            ("✅ " if res.get("verified") else "🔒 ") + str(res.get("message") or ""),
            reply_markup=back_to_menu_keyboard(),
        )
        context.user_data.pop("companion_sub_state", None)


async def cmd_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    from app.services.age_verification import is_age_verified
    from app.services.media_gallery import pick_random_media

    bot_key = _bot_key(context)
    hint = " ".join(context.args or []).strip()
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        allow_mature = is_age_verified(db, user.id)
        picked = pick_random_media(
            db,
            bot_key=bot_key,
            media_type="photo",
            allow_mature=allow_mature,
            user_id=user.id,
            hint_text=hint,
        )
    if not picked:
        await update.effective_message.reply_text(
            "Abhi koi photo available nahi hai — thodi der baad dobara try karo 😊",
            reply_markup=back_to_menu_keyboard(),
        )
        return
    item, file_path = picked
    caption = str(item.get("caption") or "").strip() or None
    try:
        with file_path.open("rb") as fp:
            await update.effective_message.reply_photo(photo=fp, caption=caption)
    except Exception:
        await update.effective_message.reply_text("Couldn't send the photo right now. Please try again in a moment.")


async def cmd_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    from app.services.age_verification import is_age_verified
    from app.services.media_gallery import pick_random_media

    bot_key = _bot_key(context)
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        allow_mature = is_age_verified(db, user.id)
        picked = pick_random_media(
            db,
            bot_key=bot_key,
            media_type="voice",
            allow_mature=allow_mature,
            user_id=user.id,
        )
    if not picked:
        await update.effective_message.reply_text(
            "Abhi voice notes feature setup ho raha hai — tab tak text pe baat karte hain 😊",
            reply_markup=back_to_menu_keyboard(),
        )
        return
    item, file_path = picked
    caption = str(item.get("caption") or "").strip() or None
    try:
        with file_path.open("rb") as fp:
            if file_path.suffix.lower() == ".ogg":
                await update.effective_message.reply_voice(voice=fp, caption=caption)
            else:
                await update.effective_message.reply_audio(audio=fp, caption=caption)
    except Exception:
        await update.effective_message.reply_text("Couldn't send the voice note right now. Please try again in a moment.")



async def cmd_story(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    from app.security.sanitize import safe_truncate

    bot_key = _bot_key(context)
    raw_story = " ".join(context.args or []).strip()
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        active = get_active_character_for_user(db, user, bot_key=bot_key)
        if not active:
            await update.effective_message.reply_text("Pick a character first with /characters.")
            return
        conv = get_or_create_conversation(
            db,
            user_id=user.id,
            character_id=active.id,
            bot_key=bot_key,
            default_dynamic=getattr(user, "default_relationship_mode", "romantic"),
        )
        if not raw_story:
            cur = conv.custom_backstory or active.backstory or "Default persona story"
            await update.effective_message.reply_text(
                f"Current Backstory with {active.name}:\n{cur}\n\n"
                "Customize anytime:\n/story We met during a rainy late-night coffee run and text every night.\n"
                "Reset: /story reset",
                reply_markup=back_to_menu_keyboard(),
            )
            return
        if raw_story.lower() in {"reset", "clear", "default"}:
            conv.custom_backstory = ""
            await update.effective_message.reply_text(
                f"Restored {active.name}'s default backstory.",
                reply_markup=back_to_menu_keyboard(),
            )
            return
        conv.custom_backstory = safe_truncate(raw_story, 450)
        saved_story = conv.custom_backstory
        char_name = active.name
    await update.effective_message.reply_text(
        f"Custom backstory saved for {char_name}:\n\"{saved_story}\"",
        reply_markup=back_to_menu_keyboard(),
    )


async def cmd_language(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    bot_key = _bot_key(context)
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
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


def _build_subscribe_payload(db, user, *, bot_key: str) -> tuple[str, "InlineKeyboardMarkup"]:
    from sqlalchemy import select
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from app.models.billing import Plan
    from app.services.support_service import format_payment_methods_text, get_billing_config

    settings = get_settings()
    billing_cfg = get_billing_config(db)
    plans = list(db.scalars(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price_usd_cents.asc())).all())
    active_plan, sub = get_active_plan_for_user(db, user.id)
    expiry = sub.expires_at.strftime("%Y-%m-%d UTC") if sub and sub.expires_at else "Active"

    lines = [
        "💎 Luvora AI Plans & Subscriptions",
        f"Your current plan: {active_plan.name} ({expiry}) · Credits: {user.credit_balance}\n",
    ]
    rows: list[list[InlineKeyboardButton]] = []
    for p in plans:
        if p.code in {"admin", "unlimited"}:
            continue
        price = "Free" if p.price_usd_cents == 0 else f"${p.price_usd_cents / 100:.2f}"
        lines.append(
            f"• {p.name} — {price}\n"
            f"  {p.daily_message_limit} msgs/day · {p.memory_item_limit} saved memories"
            f"{' · All Premium Companions' if p.allow_premium_characters else ''}"
        )
        if p.code != "free" and billing_cfg.get("allow_order_submissions", True):
            rows.append([InlineKeyboardButton(f"Activate {p.name} ({price})", callback_data=f"csub:buy:{p.code}")])

    methods_txt = format_payment_methods_text(db)
    if methods_txt:
        lines.append(f"\n💳 Payment Methods:\n{methods_txt}")
    pay_note = str(billing_cfg.get("payment_instructions") or "").strip()
    if pay_note:
        lines.append(f"\nℹ️ {pay_note}")

    support_u = (settings.support_bot_username or "").strip().lstrip("@")
    if support_u:
        lines.append(f"\nDirect Support & Billing Bot: @{support_u}")

    row_actions: list[InlineKeyboardButton] = []
    if billing_cfg.get("allow_promo_redemption", True):
        row_actions.append(InlineKeyboardButton("Redeem Promo Code", callback_data="csub:redeem_prompt"))
    if billing_cfg.get("allow_support_tickets", True):
        row_actions.append(InlineKeyboardButton("Open Support Ticket", callback_data="csup:ticket_prompt"))
    if row_actions:
        rows.append(row_actions)
    if support_u:
        rows.append([InlineKeyboardButton(f"Open @{support_u}", url=f"https://t.me/{support_u}")])
    rows.append([InlineKeyboardButton("← Back to Menu", callback_data="menu:home")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _build_support_payload(db) -> tuple[str, "InlineKeyboardMarkup"]:
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from app.services.support_service import get_billing_config

    settings = get_settings()
    billing_cfg = get_billing_config(db)
    support_u = (settings.support_bot_username or "").strip().lstrip("@")
    lines = [
        "🛟 Luvora AI Support Desk",
        "",
        str(billing_cfg.get("support_welcome") or "Need help with plans, credits, or technical questions?"),
        f"\nOperator contact: {settings.support_contact}",
    ]
    if support_u:
        lines.append(f"Dedicated Support & Subscription Bot: @{support_u}")
    rows: list[list[InlineKeyboardButton]] = []
    if billing_cfg.get("allow_support_tickets", True):
        rows.append([InlineKeyboardButton("Open Support Ticket Here", callback_data="csup:ticket_prompt")])
    rows.append([InlineKeyboardButton("View Plans & Subscribe", callback_data="menu:subscribe")])
    if support_u:
        rows.append([InlineKeyboardButton(f"Chat with @{support_u}", url=f"https://t.me/{support_u}")])
    rows.append([InlineKeyboardButton("← Back to Menu", callback_data="menu:home")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def cmd_subscribe(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    bot_key = _bot_key(context)
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        text, markup = _build_subscribe_payload(db, user, bot_key=bot_key)
    await update.effective_message.reply_text(text, reply_markup=markup)


async def cmd_redeem(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    from app.services.support_service import redeem_promo_code

    bot_key = _bot_key(context)
    arg_code = " ".join(context.args or []).strip()
    if not arg_code:
        context.user_data["companion_sub_state"] = "awaiting_promo"
        await update.effective_message.reply_text(
            "🎟️ Send your Promo / Voucher code in the next message (e.g. LUVORA30):",
            reply_markup=back_to_menu_keyboard(),
        )
        return
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        try:
            res = redeem_promo_code(db, user_id=user.id, raw_code=arg_code)
            await update.effective_message.reply_text(f"✅ {res['summary']}", reply_markup=back_to_menu_keyboard())
        except ValueError as exc:
            await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=back_to_menu_keyboard())


async def cmd_credits(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    bot_key = _bot_key(context)
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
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
    with session_scope() as db:
        text, markup = _build_support_payload(db)
    await update.effective_message.reply_text(text, reply_markup=markup)


async def cmd_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Generate a 15-minute one-time code to link WhatsApp with this Telegram account."""
    if not update.effective_message or not update.effective_user:
        return
    from app.services.whatsapp_service import generate_account_link_code

    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=_bot_key(context))
        code, exp = generate_account_link_code(db, user)
        linked_phone = user.whatsapp_phone or ""

    status_line = f"\nCurrently linked WhatsApp: `{linked_phone.split('@')[0]}`" if linked_phone else ""
    await update.effective_message.reply_text(
        f"🔗 *Link Your WhatsApp Account*{status_line}\n\n"
        f"Send this exact message to our Luvora AI WhatsApp bot within 15 minutes:\n"
        f"`link {code}`\n\n"
        f"Both Telegram and WhatsApp will share one VIP subscription, quota, and credits! (Expires {exp.strftime('%H:%M UTC')})",
        parse_mode="Markdown",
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
        context.user_data.pop("companion_sub_state", None)
        await shortcuts[text](update, context)
        return

    comp_state = str(context.user_data.pop("companion_sub_state", "") or "")
    if comp_state:
        from app.services.support_service import (
            create_subscription_order,
            create_support_ticket,
            get_billing_config,
            redeem_promo_code,
        )

        bk = _bot_key(context)
        cid = update.effective_chat.id
        with session_scope() as db:
            user, _ = _register_from_update(db, update, bot_key=bk)
            try:
                if comp_state == "awaiting_age_dob":
                    from app.services.age_verification import verify_user_dob

                    age_res = verify_user_dob(db, user.id, text, source="telegram_dob")
                    await update.effective_message.reply_text(
                        ("✅ " if age_res.get("verified") else "🔒 ") + str(age_res.get("message") or ""),
                        reply_markup=back_to_menu_keyboard(),
                    )
                elif comp_state == "awaiting_promo":
                    res = redeem_promo_code(db, user_id=user.id, raw_code=text)
                    await update.effective_message.reply_text(f"✅ {res['summary']}", reply_markup=back_to_menu_keyboard())
                elif comp_state == "awaiting_ticket":
                    ticket = create_support_ticket(
                        db,
                        user_id=user.id,
                        bot_key=bk,
                        telegram_chat_id=cid,
                        subject=f"Ticket via {bk.title()} Bot",
                        message=text,
                    )
                    await update.effective_message.reply_text(
                        f"✅ Support Ticket #{ticket.id[:8]} sent! Admin will notify you here once replied.",
                        reply_markup=back_to_menu_keyboard(),
                    )
                elif comp_state.startswith("awaiting_payment:"):
                    plan_code = comp_state.split(":", 1)[1] or "premium"
                    billing_cfg = get_billing_config(db)
                    method = "manual"
                    low = text.lower()
                    for cand in ("easypaisa", "jazzcash", "sadapay", "nayapay", "bank", "usdt", "binance", "card"):
                        if cand in low:
                            method = cand
                            break
                    order = create_subscription_order(
                        db,
                        user_id=user.id,
                        bot_key=bk,
                        telegram_chat_id=cid,
                        plan_code=plan_code,
                        duration_days=int(billing_cfg.get("default_order_days") or 30),
                        payment_method=method,
                        payment_reference=text,
                    )
                    await update.effective_message.reply_text(
                        f"✅ Payment request #{order.id[:8]} received for {order.plan_code.title()} ({order.duration_days}d). "
                        "Admin verification will activate your plan automatically!",
                        reply_markup=back_to_menu_keyboard(),
                    )
            except ValueError as exc:
                await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=back_to_menu_keyboard())
        return

    from app.services.ai_engine import ai_engine
    from app.services.conversation_service import _mode_max_tokens, _safety_refusal
    from app.security.sanitize import (
        detect_intent_hint,
        detect_prompt_exfiltration,
        detect_unsafe_request,
        is_repetitive_reply,
        safe_truncate,
    )
    from app.services.language import detect_language
    from app.services.memory_service import extract_and_store_memories, maybe_create_summary
    from app.services.prompt_manager import build_character_prompt, estimate_tokens
    from app.services.usage_service import record_usage
    from app.models.conversation import ConversationSummary, Message
    from sqlalchemy import select
    from datetime import datetime, timezone

    settings = get_settings()
    bot_key = _bot_key(context)
    cleaned_text = safe_truncate(text, 2000)

    # Phase 1: Short SQLite transaction — validate quota, safety, and build compact prompt
    stop_typing = _asyncio.Event()
    typing_task = _asyncio.create_task(_keep_typing_loop(context.bot, update.effective_chat.id, stop_typing))

    assembled_messages = None
    retry_messages = None
    prev_assistant_texts: list[str] = []
    max_tokens_override = None
    temperature_override = None
    model_override = ""
    est_prompt_tokens = 0
    early_reply = None
    photo_to_send = None
    conv_id = ""
    user_id = ""
    char_id = ""
    char_name = "Luvora AI"
    detected_lang = "en"

    try:
        with session_scope() as db:
            user, _ = _register_from_update(db, update, bot_key=bot_key)
            user_id = user.id
            bot_cfg = get_bot_runtime_config(db, bot_key)

            if not bot_cfg.get("enabled", True):
                bot_label = bot_cfg.get("display_name") or "This bot"
                early_reply = f"{bot_label} is currently paused by the administrator. Please check back shortly."
            elif user.status in {"blocked", "suspended", "deleted"}:
                early_reply = "Your account is currently restricted from sending messages. Use /support for assistance."
            else:
                character = get_active_character_for_user(db, user, bot_key=bot_key)
                if not character:
                    early_reply = "No characters are currently enabled. Please try again later."
                else:
                    char_id = character.id
                    char_name = character.name
                    plan, _ = get_active_plan_for_user(db, user.id)
                    if character.tier == "premium" and not plan.allow_premium_characters:
                        early_reply = f"{character.name} requires a Premium plan. Use /characters to pick a free character."
                    else:
                        within_quota, used_today, daily_limit, active_plan = check_daily_quota(db, user.id)
                        if not within_quota:
                            if active_plan.code == "free":
                                early_reply = (
                                    f"Hey! We hit today's free limit ({used_today}/{daily_limit} messages) — "
                                    "I loved chatting with you 💕\nSend /plans to upgrade to VIP for way more daily messages & deeper memory, "
                                    "or wait until midnight UTC when your free messages reset!"
                                )
                            else:
                                early_reply = f"You've reached your daily allowance of {daily_limit} messages ({used_today}/{daily_limit}). Your quota resets at UTC midnight."
                        else:
                            from app.services.age_verification import get_age_verification_status

                            detected_lang = detect_language(cleaned_text, preferred=user.preferred_language)
                            default_dyn = (
                                getattr(user, "default_relationship_mode", "")
                                or str(bot_cfg.get("default_dynamic") or "")
                                or getattr(character, "default_dynamic", "romantic")
                            )
                            conv = get_or_create_conversation(
                                db,
                                user_id=user.id,
                                character_id=character.id,
                                bot_key=bot_key,
                                default_dynamic=default_dyn,
                            )
                            if default_dyn == "mature" or getattr(conv, "dynamic_mode", "") == "mature":
                                age_st = get_age_verification_status(db, user.id)
                                if not age_st["verified"]:
                                    fallback_mode = "friendly" if age_st["under_18_blocked"] else "romantic"
                                    conv.dynamic_mode = fallback_mode
                                    if getattr(user, "default_relationship_mode", "") == "mature":
                                        user.default_relationship_mode = fallback_mode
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
                                    update_relationship_state(
                                        conv,
                                        user_text=cleaned_text,
                                        intent=detect_intent_hint(cleaned_text),
                                        character=character,
                                    )
                                    user_msg = Message(
                                        conversation_id=conv.id,
                                        user_id=user.id,
                                        character_id=character.id,
                                        bot_key=bot_key,
                                        role="user",
                                        content=cleaned_text,
                                        language=detected_lang,
                                        token_estimate=estimate_tokens(cleaned_text),
                                    )
                                    db.add(user_msg)
                                    conv.message_count += 1
                                    db.flush()

                                    from app.services.conversation_service import build_instant_greeting_reply
                                    from app.services.media_gallery import is_photo_request, pick_random_media
                                    from app.services.training_service import is_short_greeting, retrieve_training_context

                                    if is_short_greeting(cleaned_text):
                                        instant_text = build_instant_greeting_reply(
                                            bot_key=bot_key,
                                            character_name=character.name,
                                            gender=getattr(character, "gender", ""),
                                            detected_language=detected_lang,
                                            text=cleaned_text,
                                        )
                                        db.add(
                                            Message(
                                                conversation_id=conv.id,
                                                user_id=user.id,
                                                character_id=character.id,
                                                bot_key=bot_key,
                                                role="assistant",
                                                content=instant_text,
                                                language=detected_lang,
                                                model_name="instant-fastpath",
                                                latency_ms=1,
                                                token_estimate=estimate_tokens(instant_text),
                                                inference_failed=False,
                                            )
                                        )
                                        conv.message_count += 1
                                        conv.updated_at = datetime.now(timezone.utc)
                                        record_usage(
                                            db,
                                            user_id=user.id,
                                            succeeded=True,
                                            latency_ms=1,
                                            tokens_estimated=estimate_tokens(cleaned_text) + estimate_tokens(instant_text),
                                        )
                                        early_reply = instant_text
                                    elif is_photo_request(cleaned_text):
                                        allow_mature = get_age_verification_status(db, user.id)["verified"]
                                        picked = pick_random_media(
                                            db,
                                            bot_key=bot_key,
                                            media_type="photo",
                                            allow_mature=allow_mature,
                                            user_id=user.id,
                                            hint_text=cleaned_text,
                                        )
                                        if picked:
                                            item, file_path = picked
                                            photo_caption = str(item.get("caption") or "").strip() or "Yeh lo ek fresh pic 😊"
                                            photo_to_send = (photo_caption, file_path)
                                            db.add(
                                                Message(
                                                    conversation_id=conv.id,
                                                    user_id=user.id,
                                                    character_id=character.id,
                                                    bot_key=bot_key,
                                                    role="assistant",
                                                    content=f"[Photo] {photo_caption}",
                                                    language=detected_lang,
                                                    model_name="bundled-gallery",
                                                    latency_ms=1,
                                                    token_estimate=estimate_tokens(photo_caption),
                                                    inference_failed=False,
                                                )
                                            )
                                            conv.message_count += 1
                                            conv.updated_at = datetime.now(timezone.utc)
                                            record_usage(
                                                db,
                                                user_id=user.id,
                                                succeeded=True,
                                                latency_ms=1,
                                                tokens_estimated=estimate_tokens(cleaned_text) + estimate_tokens(photo_caption),
                                            )
                                            early_reply = photo_caption
                                    else:
                                        if settings.memory_auto_extract and user.memory_enabled:
                                            extract_and_store_memories(
                                                db,
                                                user=user,
                                                character_id=character.id,
                                                user_text=cleaned_text,
                                                max_items=min(plan.memory_item_limit, settings.memory_max_items_per_user),
                                                bot_key=bot_key,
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
                                            list_user_memories(
                                                db,
                                                user_id=user.id,
                                                character_id=character.id,
                                                bot_key=bot_key,
                                                limit=6,
                                            )
                                            if user.memory_enabled
                                            else []
                                        )

                                        effective_mode = user.response_mode or str(bot_cfg.get("response_mode") or "normal")
                                        bot_addon = str(bot_cfg.get("system_prompt_addon") or "")
                                        reply_tone = str(bot_cfg.get("reply_tone") or "natural")
                                        introduce_peer = bool(bot_cfg.get("introduce_peer", True))
                                        roman_urdu_boost = bool(bot_cfg.get("roman_urdu_boost", True))
                                        trained = retrieve_training_context(
                                            db,
                                            bot_key=bot_key,
                                            query=cleaned_text,
                                            record_hits=True,
                                        )
                                        assembled = build_character_prompt(
                                            character=character,
                                            user=user,
                                            memories=memories,
                                            summary=latest_summary,
                                            recent_messages=recent_messages,
                                            user_message=cleaned_text,
                                            detected_language=detected_lang,
                                            conversation=conv,
                                            bot_key=bot_key,
                                            bot_addon=bot_addon,
                                            response_mode_override=effective_mode,
                                            reply_tone=reply_tone,
                                            introduce_peer=introduce_peer,
                                            roman_urdu_boost=roman_urdu_boost,
                                            training_notes=trained.notes_text,
                                            training_example=trained.matched_example,
                                        )
                                        retry_assembled = build_character_prompt(
                                            character=character,
                                            user=user,
                                            memories=memories,
                                            summary=latest_summary,
                                            recent_messages=recent_messages,
                                            user_message=cleaned_text,
                                            detected_language=detected_lang,
                                            conversation=conv,
                                            variation_nudge=True,
                                            bot_key=bot_key,
                                            bot_addon=bot_addon,
                                            response_mode_override=effective_mode,
                                            reply_tone=reply_tone,
                                            introduce_peer=introduce_peer,
                                            roman_urdu_boost=roman_urdu_boost,
                                            training_notes=trained.notes_text,
                                            training_example=trained.matched_example,
                                        )
                                        prev_assistant_texts = [
                                            m.content
                                            for m in recent_messages
                                            if m.role == "assistant" and not m.inference_failed
                                        ][-3:]
                                        assembled_messages = assembled.messages
                                        retry_messages = retry_assembled.messages
                                        bot_max_tok = bot_cfg.get("max_tokens")
                                        max_tokens_override = (
                                            int(bot_max_tok)
                                            if bot_max_tok
                                            else _mode_max_tokens(effective_mode, ai_engine.max_tokens)
                                        )
                                        temperature_override = bot_cfg.get("temperature")
                                        model_override = str(bot_cfg.get("model_override") or "").strip()
                                        est_prompt_tokens = assembled.estimated_tokens

        if early_reply is not None:
            reply_text = early_reply
        else:
            # Phase 2: ZERO SQLite locks held while Ollama generates!
            gen_kwargs: dict = {"max_tokens_override": max_tokens_override}
            if temperature_override is not None:
                gen_kwargs["temperature_override"] = float(temperature_override)
            if model_override:
                gen_kwargs["model_override"] = model_override
            result = await ai_engine.generate_chat(assembled_messages or [], **gen_kwargs)
            if (
                result.ok
                and prev_assistant_texts
                and retry_messages
                and is_repetitive_reply(result.content, prev_assistant_texts)
            ):
                base_temp = float(temperature_override) if temperature_override is not None else ai_engine.temperature
                retry_kwargs: dict = {
                    "max_tokens_override": max_tokens_override,
                    "temperature_override": min(1.08, base_temp + 0.14),
                    "repeat_penalty_override": 1.24,
                }
                if model_override:
                    retry_kwargs["model_override"] = model_override
                retry_result = await ai_engine.generate_chat(retry_messages, **retry_kwargs)
                if retry_result.ok and retry_result.content.strip():
                    result = retry_result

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
                        bot_key=bot_key,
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

    if photo_to_send is not None:
        photo_caption, photo_path = photo_to_send
        try:
            with photo_path.open("rb") as fp:
                await update.effective_message.reply_photo(photo=fp, caption=photo_caption[:1000])
            return
        except Exception as exc:
            logger.warning("Failed to auto-send photo for bot '%s': %s", bot_key, exc)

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

    bot_key = _bot_key(context)
    with session_scope() as db:
        user, _ = _register_from_update(db, update, bot_key=bot_key)
        bot_cfg = get_bot_runtime_config(db, bot_key)

        if data == "menu:home":
            bot_label = BOT_SPECS.get(bot_key, BOT_SPECS["default"])["display_name"]
            await query.edit_message_text(f"{bot_label} (Luvora AI) — choose an option below:", reply_markup=main_menu_keyboard())
            return

        if data.startswith("menu:characters:"):
            if not bot_cfg.get("allow_character_switching", True):
                active = get_active_character_for_user(db, user, bot_key=bot_key)
                await query.edit_message_text(
                    f"This bot is dedicated exclusively to {active.name if active else 'its primary companion'}.",
                    reply_markup=back_to_menu_keyboard(),
                )
                return
            parts = data.split(":")
            page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
            gender = parts[3] if len(parts) > 3 and parts[3] in {"all", "female", "male"} else "all"
            chars = list_characters(db, enabled_only=True, gender=gender if gender != "all" else None)
            plan, _ = get_active_plan_for_user(db, user.id)
            active = get_active_character_for_user(db, user, bot_key=bot_key)
            markup = character_list_keyboard(
                chars,
                selected_id=active.id if active else user.selected_character_id,
                page=page,
                allow_premium=plan.allow_premium_characters,
                gender=gender,
            )
            label = {"all": "All", "female": "Female", "male": "Male"}[gender]
            await query.edit_message_text(f"Choose an AI companion ({label}):", reply_markup=markup)
            return

        if data.startswith("char:view:"):
            parts = data.split(":")
            slug = parts[2] if len(parts) > 2 else ""
            page_str = parts[3] if len(parts) > 3 and parts[3].isdigit() else "0"
            gender = parts[4] if len(parts) > 4 and parts[4] in {"all", "female", "male"} else "all"
            char = get_character_by_slug(db, slug)
            if not char:
                await query.edit_message_text("Character not found.", reply_markup=back_to_menu_keyboard())
                return
            active = get_active_character_for_user(db, user, bot_key=bot_key)
            story_hint = (getattr(char, "backstory", "") or "").strip()
            story_block = f"Backstory: {story_hint}\n\n" if story_hint else ""
            details = (
                f"{char.name} — {char.tagline}\n"
                f"Tier: {char.tier.title()} · Vibe: {getattr(char, 'default_dynamic', 'romantic').title()}\n\n"
                f"{char.description}\n\n"
                f"{story_block}"
                f"Interests: {char.interests}\n"
                "Note: Fictional AI character, not a real human."
            )
            markup = character_detail_keyboard(
                char,
                page=int(page_str),
                is_selected=(active is not None and active.id == char.id),
                gender=gender,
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
            if not bot_cfg.get("allow_character_switching", True):
                await query.edit_message_text(
                    "Character switching is disabled on this bot.",
                    reply_markup=back_to_menu_keyboard(),
                )
                return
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
            set_active_character_for_user(db, user=user, character=char, bot_key=bot_key)
            msg_text = f"Active character updated to {char.name}.\n\n{char.welcome_message}"
            if query.message and query.message.photo:
                await query.message.reply_text(msg_text, reply_markup=back_to_menu_keyboard())
            else:
                await query.edit_message_text(msg_text, reply_markup=back_to_menu_keyboard())
            return

        if data == "menu:profile":
            active = get_active_character_for_user(db, user, bot_key=bot_key)
            _, used_today, daily_limit, plan = check_daily_quota(db, user.id)
            bond_line = ""
            if active:
                conv = get_or_create_conversation(
                    db,
                    user_id=user.id,
                    character_id=active.id,
                    bot_key=bot_key,
                    default_dynamic=getattr(user, "default_relationship_mode", "romantic"),
                )
                bond_line = f"\nVibe: {conv.dynamic_mode.title()} · Mood: {conv.current_mood}\nAffection: {format_affection_meter(conv.affection_score)}"
            bot_label = BOT_SPECS.get(bot_key, BOT_SPECS["default"])["display_name"]
            await query.edit_message_text(
                f"Profile ({bot_label})\nCompanion: {active.name if active else 'None'}"
                f"{bond_line}\n"
                f"Plan: {plan.name}\nToday: {used_today}/{daily_limit}\n"
                f"Credits: {user.credit_balance}\nLanguage: {language_display_name(user.preferred_language)}",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        if data == "menu:memory":
            mems = list_user_memories(db, user_id=user.id, bot_key=bot_key, limit=20)
            body = "\n".join(f"• {m.category}: {m.memory_key} = {m.memory_value}" for m in mems) or "No saved memories yet."
            bot_label = BOT_SPECS.get(bot_key, BOT_SPECS["default"])["display_name"]
            await query.edit_message_text(
                f"Saved Memory for {bot_label} ({'ON' if user.memory_enabled else 'OFF'})\n\n{body}",
                reply_markup=memory_keyboard(has_memories=bool(mems)),
            )
            return

        if data == "memory:delete_confirm":
            await query.edit_message_text(
                "Delete all saved memory items for this bot permanently?",
                reply_markup=confirm_keyboard("memory:delete_yes", "menu:memory", "Delete Memory"),
            )
            return

        if data == "memory:delete_yes":
            removed = delete_all_user_memories(db, user_id=user.id, bot_key=bot_key)
            await query.edit_message_text(
                f"Deleted {removed} saved memory item(s) for this bot.",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        if data == "menu:settings":
            active = get_active_character_for_user(db, user, bot_key=bot_key)
            dyn = getattr(user, "default_relationship_mode", "romantic")
            if active:
                conv = get_or_create_conversation(
                    db, user_id=user.id, character_id=active.id, bot_key=bot_key, default_dynamic=dyn
                )
                dyn = conv.dynamic_mode
            await query.edit_message_text(
                "Conversation & Relationship Settings:",
                reply_markup=settings_keyboard(
                    memory_enabled=user.memory_enabled,
                    response_mode=user.response_mode,
                    language=language_display_name(user.preferred_language),
                    dynamic_mode=dyn,
                ),
            )
            return

        if data == "settings:toggle_memory":
            user.memory_enabled = not user.memory_enabled
            active = get_active_character_for_user(db, user, bot_key=bot_key)
            dyn = getattr(user, "default_relationship_mode", "romantic")
            if active:
                conv = get_or_create_conversation(
                    db, user_id=user.id, character_id=active.id, bot_key=bot_key, default_dynamic=dyn
                )
                dyn = conv.dynamic_mode
            await query.edit_message_text(
                f"Auto-memory is now {'ENABLED' if user.memory_enabled else 'DISABLED'}.",
                reply_markup=settings_keyboard(
                    memory_enabled=user.memory_enabled,
                    response_mode=user.response_mode,
                    language=language_display_name(user.preferred_language),
                    dynamic_mode=dyn,
                ),
            )
            return

        if data.startswith("settings:mode:"):
            mode = data.split(":")[-1]
            if mode in {"short", "normal", "detailed"}:
                user.response_mode = mode
            active = get_active_character_for_user(db, user, bot_key=bot_key)
            dyn = getattr(user, "default_relationship_mode", "romantic")
            if active:
                conv = get_or_create_conversation(
                    db, user_id=user.id, character_id=active.id, bot_key=bot_key, default_dynamic=dyn
                )
                dyn = conv.dynamic_mode
            await query.edit_message_text(
                f"Response mode set to {user.response_mode}.",
                reply_markup=settings_keyboard(
                    memory_enabled=user.memory_enabled,
                    response_mode=user.response_mode,
                    language=language_display_name(user.preferred_language),
                    dynamic_mode=dyn,
                ),
            )
            return

        if data.startswith("settings:dynamic:"):
            dyn_mode = normalize_dynamic_mode(data.split(":")[-1], fallback="romantic")
            user.default_relationship_mode = dyn_mode
            active = get_active_character_for_user(db, user, bot_key=bot_key)
            if active:
                conv = get_or_create_conversation(
                    db, user_id=user.id, character_id=active.id, bot_key=bot_key, default_dynamic=dyn_mode
                )
                conv.dynamic_mode = dyn_mode
            await query.edit_message_text(
                f"Relationship vibe updated to {dyn_mode.title()}.",
                reply_markup=settings_keyboard(
                    memory_enabled=user.memory_enabled,
                    response_mode=user.response_mode,
                    language=language_display_name(user.preferred_language),
                    dynamic_mode=dyn_mode,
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
                "Reset your chat history with your current companion on this bot?",
                reply_markup=confirm_keyboard("reset:confirm", "menu:home", "Yes, reset"),
            )
            return

        if data == "reset:confirm":
            active = get_active_character_for_user(db, user, bot_key=bot_key)
            removed = reset_user_conversation(
                db,
                user=user,
                character_id=active.id if active else user.selected_character_id,
                bot_key=bot_key,
            )
            await query.edit_message_text(
                f"Cleared {removed} message(s) from your current companion chat on this bot.",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        if data == "menu:subscribe":
            text, markup = _build_subscribe_payload(db, user, bot_key=bot_key)
            await query.edit_message_text(text, reply_markup=markup)
            return

        if data == "menu:support":
            text, markup = _build_support_payload(db)
            await query.edit_message_text(text, reply_markup=markup)
            return

        if data.startswith("csub:buy:"):
            from sqlalchemy import select
            from app.models.billing import Plan
            from app.services.support_service import format_payment_methods_text, get_billing_config

            plan_code = data.split(":", 2)[2]
            billing_cfg = get_billing_config(db)
            methods_txt = format_payment_methods_text(db)
            plan = db.scalar(select(Plan).where(Plan.code == plan_code))
            price_txt = f"${plan.price_usd_cents / 100:.2f}" if plan and plan.price_usd_cents else plan_code.title()
            context.user_data["companion_sub_state"] = f"awaiting_payment:{plan_code}"
            await query.edit_message_text(
                f"💳 Activate {plan.name if plan else plan_code.title()} ({price_txt})\n\n"
                f"{methods_txt}\n\n"
                f"{billing_cfg.get('payment_instructions', '')}\n\n"
                "Send your Payment Method + Transaction ID in your next message (e.g. EasyPaisa TRX12345).",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        if data == "csub:redeem_prompt":
            context.user_data["companion_sub_state"] = "awaiting_promo"
            await query.edit_message_text(
                "🎟️ Type and send your Promo / Voucher code in your next message:",
                reply_markup=back_to_menu_keyboard(),
            )
            return

        if data == "csup:ticket_prompt":
            context.user_data["companion_sub_state"] = "awaiting_ticket"
            await query.edit_message_text(
                "🎫 Write your support question or issue in your next message and we'll deliver it straight to the admin:",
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
