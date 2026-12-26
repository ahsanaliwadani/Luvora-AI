"""Comprehensive tests for Dual Independent Telegram Bots (Alina & Ryan), memory isolation, webhooks, and Admin Bot Management."""

from __future__ import annotations

import asyncio

from app.api.routes import _SEEN_UPDATES, _is_duplicate_update
from app.models.conversation import Conversation, Message
from app.services.ai_engine import InferenceResult, OllamaAIEngine
from app.services.bot_registry import get_bot_runtime_config, get_bot_stats, memory_namespace, save_bot_runtime_config
from app.services.character_service import get_character_by_slug, list_characters, seed_default_characters
from app.services.conversation_service import (
    get_active_character_for_user,
    get_or_register_telegram_user,
    handle_user_message,
    reset_user_conversation,
)
from app.services.memory_service import extract_and_store_memories, list_user_memories
from app.services.prompt_manager import build_character_prompt
from sqlalchemy import select


def test_all_characters_intact_no_duplicates_and_alina_seeded(db):
    seed_default_characters(db)
    seed_default_characters(db)
    db.commit()

    chars = list_characters(db)
    slugs = [c.slug for c in chars]
    assert len(slugs) == len(set(slugs)), "Duplicate character slugs detected"
    assert {"alina", "mia", "sophia", "luna", "emma", "alex", "ryan", "ethan", "daniel"}.issubset(set(slugs))

    alina = get_character_by_slug(db, "alina")
    ryan = get_character_by_slug(db, "ryan")
    assert alina is not None and alina.is_enabled and alina.tier == "free"
    assert ryan is not None and ryan.is_enabled and ryan.tier == "free"


def test_alina_and_ryan_cross_awareness_and_persona_isolation(db):
    user, _ = get_or_register_telegram_user(db, telegram_user_id=71001, first_name="Ahsan", bot_key="alina")
    alina = get_active_character_for_user(db, user, bot_key="alina")
    ryan = get_active_character_for_user(db, user, bot_key="ryan")
    assert alina is not None and alina.slug == "alina"
    assert ryan is not None and ryan.slug == "ryan"

    prompt_alina = build_character_prompt(
        character=alina,
        user=user,
        memories=[],
        summary=None,
        recent_messages=[],
        user_message="Do you know Ryan?",
        detected_language="en",
        bot_key="alina",
    )
    assert "You are Alina" in prompt_alina.system_prompt
    assert "Ryan is another fictional AI character on Luvora AI" in prompt_alina.system_prompt
    assert "cannot read or access Ryan's private chats" in prompt_alina.system_prompt
    assert any(m["role"] == "user" and "Ryan" in m["content"] for m in prompt_alina.messages)

    prompt_ryan = build_character_prompt(
        character=ryan,
        user=user,
        memories=[],
        summary=None,
        recent_messages=[],
        user_message="Do you know Alina?",
        detected_language="en",
        bot_key="ryan",
    )
    assert "You are Ryan" in prompt_ryan.system_prompt
    assert "Alina is another fictional AI character on Luvora AI" in prompt_ryan.system_prompt
    assert "cannot read or access Alina's private chats" in prompt_ryan.system_prompt
    assert any(m["role"] == "user" and "Alina" in m["content"] for m in prompt_ryan.messages)


