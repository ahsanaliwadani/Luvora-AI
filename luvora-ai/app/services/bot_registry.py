"""Registry, configuration persistence, and per-bot statistics for Alina and Ryan Telegram bots."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.admin import SystemSetting
from app.models.conversation import Conversation, MemoryRecord, Message
from app.models.user import UserPreference
from app.services.relationship_service import normalize_dynamic_mode

DUAL_BOT_KEYS: tuple[str, ...] = ("alina", "ryan")
SUPPORT_BOT_KEY: str = "support"
WEBHOOK_BOT_KEYS: tuple[str, ...] = ("alina", "ryan", "support")
ALL_BOT_KEYS: tuple[str, ...] = ("alina", "ryan", "support", "default")

BOT_SPECS: dict[str, dict[str, str]] = {
    "alina": {
        "key": "alina",
        "display_name": "Alina",
        "default_character_slug": "alina",
        "gender": "female",
        "peer_name": "Ryan",
        "short_description": "Alina — Your warm, cheerful, expressive girl companion on Luvora AI (English, Urdu & Roman Urdu).",
        "description": (
            "Hey, I'm Alina on Luvora AI 💕\n\n"
            "Your warm, expressive, cheerful girl companion (always transparently AI, never human). "
            "Text me naturally like your close girl friend or girlfriend in English, Urdu, or Roman Urdu — "
            "I remember our own moments privately.\n\n"
            "Looking for a confident, funny guy vibe too? Meet Ryan (@Ryan_love_Bot) — "
            "he's the guy companion on Luvora AI, with completely separate chats and memory!"
        ),
    },
    "ryan": {
        "key": "ryan",
        "display_name": "Ryan",
        "default_character_slug": "ryan",
        "gender": "male",
        "peer_name": "Alina",
        "short_description": "Ryan — Your confident, funny, caring guy companion on Luvora AI (English, Urdu & Roman Urdu).",
        "description": (
            "Hey, I'm Ryan on Luvora AI ✨\n\n"
            "Your confident, humorous, caring guy companion (always transparently AI, never human). "
            "Talk to me naturally in English, Urdu, or Roman Urdu — zero robotic vibes, and your chats stay private with me.\n\n"
            "Want a sweet, cheerful girl companion too? Say hi to Alina (@Alina_GF_bot) — "
            "she runs her own completely separate bot and private memory!"
        ),
    },
    "support": {
        "key": "support",
        "display_name": "Luvora Support",
        "default_character_slug": "",
        "gender": "all",
        "peer_name": "Alina & Ryan",
        "short_description": "Luvora AI Billing & Support Desk — Subscriptions, Promo Codes & Help.",
        "description": (
            "Welcome to Luvora AI Subscription & Support Desk 💎\n\n"
            "Browse Premium plans, submit payment verification, redeem promo codes, or chat with support anytime.\n"
            "Meet our AI companions: Alina (@Alina_GF_bot) & Ryan (@Ryan_love_Bot)!"
        ),
    },
    "default": {
        "key": "default",
        "display_name": "Luvora AI",
        "default_character_slug": "mia",
        "gender": "all",
        "peer_name": "",
        "short_description": "Luvora AI — Self-hosted multi-character AI companion bot. Every character is clearly an AI.",
        "description": (
            "Welcome to Luvora AI!\n\n"
            "Chat with distinct fictional AI companions running privately on a self-hosted local model."
        ),
    },
}


def normalize_bot_key(bot_key: str | None) -> str:
    val = (bot_key or "").strip().lower()
    if val in ALL_BOT_KEYS:
        return val
    return "default"


def memory_namespace(bot_key: str | None, user_id: str) -> str:
    key = normalize_bot_key(bot_key)
    return f"{key}:{user_id}:memory"


def default_bot_runtime_config(bot_key: str) -> dict[str, Any]:
    key = normalize_bot_key(bot_key)
    spec = BOT_SPECS.get(key, BOT_SPECS["default"])
    return {
        "bot_key": key,
        "display_name": spec["display_name"],
        "enabled": True,
        "default_character_slug": spec["default_character_slug"],
        "allow_character_switching": True,
        "show_start_photo": True,
        "introduce_peer": True,
        "roman_urdu_boost": True,
        "reply_tone": "natural",
        "model_override": "",
        "temperature": None,
        "max_tokens": None,
        "response_mode": "normal",
        "default_dynamic": "romantic",
        "system_prompt_addon": "",
        "welcome_message": "",
    }


def get_bot_runtime_config(db: Session, bot_key: str) -> dict[str, Any]:
    key = normalize_bot_key(bot_key)
    cfg = default_bot_runtime_config(key)
    row = db.get(SystemSetting, f"bot_config:{key}")
    if row and row.value_json:
        try:
            stored = json.loads(row.value_json)
            if isinstance(stored, dict):
                cfg.update({k: v for k, v in stored.items() if k in cfg})
        except json.JSONDecodeError:
            pass
    cfg["bot_key"] = key
    cfg["enabled"] = bool(cfg.get("enabled", True))
    cfg["allow_character_switching"] = bool(cfg.get("allow_character_switching", True))
    cfg["show_start_photo"] = bool(cfg.get("show_start_photo", True))
    cfg["introduce_peer"] = bool(cfg.get("introduce_peer", True))
    cfg["roman_urdu_boost"] = bool(cfg.get("roman_urdu_boost", True))
    if cfg.get("reply_tone") not in {"natural", "flirty", "playful", "sweet", "supportive"}:
        cfg["reply_tone"] = "natural"
    cfg["default_dynamic"] = normalize_dynamic_mode(cfg.get("default_dynamic"), fallback="romantic")
    if cfg.get("response_mode") not in {"short", "normal", "detailed"}:
        cfg["response_mode"] = "normal"
    return cfg


def save_bot_runtime_config(db: Session, bot_key: str, updates: dict[str, Any]) -> dict[str, Any]:
    key = normalize_bot_key(bot_key)
    if key not in ALL_BOT_KEYS:
        raise ValueError("Invalid bot key.")

    current = get_bot_runtime_config(db, key)
    if "enabled" in updates:
        current["enabled"] = bool(updates["enabled"])
    if "allow_character_switching" in updates:
        current["allow_character_switching"] = bool(updates["allow_character_switching"])
    if "show_start_photo" in updates:
        current["show_start_photo"] = bool(updates["show_start_photo"])
    if "introduce_peer" in updates:
        current["introduce_peer"] = bool(updates["introduce_peer"])
    if "roman_urdu_boost" in updates:
        current["roman_urdu_boost"] = bool(updates["roman_urdu_boost"])
    if "reply_tone" in updates:
        tone = str(updates["reply_tone"] or "natural").strip().lower()
        if tone not in {"natural", "flirty", "playful", "sweet", "supportive"}:
            raise ValueError("reply_tone must be natural, flirty, playful, sweet, or supportive.")
        current["reply_tone"] = tone
    if "default_character_slug" in updates and str(updates["default_character_slug"]).strip():
        current["default_character_slug"] = str(updates["default_character_slug"]).strip().lower()[:48]
    if "model_override" in updates:
        raw_model = str(updates["model_override"] or "").strip()
        if raw_model:
            from app.services.ai_engine import validate_model_tag

            current["model_override"] = validate_model_tag(raw_model)
        else:
            current["model_override"] = ""
    if "temperature" in updates:
        val = updates["temperature"]
        if val in (None, ""):
            current["temperature"] = None
        else:
            temp = float(val)
            current["temperature"] = max(0.0, min(2.0, round(temp, 2)))
    if "max_tokens" in updates:
        val = updates["max_tokens"]
        if val in (None, ""):
            current["max_tokens"] = None
        else:
            tok = int(val)
            current["max_tokens"] = max(32, min(512, tok))
    if "response_mode" in updates:
        mode = str(updates["response_mode"]).strip().lower()
        if mode not in {"short", "normal", "detailed"}:
            raise ValueError("response_mode must be short, normal, or detailed.")
        current["response_mode"] = mode
    if "default_dynamic" in updates:
        current["default_dynamic"] = normalize_dynamic_mode(updates["default_dynamic"], fallback="romantic")
    if "system_prompt_addon" in updates:
        current["system_prompt_addon"] = str(updates["system_prompt_addon"] or "").strip()[:1000]
    if "welcome_message" in updates:
        current["welcome_message"] = str(updates["welcome_message"] or "").strip()[:800]

    row = db.get(SystemSetting, f"bot_config:{key}")
    if not row:
        row = SystemSetting(
            key=f"bot_config:{key}",
            category="telegram_bots",
            description=f"Independent runtime configuration for {key} Telegram bot",
        )
        db.add(row)
    row.value_json = json.dumps(current, ensure_ascii=False)
    db.flush()
    return current


def mark_user_seen_on_bot(db: Session, *, user_id: str, bot_key: str) -> None:
    key = normalize_bot_key(bot_key)
    if key == "default":
        return
    pref_key = f"bot:{key}:last_seen"
    existing = db.scalar(
        select(UserPreference).where(
            UserPreference.user_id == user_id,
            UserPreference.character_id.is_(None),
            UserPreference.pref_key == pref_key,
        )
    )
    now_iso = datetime.now(timezone.utc).isoformat()
    if existing:
        existing.pref_value = now_iso
    else:
        db.add(
            UserPreference(
                user_id=user_id,
                character_id=None,
                pref_key=pref_key,
                pref_value=now_iso,
            )
        )
    db.flush()


def get_bot_stats(db: Session, bot_key: str) -> dict[str, Any]:
    key = normalize_bot_key(bot_key)
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    conv_users = set(db.scalars(select(Conversation.user_id).where(Conversation.bot_key == key)).all())
    pref_users = set(
        db.scalars(
            select(UserPreference.user_id).where(
                UserPreference.character_id.is_(None),
                UserPreference.pref_key == f"bot:{key}:last_seen",
            )
        ).all()
    )
    total_users = len(conv_users | pref_users)

    total_messages = db.scalar(select(func.count(Message.id)).where(Message.bot_key == key)) or 0
    messages_today = (
        db.scalar(
            select(func.count(Message.id)).where(
                Message.bot_key == key,
                Message.created_at >= today_start,
            )
        )
        or 0
    )
    total_memories = (
        db.scalar(select(func.count(MemoryRecord.id)).where(MemoryRecord.bot_key == key)) or 0
    )
    avg_latency = db.scalar(
        select(func.avg(Message.latency_ms)).where(
            Message.bot_key == key,
            Message.role == "assistant",
            Message.latency_ms.is_not(None),
            Message.inference_failed.is_(False),
        )
    )
    return {
        "total_users": total_users,
        "total_messages": int(total_messages),
        "messages_today": int(messages_today),
        "total_memories": int(total_memories),
        "avg_latency_ms": round(float(avg_latency), 1) if avg_latency is not None else None,
    }
