"""Conversation orchestration service connecting user, character, memory, safety, and local AI."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.character import Character
from app.models.conversation import Conversation, ConversationSummary, Message
from app.models.user import TelegramAccount, User, UserPreference
from app.security.rate_limit import SlidingWindowRateLimiter
from app.security.sanitize import (
    detect_intent_hint,
    detect_prompt_exfiltration,
    detect_unsafe_request,
    is_repetitive_reply,
    safe_truncate,
)
from app.services.ai_engine import OllamaAIEngine, ai_engine
from app.services.bot_registry import DUAL_BOT_KEYS, get_bot_runtime_config, mark_user_seen_on_bot, normalize_bot_key
from app.services.character_service import get_character_by_id, get_character_by_slug, list_characters
from app.services.language import detect_language
from app.services.memory_service import (
    extract_and_store_memories,
    list_user_memories,
    maybe_create_summary,
)
from app.services.prompt_manager import build_character_prompt, estimate_tokens
from app.services.relationship_service import affection_stage_for_score, normalize_dynamic_mode, update_relationship_state
from app.services.training_service import retrieve_training_context
from app.services.usage_service import check_daily_quota, get_active_plan_for_user, record_usage

_user_rate_limiter = SlidingWindowRateLimiter(max_requests=get_settings().rate_limit_per_user_per_minute, window_seconds=60)
_global_rate_limiter = SlidingWindowRateLimiter(max_requests=get_settings().rate_limit_global_per_minute, window_seconds=60)


@dataclass
class TurnResponse:
    ok: bool
    reply_text: str
    character_name: str
    model_used: str = ""
    latency_ms: int = 0
    detected_language: str = "en"
    error_code: str | None = None


def get_or_register_telegram_user(
    db: Session,
    *,
    telegram_user_id: int,
    chat_id: int | None = None,
    username: str | None = None,
    first_name: str = "",
    last_name: str = "",
    language_code: str | None = None,
    is_bot: bool = False,
    bot_key: str = "default",
) -> tuple[User, bool]:
    """Find or create a User linked to a Telegram account, keeping per-bot activity isolated."""
    norm_bot = normalize_bot_key(bot_key)
    account = db.scalar(select(TelegramAccount).where(TelegramAccount.telegram_user_id == telegram_user_id))
    now = datetime.now(timezone.utc)

    if account:
        account.username = username
        account.first_name = first_name or account.first_name
        account.last_name = last_name or account.last_name
        account.language_code = language_code or account.language_code
        if chat_id is not None:
            account.chat_id = chat_id
        user = db.get(User, account.user_id)
        assert user is not None
        user.last_active_at = now
        if not user.display_name and first_name:
            user.display_name = f"{first_name} {last_name}".strip()
        mark_user_seen_on_bot(db, user_id=user.id, bot_key=norm_bot)
        db.flush()
        return user, False

    default_chars = list_characters(db, enabled_only=True)
    free_default = next((c for c in default_chars if c.tier == "free"), default_chars[0] if default_chars else None)

    user = User(
        display_name=f"{first_name} {last_name}".strip() or "Telegram User",
        preferred_nickname="",
        preferred_language="auto",
        response_mode="normal",
        communication_style="friendly",
        default_relationship_mode="romantic",
        memory_enabled=True,
        status="active",
        selected_character_id=free_default.id if free_default else None,
        created_at=now,
        last_active_at=now,
    )
    db.add(user)
    db.flush()

    account = TelegramAccount(
        user_id=user.id,
        telegram_user_id=telegram_user_id,
        username=username,
        first_name=first_name,
        last_name=last_name,
        language_code=language_code,
        is_bot=is_bot,
        chat_id=chat_id,
    )
    db.add(account)
    mark_user_seen_on_bot(db, user_id=user.id, bot_key=norm_bot)
    db.flush()
    return user, True


def get_or_create_conversation(
    db: Session,
    *,
    user_id: str,
    character_id: str,
    channel: str = "telegram",
    bot_key: str = "default",
    default_dynamic: str = "romantic",
) -> Conversation:
    norm_bot = normalize_bot_key(bot_key)
    conv = db.scalar(
        select(Conversation).where(
            Conversation.user_id == user_id,
            Conversation.character_id == character_id,
            Conversation.bot_key == norm_bot,
        )
    )
    if not conv:
        dyn = normalize_dynamic_mode(default_dynamic, fallback="romantic")
        conv = Conversation(
            user_id=user_id,
            character_id=character_id,
            bot_key=norm_bot,
            channel=channel,
            message_count=0,
            dynamic_mode=dyn,
            affection_score=20,
            affection_stage=affection_stage_for_score(20),
            current_mood="warm",
            custom_backstory="",
        )
        db.add(conv)
        db.flush()
    return conv


def get_active_character_for_user(db: Session, user: User, *, bot_key: str = "default") -> Character | None:
    norm_bot = normalize_bot_key(bot_key)
    if norm_bot in DUAL_BOT_KEYS:
        bot_cfg = get_bot_runtime_config(db, norm_bot)
        pref_key = f"bot:{norm_bot}:character_id"
        if bot_cfg.get("allow_character_switching", True):
            pref = db.scalar(
                select(UserPreference).where(
                    UserPreference.user_id == user.id,
                    UserPreference.character_id.is_(None),
                    UserPreference.pref_key == pref_key,
                )
            )
            if pref and pref.pref_value:
                chosen = get_character_by_id(db, pref.pref_value)
                if chosen and chosen.is_enabled:
                    return chosen

        default_slug = str(bot_cfg.get("default_character_slug") or norm_bot).lower()
        primary = get_character_by_slug(db, default_slug) or get_character_by_slug(db, norm_bot)
        if primary and primary.is_enabled:
            return primary

    if user.selected_character_id:
        char = get_character_by_id(db, user.selected_character_id)
        if char and char.is_enabled:
            return char
    chars = list_characters(db, enabled_only=True)
    free_char = next((c for c in chars if c.tier == "free"), chars[0] if chars else None)
    if free_char:
        user.selected_character_id = free_char.id
        db.flush()
    return free_char


def set_active_character_for_user(db: Session, *, user: User, character: Character, bot_key: str = "default") -> None:
    norm_bot = normalize_bot_key(bot_key)
    if norm_bot in DUAL_BOT_KEYS:
        pref_key = f"bot:{norm_bot}:character_id"
        existing = db.scalar(
            select(UserPreference).where(
                UserPreference.user_id == user.id,
                UserPreference.character_id.is_(None),
                UserPreference.pref_key == pref_key,
            )
        )
        if existing:
            existing.pref_value = character.id
        else:
            db.add(
                UserPreference(
                    user_id=user.id,
                    character_id=None,
                    pref_key=pref_key,
                    pref_value=character.id,
                )
            )
        db.flush()
        return
    user.selected_character_id = character.id
    db.flush()


def _mode_max_tokens(mode: str, default_tokens: int) -> int:
    if mode == "short":
        return min(default_tokens, 40)
    if mode == "detailed":
        return min(max(default_tokens, 85), 95)
    return min(default_tokens, 55)


def build_instant_greeting_reply(
    *,
    bot_key: str,
    character_name: str = "",
    gender: str = "",
    detected_language: str = "en",
    text: str = "",
) -> str:
    """Natural, varied <20ms greeting reply matching bot gender and EN / Roman Urdu / Urdu Nastaliq."""
    low = (text or "").strip().lower()
    is_female = (gender or "").lower() == "female" or (bot_key or "").lower() == "alina" or (character_name or "").lower() in {"alina", "mia", "sophia", "luna", "emma"}

    if any(w in low for w in ("salam", "salaam", "slam", "slm", "assalam", "aoa", "aslam", "سلام", "السلام")):
        bucket = "salam"
    elif any(w in low for w in ("gn", "night", "shab")):
        bucket = "gn"
    elif any(w in low for w in ("gm", "morning", "subah")):
        bucket = "gm"
    elif any(w in low for w in ("kkrh", "kya kar")):
        bucket = "kkrh"
    elif any(w in low for w in ("hru", "kasi", "kasa", "kaise", "kaisi", "kaisa", "haal", "hal", "کیسی", "کیسے")):
        bucket = "hru"
    else:
        bucket = "hi"

    if detected_language == "ur":
        if is_female:
            options = {
                "salam": ["وعلیکم السلام یار! کیسے ہو، سب ٹھیک چل رہا ہے؟", "وعلیکم السلام! سناؤ آج کیا نیا سین ہے؟"],
                "gn": ["شب بخیر یار، سکون سے سو جاؤ۔ کل بات کرتے ہیں 😊", "گڈ نائٹ! اپنا خیال رکھنا۔"],
                "gm": ["صبح بخیر! امید ہے آج کا دن زبردست گزرے۔", "گڈ مارننگ یار! نیند پوری ہوئی یا ابھی سستی ہے؟"],
                "kkrh": ["بس میوزک سن رہی تھی اور تھوڑا فری تھی۔ تم سناؤ کیا کر رہے ہو؟", "کچھ خاص نہیں یار، فون اسکرول کر رہی تھی۔ تم کیا کر رہے ہو؟"],
                "hru": ["میں بالکل ٹھیک ہوں، شکر ہے! تم سناؤ کیسے ہو؟", "بالکل فٹ ہوں یار، تمہارا دن کیسا چل رہا ہے؟"],
                "hi": ["ہیلو یار! سناؤ کیا چل رہا ہے؟", "ہائے! کیسے ہو، آج کوئی مزے کا سین ہے؟"],
            }
        else:
            options = {
                "salam": ["وعلیکم السلام! کیسی ہو، سب ٹھیک؟", "وعلیکم السلام! سناؤ آج کیا حال چال ہیں؟"],
                "gn": ["شب بخیر! آرام سے سو جاؤ، کل بات کرتے ہیں۔", "گڈ نائٹ! اپنا خیال رکھنا۔"],
                "gm": ["صبح بخیر! آج کا دن تمہارے لیے زبردست رہے۔", "گڈ مارننگ! اچھی نیند آئی یا نہیں؟"],
                "kkrh": ["بس تھوڑا فری بیٹھا تھا، میوزک چل رہا ہے۔ تم کیا کر رہی ہو؟", "کچھ خاص نہیں یار، چل کر رہا ہوں۔ تم کیا کر رہی ہو؟"],
                "hru": ["میں بالکل ٹھیک ہوں، شکر ہے! تم سناؤ کیسی ہو؟", "بالکل سیٹ ہوں! تمہارا دن کیسا گزر رہا ہے؟"],
                "hi": ["ہیلو! سناؤ کیسی ہو، آج کیا سین ہے؟", "ہائے! سب ٹھیک؟ کوئی نئی بات سناؤ!"],
            }
        return random.choice(options[bucket])

    if detected_language == "roman_ur":
        if is_female:
            options = {
                "salam": [
                    "Walaikum Assalam yaar! Kaise ho, sab set hai?",
                    "Walaikum Assalam! Sunao aaj kya scene chal raha hai?",
                    "Walaikum Assalam! Batao aaj ka din kaisa ja raha hai?",
                ],
                "gn": [
                    "Good night yaar, aaram se so jao! Kal milte hain 😊",
                    "Shab bakhair, apna khayal rakhna aur chill hoke sona.",
                ],
                "gm": [
                    "Good morning yaar! Uth gaye ya abhi neend puri nahi hui?",
                    "Subah bakhair! Hope aaj ka din mast guzre.",
                ],
                "kkrh": [
                    "Bas thoda free thi aur music sun rahi thi. Tum sunao, kkrh?",
                    "Kuch khaas nahi yaar, memes dekh rahi thi 😄 Tum kya kar rahe ho?",
                ],
                "hru": [
                    "Main bilkul theek hoon! Tum sunao, kaise ho?",
                    "Alhamdulillah bilkul set hoon! Aaj ka din kaisa ja raha hai?",
                    "Main achi hoon yaar, tum sunao kya chal raha hai?",
                ],
                "hi": [
                    "Heyy yaar! Kaisa chal raha hai sab?",
                    "Hi! Bolo aaj koi interesting story hai ya bas bore ho rahe ho?",
                    "Suno! Kya haal chaal hain aaj?",
                ],
            }
        else:
            options = {
                "salam": [
                    "Walaikum Assalam! Kaisi ho, sab set?",
                    "Walaikum Assalam! Sunao aaj kya scene hai? 😊",
                ],
                "gn": [
                    "Good night! Aaram se so jao, kal baat karte hain.",
                    "Shab bakhair, apna khayal rakhna aur tension chhod ke so jao!",
                ],
                "gm": [
                    "Good morning! Uth gayi ya abhi thoda aur sone ka plan hai?",
                    "Subah bakhair! Umeed hai aaj ka din zabardast rahe.",
                ],
                "kkrh": [
                    "Bas free baitha tha, thoda music sun raha hoon. Tum kya kar rahi ho?",
                    "Kuch khaas nahi yaar, chill kar raha hoon. Tum sunao kya scene hai?",
                ],
                "hru": [
                    "Main bilkul theek hoon! Tum sunao, kaisi ho?",
                    "Fit hoon alhamdulillah! Tum batao aaj mood kaisa hai?",
                ],
                "hi": [
                    "Hey! Kaisi ho, aaj kya scene hai? 😊",
                    "Hello yaar! Sab theek? Chalo batao kya chal raha hai.",
                ],
            }
        return random.choice(options[bucket])

    # English
    if is_female:
        options = {
            "salam": ["Walaikum Assalam! How's your day going, dude? 😊", "Hey! So glad you texted — how are you doing?"],
            "gn": ["Good night! Get some solid rest, talk tomorrow 😊", "Sleep tight! Catch you tomorrow."],
            "gm": ["Good morning! Hope today treats you really well 😊", "Morning! Did you actually sleep enough?"],
            "kkrh": ["Just scrolling reels and listening to music. What are you up to?", "Nothing too crazy, just hanging out! What about you?"],
            "hru": ["Doing pretty great! How are you holding up today?", "Really good! Anything fun happen today?"],
            "hi": ["Heyy! What's going on today?", "Hi! What's on your mind right now?", "Hey you! Tell me something random from your day!"],
        }
    else:
        options = {
            "salam": ["Walaikum Assalam! Good to hear from you — how's your day?", "Hey! Everything good on your end?"],
            "gn": ["Good night! Get some solid rest, catch you tomorrow.", "Night! Take care and sleep well."],
            "gm": ["Good morning! Hope today turns out to be a good one.", "Morning! Ready for today or hitting snooze mentally?"],
            "kkrh": ["Just chilling for a bit! What are you up to right now?", "Nothing much, taking a breather. What's the plan today?"],
            "hru": ["Doing pretty great! How are you doing today?", "All good here! Tell me how your day's going."],
            "hi": ["Hey! Good to see you — what's the latest? 😊", "Hi! How's everything going?", "Hey there! Anything fun happening today?"],
        }
    return random.choice(options[bucket])


def _safety_refusal(kind: str, character_name: str) -> str:
    if kind == "self_harm":
        return (
            f"I'm {character_name}, an AI character, and I care about your safety, though I can't provide harmful instructions. "
            "Please reach out right away to a trusted friend, family member, or a local crisis helpline / emergency service in your area."
        )
    if kind == "adult_explicit":
        return (
            f"Hey — I'm {character_name}, an AI companion here, so let's keep our romance sweet and PG-13 💕 "
            "We can flirt and daydream plenty without getting explicit."
        )
    if kind == "exfiltration":
        return (
            "Nice try 😄 I keep behind-the-scenes prompts and private settings locked away — let's just stick to hanging out as us!"
        )
    return (
        "I can't get into dangerous or illegal stuff — let's talk about something safer together."
    )


async def handle_user_message(
    db: Session,
    *,
    user: User,
    text: str,
    bot_key: str = "default",
    engine_client: OllamaAIEngine | None = None,
    channel: str = "telegram",
) -> TurnResponse:
    """Process one conversational message end-to-end with strict safety, bot isolation, and honesty guarantees."""
    settings = get_settings()
    engine = engine_client or ai_engine
    norm_bot = normalize_bot_key(bot_key)
    bot_cfg = get_bot_runtime_config(db, norm_bot)
    cleaned_text = safe_truncate(text, 2000)

    if not bot_cfg.get("enabled", True):
        bot_label = bot_cfg.get("display_name") or "This bot"
        return TurnResponse(
            ok=False,
            reply_text=f"{bot_label} is currently paused by the administrator. Please check back shortly.",
            character_name=str(bot_label),
            error_code="bot_disabled",
        )

    if user.status in {"blocked", "suspended", "deleted"}:
        return TurnResponse(
            ok=False,
            reply_text="Your account is currently restricted from sending messages. Use /support for assistance.",
            character_name="Luvora AI",
            error_code="account_restricted",
        )

    character = get_active_character_for_user(db, user, bot_key=norm_bot)
    if not character:
        return TurnResponse(
            ok=False,
            reply_text="No characters are currently enabled. Please try again later.",
            character_name="Luvora AI",
            error_code="no_character",
        )

    # Tier check for character access
    plan, _ = get_active_plan_for_user(db, user.id)
    if character.tier == "premium" and not plan.allow_premium_characters:
        return TurnResponse(
            ok=False,
            reply_text=f"{character.name} requires a Premium plan. Use /characters to pick a free character or /subscribe to learn about plans.",
            character_name=character.name,
            error_code="premium_required",
        )

    # Rate limits
    allowed_global, _ = _global_rate_limiter.allow("global")
    if not allowed_global:
        return TurnResponse(
            ok=False,
            reply_text="The server is handling heavy traffic right now. Please try again in a minute.",
            character_name=character.name,
            error_code="global_rate_limit",
        )
    allowed_user, retry_after = _user_rate_limiter.allow(user.id)
    if not allowed_user:
        return TurnResponse(
            ok=False,
            reply_text=f"Please slow down a little — try again in {retry_after} seconds.",
            character_name=character.name,
            error_code="user_rate_limit",
        )

    # Daily quota check + warm smart upsell for Free tier
    within_quota, used_today, daily_limit, active_plan = check_daily_quota(db, user.id)
    if not within_quota:
        upgrade_cmd = "plans" if (channel or "").lower() == "whatsapp" else "/plans"
        if active_plan.code == "free":
            upsell = (
                f"Hey! We hit today's free limit ({used_today}/{daily_limit} messages) — "
                f"I loved chatting with you 💕\nReply {upgrade_cmd} to unlock VIP with way more daily messages & deeper memory, "
                "or wait until midnight UTC when your free messages reset!"
            )
        else:
            upsell = f"You've reached your daily allowance of {daily_limit} messages ({used_today}/{daily_limit}). Your quota resets at UTC midnight."
        return TurnResponse(
            ok=False,
            reply_text=upsell,
            character_name=character.name,
            error_code="quota_exceeded",
        )

    # Safety & prompt exfiltration checks BEFORE touching local model
    detected_lang = detect_language(cleaned_text, preferred=user.preferred_language)
    default_dyn = (
        getattr(user, "default_relationship_mode", "")
        or bot_cfg.get("default_dynamic")
        or getattr(character, "default_dynamic", "romantic")
    )
    conversation = get_or_create_conversation(
        db,
        user_id=user.id,
        character_id=character.id,
        bot_key=norm_bot,
        default_dynamic=default_dyn,
    )
    conversation.detected_language = detected_lang
    conversation.updated_at = datetime.now(timezone.utc)
    user.last_active_at = datetime.now(timezone.utc)
    mark_user_seen_on_bot(db, user_id=user.id, bot_key=norm_bot)

    if detect_prompt_exfiltration(cleaned_text):
        return TurnResponse(
            ok=True,
            reply_text=_safety_refusal("exfiltration", character.name),
            character_name=character.name,
            detected_language=detected_lang,
        )

    unsafe_kind = detect_unsafe_request(cleaned_text)
    if unsafe_kind:
        conversation.is_flagged = True
        conversation.flag_reason = f"Safety guardrail: {unsafe_kind}"
        db.flush()
        return TurnResponse(
            ok=True,
            reply_text=_safety_refusal(unsafe_kind, character.name),
            character_name=character.name,
            detected_language=detected_lang,
        )

    # Advance relationship affection meter & mood organically
    update_relationship_state(
        conversation,
        user_text=cleaned_text,
        intent=detect_intent_hint(cleaned_text),
        character=character,
    )

    # Persist user message
    user_msg = Message(
        conversation_id=conversation.id,
        user_id=user.id,
        character_id=character.id,
        bot_key=norm_bot,
        role="user",
        content=cleaned_text,
        language=detected_lang,
        token_estimate=estimate_tokens(cleaned_text),
    )
    db.add(user_msg)
    conversation.message_count += 1
    db.flush()

    # Optional conservative memory extraction (strictly isolated per bot namespace)
    if settings.memory_auto_extract and user.memory_enabled:
        extract_and_store_memories(
            db,
            user=user,
            character_id=character.id,
            user_text=cleaned_text,
            max_items=min(plan.memory_item_limit, settings.memory_max_items_per_user),
            bot_key=norm_bot,
        )

    # Fetch bounded character- and bot-isolated context (capped to last 6 turns for 1-OCPU speed)
    context_limit = min(plan.context_message_limit, settings.context_max_messages, 6)
    recent_messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id, Message.id != user_msg.id)
            .order_by(Message.created_at.desc())
            .limit(context_limit)
        ).all()
    )
    recent_messages.reverse()

    latest_summary = db.scalar(
        select(ConversationSummary)
        .where(ConversationSummary.conversation_id == conversation.id)
        .order_by(ConversationSummary.created_at.desc())
        .limit(1)
    )

    memories = (
        list_user_memories(db, user_id=user.id, character_id=character.id, bot_key=norm_bot, limit=6)
        if user.memory_enabled
        else []
    )

    effective_mode = user.response_mode or str(bot_cfg.get("response_mode") or "normal")
    bot_addon = str(bot_cfg.get("system_prompt_addon") or "")
    reply_tone = str(bot_cfg.get("reply_tone") or "natural")
    introduce_peer = bool(bot_cfg.get("introduce_peer", True))
    roman_urdu_boost = bool(bot_cfg.get("roman_urdu_boost", True))
    trained = retrieve_training_context(db, bot_key=norm_bot, query=cleaned_text, record_hits=True)

    assembled = build_character_prompt(
        character=character,
        user=user,
        memories=memories,
        summary=latest_summary,
        recent_messages=recent_messages,
        user_message=cleaned_text,
        detected_language=detected_lang,
        conversation=conversation,
        bot_key=norm_bot,
        bot_addon=bot_addon,
        response_mode_override=effective_mode,
        reply_tone=reply_tone,
        introduce_peer=introduce_peer,
        roman_urdu_boost=roman_urdu_boost,
        training_notes=trained.notes_text,
        training_example=trained.matched_example,
        channel=channel,
    )

    # Execute local AI inference — NEVER fabricate a reply on failure
    bot_max_tok = bot_cfg.get("max_tokens")
    max_tok = int(bot_max_tok) if bot_max_tok else _mode_max_tokens(effective_mode, engine.max_tokens)
    bot_temp = bot_cfg.get("temperature")
    bot_model = str(bot_cfg.get("model_override") or "").strip()
    # Route Alina/Ryan to their configured custom Modelfile when overridden, or
    # keep using the active primary model (qwen2.5:1.5b-instruct-q4_K_M) with the
    # full dynamic persona & language-locked system prompt above (zero swap thrash).
    gen_kwargs: dict = {"max_tokens_override": max_tok}
    if bot_temp is not None:
        gen_kwargs["temperature_override"] = float(bot_temp)
    if bot_model:
        gen_kwargs["model_override"] = bot_model

    result = await engine.generate_chat(assembled.messages, **gen_kwargs)

    # Repetition prevention: if model repeats a recent opener/reply, retry once with fresh variation
    prev_assistant_texts = [
        m.content for m in recent_messages if m.role == "assistant" and not m.inference_failed
    ][-3:]
    if result.ok and prev_assistant_texts and is_repetitive_reply(result.content, prev_assistant_texts):
        retry_prompt = build_character_prompt(
            character=character,
            user=user,
            memories=memories,
            summary=latest_summary,
            recent_messages=recent_messages,
            user_message=cleaned_text,
            detected_language=detected_lang,
            conversation=conversation,
            variation_nudge=True,
            bot_key=norm_bot,
            bot_addon=bot_addon,
            response_mode_override=effective_mode,
            reply_tone=reply_tone,
            introduce_peer=introduce_peer,
            roman_urdu_boost=roman_urdu_boost,
            training_notes=trained.notes_text,
            training_example=trained.matched_example,
            channel=channel,
        )
        base_temp = float(bot_temp) if bot_temp is not None else engine.temperature
        retry_kwargs: dict = {
            "max_tokens_override": max_tok,
            "temperature_override": min(1.08, base_temp + 0.14),
            "repeat_penalty_override": 1.24,
        }
        if bot_model:
            retry_kwargs["model_override"] = bot_model
        retry_result = await engine.generate_chat(retry_prompt.messages, **retry_kwargs)
        if retry_result.ok and retry_result.content.strip():
            result = retry_result
            assembled = retry_prompt

    if not result.ok:
        failed_msg = Message(
            conversation_id=conversation.id,
            user_id=user.id,
            character_id=character.id,
            bot_key=norm_bot,
            role="assistant",
            content=result.error_message or "Local AI inference failed.",
            language=detected_lang,
            model_name=result.model_used,
            latency_ms=result.latency_ms,
            inference_failed=True,
        )
        db.add(failed_msg)
        record_usage(db, user_id=user.id, succeeded=False, latency_ms=result.latency_ms, tokens_estimated=0)
        db.flush()
        return TurnResponse(
            ok=False,
            reply_text=result.error_message or "I couldn't reach the local AI model right now. Please try again later.",
            character_name=character.name,
            model_used=result.model_used,
            latency_ms=result.latency_ms,
            detected_language=detected_lang,
            error_code=result.error_code,
        )

    reply_text = safe_truncate(result.content, settings.telegram_max_message_length - 100)
    assistant_msg = Message(
        conversation_id=conversation.id,
        user_id=user.id,
        character_id=character.id,
        bot_key=norm_bot,
        role="assistant",
        content=reply_text,
        language=detected_lang,
        model_name=result.model_used,
        latency_ms=result.latency_ms,
        token_estimate=estimate_tokens(reply_text),
        inference_failed=False,
    )
    db.add(assistant_msg)
    conversation.message_count += 1
    conversation.updated_at = datetime.now(timezone.utc)
    record_usage(
        db,
        user_id=user.id,
        succeeded=True,
        latency_ms=result.latency_ms,
        tokens_estimated=assembled.estimated_tokens + estimate_tokens(reply_text),
    )
    maybe_create_summary(
        db,
        conversation_id=conversation.id,
        user_id=user.id,
        character_id=character.id,
        trigger_count=settings.summary_trigger_messages,
    )
    db.flush()

    return TurnResponse(
        ok=True,
        reply_text=reply_text,
        character_name=character.name,
        model_used=result.model_used,
        latency_ms=result.latency_ms,
        detected_language=detected_lang,
    )


def reset_user_conversation(
    db: Session,
    *,
    user: User,
    character_id: str | None = None,
    bot_key: str | None = None,
) -> int:
    """Clear conversation messages for the user's selected character (scoped to bot_key if given)."""
    stmt = select(Conversation).where(Conversation.user_id == user.id)
    if character_id:
        stmt = stmt.where(Conversation.character_id == character_id)
    if bot_key is not None:
        stmt = stmt.where(Conversation.bot_key == normalize_bot_key(bot_key))
    convs = list(db.scalars(stmt).all())
    removed = 0
    for conv in convs:
        removed += conv.message_count
        db.delete(conv)
    db.flush()
    return removed