def test_strict_memory_and_conversation_isolation_between_alina_and_ryan(db):
    user, _ = get_or_register_telegram_user(db, telegram_user_id=71002, first_name="Zain", bot_key="alina")
    alina = get_character_by_slug(db, "alina")
    ryan = get_character_by_slug(db, "ryan")
    assert alina is not None and ryan is not None

    extract_and_store_memories(
        db,
        user=user,
        character_id=alina.id,
        user_text="Call me Zuzu and I love late night rooftop chai",
        bot_key="alina",
    )
    extract_and_store_memories(
        db,
        user=user,
        character_id=ryan.id,
        user_text="Call me Captain and I love Formula 1 racing",
        bot_key="ryan",
    )
    db.commit()

    alina_mems = list_user_memories(db, user_id=user.id, bot_key="alina")
    ryan_mems = list_user_memories(db, user_id=user.id, bot_key="ryan")

    assert all(m.namespace == memory_namespace("alina", user.id) for m in alina_mems)
    assert all(m.namespace == memory_namespace("ryan", user.id) for m in ryan_mems)

    alina_vals = " ".join(m.memory_value for m in alina_mems).lower()
    ryan_vals = " ".join(m.memory_value for m in ryan_mems).lower()

    assert "zuzu" in alina_vals or "chai" in alina_vals
    assert "formula" not in alina_vals
    assert "captain" in ryan_vals or "formula" in ryan_vals
    assert "zuzu" not in ryan_vals

    # Conversations & /reset isolation
    class EchoBotEngine(OllamaAIEngine):
        async def generate_chat(self, messages, *, max_tokens_override=None, temperature_override=None, repeat_penalty_override=None, model_override=None):
            sys_txt = messages[0]["content"]
            who = "Alina" if "You are Alina" in sys_txt else "Ryan"
            return InferenceResult(ok=True, content=f"{who} heard: {messages[-1]['content']}", model_used="mock", latency_ms=10)

    t_alina = asyncio.run(handle_user_message(db, user=user, text="Hello Alina", bot_key="alina", engine_client=EchoBotEngine()))
    t_ryan = asyncio.run(handle_user_message(db, user=user, text="Hey Ryan", bot_key="ryan", engine_client=EchoBotEngine()))
    assert t_alina.ok and t_alina.character_name == "Alina" and "Alina heard:" in t_alina.reply_text
    assert t_ryan.ok and t_ryan.character_name == "Ryan" and "Ryan heard:" in t_ryan.reply_text

    # Reset only Alina's chat and verify Ryan's messages remain untouched
    removed = reset_user_conversation(db, user=user, character_id=alina.id, bot_key="alina")
    assert removed == 2
    remaining_ryan = db.scalar(select(Conversation).where(Conversation.user_id == user.id, Conversation.bot_key == "ryan"))
    assert remaining_ryan is not None and remaining_ryan.message_count == 2

    stats_alina = get_bot_stats(db, "alina")
    stats_ryan = get_bot_stats(db, "ryan")
    assert stats_ryan["total_messages"] == 2
    assert stats_alina["total_users"] >= 1


def test_webhook_endpoints_security_and_deduplication(client):
    _SEEN_UPDATES.clear()
    for path in ("/api/telegram/webhook/alina", "/api/telegram/webhook/ryan"):
        bad = client.post(path, json={"update_id": 10}, headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"})
        assert bad.status_code == 403
        missing = client.post(path, json={"update_id": 10})
        assert missing.status_code == 403

    unknown = client.post("/api/telegram/webhook/other", json={"update_id": 10})
    assert unknown.status_code == 404

    # Deduplication tracks (bot_key, update_id) independently
    assert _is_duplicate_update("alina", 999) is False
    assert _is_duplicate_update("alina", 999) is True
    assert _is_duplicate_update("ryan", 999) is False
    assert _is_duplicate_update("ryan", 999) is True


def test_admin_bot_management_endpoints_and_runtime_pause(client, db):
    client.post(
        "/api/admin/auth/bootstrap",
        json={"username": "dualbotadmin", "email": "ops@luvora.test", "password": "StrongPassword!123"},
    )
    me = client.get("/api/admin/auth/me").json()
    csrf = me["csrf_token"]

    bots_resp = client.get("/api/admin/bots")
    assert bots_resp.status_code == 200
    bot_keys = [b["bot_key"] for b in bots_resp.json()["bots"]]
    assert bot_keys == ["alina", "ryan"]

    # Update Alina config independently via Admin API
    patch_resp = client.patch(
        "/api/admin/bots/alina/config",
        json={
            "enabled": False,
            "allow_character_switching": False,
            "response_mode": "short",
            "default_dynamic": "playful",
            "system_prompt_addon": "Keep replies extra bubbly.",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["config"]["enabled"] is False

    # Ryan stays enabled and independent
    ryan_cfg = get_bot_runtime_config(db, "ryan")
    assert ryan_cfg["enabled"] is True

    # Paused Alina bot returns friendly notice instead of calling Ollama
    user, _ = get_or_register_telegram_user(db, telegram_user_id=71003, first_name="Hina", bot_key="alina")
    paused_turn = asyncio.run(handle_user_message(db, user=user, text="Hi Alina", bot_key="alina"))
    assert paused_turn.ok is False
    assert paused_turn.error_code == "bot_disabled"

    # Re-enable Alina
    save_bot_runtime_config(db, "alina", {"enabled": True})
    db.commit()
