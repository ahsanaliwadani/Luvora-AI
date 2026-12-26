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


def test_dual_bot_broadcast_targeting_and_delivery(client, db):
    from types import SimpleNamespace
    from app.main import app

    client.post(
        "/api/admin/auth/bootstrap",
        json={"username": "bc_admin", "email": "bc@luvora.test", "password": "StrongPassword!123"},
    )
    csrf = client.get("/api/admin/auth/me").json()["csrf_token"]

    # User 1 chatted on Alina only; User 2 chatted on Ryan only; User 3 chatted on both
    get_or_register_telegram_user(db, telegram_user_id=81001, chat_id=81001, first_name="Aisha", bot_key="alina")
    get_or_register_telegram_user(db, telegram_user_id=81002, chat_id=81002, first_name="Bilal", bot_key="ryan")
    get_or_register_telegram_user(db, telegram_user_id=81003, chat_id=81003, first_name="Zara", bot_key="alina")
    get_or_register_telegram_user(db, telegram_user_id=81003, chat_id=81003, first_name="Zara", bot_key="ryan")
    db.commit()

    # Dry-run checks per-bot isolation
    dry_alina = client.post(
        "/api/admin/telegram/broadcast",
        json={"bot_key": "alina", "message": "Hello from Alina!", "dry_run": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert dry_alina.status_code == 200
    assert dry_alina.json()["recipients"] == 2
    assert dry_alina.json()["per_bot_recipients"]["alina"] == 2

    dry_both = client.post(
        "/api/admin/telegram/broadcast",
        json={"bot_key": "all", "message": "Hello from both!", "dry_run": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert dry_both.status_code == 200
    assert dry_both.json()["recipients"] == 4
    assert dry_both.json()["per_bot_recipients"] == {"alina": 2, "ryan": 2}

    # Live send via mock bot objects attached to app.state.telegram_apps
    sent_log: list[tuple[str, int, str, str | None, bool]] = []

    def make_fake_app(label: str):
        class FakeBot:
            async def send_message(self, *, chat_id, text, parse_mode=None, disable_notification=False):
                sent_log.append((label, chat_id, text, parse_mode, disable_notification))

        return SimpleNamespace(bot=FakeBot())

    prev_apps = getattr(app.state, "telegram_apps", None)
    app.state.telegram_apps = {"alina": make_fake_app("alina"), "ryan": make_fake_app("ryan")}
    try:
        send_resp = client.post(
            "/api/admin/telegram/broadcast",
            json={
                "bot_key": "all",
                "audience": "all",
                "parse_mode": "HTML",
                "silent": True,
                "message": "<b>Evening update</b> from Luvora AI!",
                "dry_run": False,
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert send_resp.status_code == 200
        sdata = send_resp.json()
        assert sdata["sent"] == 4
        assert sdata["failed"] == 0
        assert sdata["per_bot"] == {"alina": {"sent": 2, "failed": 0}, "ryan": {"sent": 2, "failed": 0}}
        assert len(sent_log) == 4
        assert {cid for k, cid, *_ in sent_log if k == "alina"} == {81001, 81003}
        assert {cid for k, cid, *_ in sent_log if k == "ryan"} == {81002, 81003}

        hist_resp = client.get("/api/admin/telegram/broadcasts")
        assert hist_resp.status_code == 200
        items = hist_resp.json()["items"]
        assert len(items) >= 1
        assert items[0]["bot_key"] == "all"
        assert items[0]["sent"] == 4
        assert items[0]["parse_mode"] == "HTML"
    finally:
        app.state.telegram_apps = prev_apps


def test_alina_start_photo_resolution_and_svg_fallback(db):
    from app.telegram.handlers.commands import _resolve_avatar_file

    seed_default_characters(db)
    db.commit()

    alina = get_character_by_slug(db, "alina")
    ryan = get_character_by_slug(db, "ryan")
    assert alina is not None and alina.avatar_url.endswith(".jpg")
    assert ryan is not None and ryan.avatar_url.endswith(".jpg")

    # Even if an older database still had alina.svg, fallback_bot_key resolves alina.jpg cleanly
    resolved_alina = _resolve_avatar_file("/static/avatars/alina.svg", fallback_bot_key="alina")
    resolved_ryan = _resolve_avatar_file(ryan.avatar_url, fallback_bot_key="ryan")
    assert resolved_alina is not None and resolved_alina.name == "alina.jpg" and resolved_alina.is_file()
    assert resolved_ryan is not None and resolved_ryan.name == "ryan.jpg" and resolved_ryan.is_file()


def test_roman_urdu_training_gender_agreement_and_mutual_intro_switch(db):
    from app.services.language import detect_language

    assert detect_language("Kese ho jaan kya scene hai aaj") == "roman_ur"
    assert detect_language("Aaj mood off hai btao kya kru") == "roman_ur"
    assert detect_language("Hello how are you doing today?") == "en"

    user, _ = get_or_register_telegram_user(db, telegram_user_id=71099, first_name="Ahsan", bot_key="alina")
    alina = get_character_by_slug(db, "alina")
    ryan = get_character_by_slug(db, "ryan")
    assert alina is not None and ryan is not None

    p_alina = build_character_prompt(
        character=alina,
        user=user,
        memories=[],
        summary=None,
        recent_messages=[],
        user_message="Kya haal hain jaan?",
        detected_language="roman_ur",
        bot_key="alina",
        reply_tone="flirty",
        introduce_peer=True,
        roman_urdu_boost=True,
    )
    assert "kar rahi hoon" in p_alina.system_prompt
    assert "Ryan is another fictional AI character" in p_alina.system_prompt
    assert "Playfully flirty" in p_alina.system_prompt

    p_ryan_no_intro = build_character_prompt(
        character=ryan,
        user=user,
        memories=[],
        summary=None,
        recent_messages=[],
        user_message="Kya scene hai bhai?",
        detected_language="roman_ur",
        bot_key="ryan",
        reply_tone="playful",
        introduce_peer=False,
        roman_urdu_boost=True,
    )
    assert "kar raha hoon" in p_ryan_no_intro.system_prompt
    assert "Alina is another fictional AI character" not in p_ryan_no_intro.system_prompt


def test_admin_new_bot_controls_and_test_chat_bot_key(client, db, monkeypatch):
    client.post(
        "/api/admin/auth/bootstrap",
        json={"username": "ctrladmin", "email": "ctrl@luvora.test", "password": "StrongPassword!123"},
    )
    csrf = client.get("/api/admin/auth/me").json()["csrf_token"]

    patch = client.patch(
        "/api/admin/bots/alina/config",
        json={
            "show_start_photo": False,
            "introduce_peer": False,
            "roman_urdu_boost": True,
            "reply_tone": "sweet",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert patch.status_code == 200
    cfg = patch.json()["config"]
    assert cfg["show_start_photo"] is False
    assert cfg["introduce_peer"] is False
    assert cfg["roman_urdu_boost"] is True
    assert cfg["reply_tone"] == "sweet"

    class MockTestEngine(OllamaAIEngine):
        async def generate_chat(self, messages, *, max_tokens_override=None, temperature_override=None, repeat_penalty_override=None, model_override=None):
            return InferenceResult(ok=True, content="Main bilkul theek hoon jaan, tum sunao?", model_used="mock-roman", latency_ms=12)

    monkeypatch.setattr("app.admin.routes.ai_engine", MockTestEngine())
    res = client.post(
        "/api/admin/ai/test-chat",
        json={
            "bot_key": "alina",
            "preferred_language": "roman_ur",
            "message": "Kya haal hain?",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["character"] == "Alina"
    assert data["detected_language"] == "roman_ur"
    assert "theek hoon" in data["reply"]


