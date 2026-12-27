"""Comprehensive offline pytest suite for the 5-Key Groq Cloud AI Router, dual-model waterfall, Admin Panel API, and Telegram/WhatsApp integration."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app.models.admin import AuditLog, SystemSetting
from app.security.sanitize import redact_secrets, sanitize_model_output
from app.services.ai_engine import ai_engine
from app.services.cloud_ai_router import (
    DEFAULT_FAST_MODEL,
    DEFAULT_PRIMARY_MODEL,
    cloud_ai_router,
    mask_api_key,
    merge_submitted_keys,
    parse_api_keys,
)
from app.services.conversation_service import get_or_register_telegram_user, handle_user_message
from app.services.language import language_instruction
from app.services.support_service import build_support_ai_reply
from app.services.whatsapp_service import _WA_RATE_BUCKETS, handle_whatsapp_incoming

_TEST_KEYS = [
    "gsk_alpha1111111111111111aaaa",
    "gsk_bravo2222222222222222bbbb",
    "gsk_charl3333333333333333cccc",
    "gsk_delta4444444444444444dddd",
    "gsk_echo55555555555555555eeee",
]


@pytest.fixture(autouse=True)
def _reset_groq_router():
    """Isolate cloud_ai_router global state between tests."""
    saved_keys = cloud_ai_router.get_raw_keys_copy()
    saved_mode = cloud_ai_router.mode
    saved_primary = cloud_ai_router.primary_model
    saved_fast = cloud_ai_router.fast_model
    saved_timeout = cloud_ai_router.timeout_seconds
    saved_source = cloud_ai_router._source
    saved_client = cloud_ai_router._http_client
    cloud_ai_router._http_client = None
    cloud_ai_router._cooldowns.clear()
    cloud_ai_router._rr_index = 0
    cloud_ai_router._live_models_cache = []
    cloud_ai_router._live_models_cache_ts = 0.0
    cloud_ai_router._last_db_json = None
    cloud_ai_router._last_db_sync_ts = 0.0
    cloud_ai_router.last_latency_ms = 0
    cloud_ai_router.last_model_used = ""
    cloud_ai_router.last_tier = ""
    cloud_ai_router.last_key_index = -1
    cloud_ai_router.last_error_code = None
    cloud_ai_router.total_succeeded = 0
    cloud_ai_router.total_failed = 0
    cloud_ai_router.total_429 = 0
    cloud_ai_router.total_ollama_fallbacks = 0
    _WA_RATE_BUCKETS.clear()
    from app.services.whatsapp_service import _WA_GLOBAL_RATE_BUCKET
    _WA_GLOBAL_RATE_BUCKET.clear()
    yield
    cloud_ai_router.configure(
        keys=saved_keys,
        mode=saved_mode,
        primary_model=saved_primary,
        fast_model=saved_fast,
        timeout_seconds=saved_timeout,
        source=saved_source,
    )
    cloud_ai_router._http_client = saved_client
    _WA_RATE_BUCKETS.clear()
    _WA_GLOBAL_RATE_BUCKET.clear()


def _bootstrap_admin(client) -> dict[str, str]:
    boot = client.post(
        "/api/admin/auth/bootstrap",
        json={"username": "admin_groq", "email": "admin_groq@example.com", "password": "StrongPassword!123"},
    )
    assert boot.status_code == 200
    return {"X-CSRF-Token": boot.json()["csrf_token"]}


def _mock_response(status_code: int, payload: dict | None = None, headers: dict[str, str] | None = None) -> httpx.Response:
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return httpx.Response(status_code=status_code, json=payload or {}, headers=headers or {}, request=req)


def _groq_ok(text: str) -> httpx.Response:
    return _mock_response(200, {"choices": [{"message": {"content": text}}]})


def test_parse_mask_merge_and_redact_helpers():
    raw = f"{_TEST_KEYS[0]}, {_TEST_KEYS[1]}\n# comment\n{_TEST_KEYS[2]};\"{_TEST_KEYS[3]}\"\n{_TEST_KEYS[0]}"
    parsed = parse_api_keys(raw)
    assert parsed == _TEST_KEYS[:4]

    masked_lines = [mask_api_key(k) for k in _TEST_KEYS]
    assert masked_lines[0] == "gsk_****aaaa"
    assert masked_lines[4] == "gsk_****eeee"

    # Re-submitting masked lines + 1 brand-new key keeps all 5 originals and adds the 6th
    new_key = "gsk_foxtrot66666666666666ffff"
    merged = merge_submitted_keys("\n".join(masked_lines + [new_key]), _TEST_KEYS)
    assert merged == _TEST_KEYS + [new_key]

    # Removing line 2 keeps the other 4
    without_second = merge_submitted_keys("\n".join([masked_lines[0]] + masked_lines[2:]), _TEST_KEYS)
    assert without_second == [_TEST_KEYS[0]] + _TEST_KEYS[2:]

    # Clearing keys returns empty list
    assert merge_submitted_keys("\n".join(masked_lines), _TEST_KEYS, clear_keys=True) == []

    # Secret redaction scrubs real Groq keys
    leaked = f"Bearer {_TEST_KEYS[0]} failed with key={_TEST_KEYS[2]}"
    scrubbed = redact_secrets(leaked)
    assert _TEST_KEYS[0] not in scrubbed
    assert _TEST_KEYS[2] not in scrubbed
    assert "[REDACTED_GROQ_KEY]" in scrubbed


def test_qwen_waterfall_order(monkeypatch):
    """Confirm Groq waterfall uses qwen/qwen3.8-27b as primary and openai/gpt-oss-120b as fast model."""
    cloud_ai_router.configure(
        keys=_TEST_KEYS[:1],
        mode="groq_only",
        primary_model="qwen/qwen3.8-27b",
        fast_model="openai/gpt-oss-120b",
    )
    called_models = []

    async def fake_post(self, url, headers=None, json=None, timeout=None):
        called_models.append((json or {}).get("model"))
        if len(called_models) == 1:
            return _mock_response(429, headers={"retry-after": "10"})
        return _groq_ok("Qwen reply ready!")

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    res = asyncio.run(cloud_ai_router.generate_chat([{"role": "user", "content": "kaise ho"}], tier="companion"))
    assert res.ok is True
    assert res.model_used == "groq/openai/gpt-oss-120b"
    assert called_models == ["qwen/qwen3.8-27b", "openai/gpt-oss-120b"]



def test_429_waterfall_70b_to_8b_to_local_ollama_1_5b(monkeypatch):
    """429 on 70B puts keys on cooldown and switches to 8B; total exhaustion falls back silently to Ollama 1.5B (ctx=512, max_tokens=50)."""
    cloud_ai_router.configure(
        keys=_TEST_KEYS,
        mode="groq_first",
        primary_model=DEFAULT_PRIMARY_MODEL,
        fast_model=DEFAULT_FAST_MODEL,
    )
    groq_calls: list[tuple[str, str]] = []

    async def fake_groq_70b_429(self, url, headers=None, json=None, timeout=None):
        model = (json or {}).get("model", "")
        auth = (headers or {}).get("Authorization", "").replace("Bearer ", "")
        groq_calls.append((model, auth))
        if model == DEFAULT_PRIMARY_MODEL:
            return _mock_response(429, {"error": {"message": "rate limit"}}, headers={"retry-after": "60"})
        return _groq_ok("Sahi ha jaan, batao aaj din kaisa guzra?")

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_groq_70b_429)

    res_8b = asyncio.run(
        cloud_ai_router.generate_chat(
            [{"role": "user", "content": "aaj kaam zyada tha"}],
            tier="companion",
        )
    )
    assert res_8b.ok is True
    assert res_8b.model_used == f"groq/{DEFAULT_FAST_MODEL}"
    assert cloud_ai_router.total_429 == 5
    assert cloud_ai_router.active_cooldown_count() == 5
    assert sum(1 for m, _ in groq_calls if m == DEFAULT_PRIMARY_MODEL) == 5
    assert sum(1 for m, _ in groq_calls if m == DEFAULT_FAST_MODEL) == 1

    # Now simulate total 429 exhaustion on BOTH 70B and 8B -> ai_engine must fall back to local Ollama 1.5B
    ollama_payloads: list[dict] = []

    async def fake_all_429_and_ollama(self, url, headers=None, json=None, timeout=None):
        if "api.groq.com" in str(url):
            return _mock_response(429, headers={"retry-after": "60"})
        ollama_payloads.append(dict(json or {}))
        return httpx.Response(
            status_code=200,
            json={"message": {"content": "Offline safety net reply ready."}},
            request=httpx.Request("POST", "http://127.0.0.1:11434/api/chat"),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_all_429_and_ollama)
    monkeypatch.setattr(
        ai_engine,
        "list_installed_models",
        AsyncMock(return_value=(True, ["qwen2.5:3b-instruct-q4_K_M", "qwen2.5:1.5b-instruct-q4_K_M"], None)),
    )
    ai_engine._http_client = None
    ai_engine._consecutive_failures = 0
    ai_engine._circuit_open_until = 0.0

    fallback_res = asyncio.run(ai_engine.generate_chat([{"role": "user", "content": "sunao kya chal raha ha"}]))
    assert fallback_res.ok is True
    assert fallback_res.model_used == "qwen2.5:1.5b-instruct-q4_K_M"
    assert len(ollama_payloads) == 1
    assert ollama_payloads[0]["model"] == "qwen2.5:1.5b-instruct-q4_K_M"
    assert ollama_payloads[0]["options"]["num_ctx"] == 512
    assert ollama_payloads[0]["options"]["num_predict"] == 50
    assert cloud_ai_router.total_ollama_fallbacks >= 1


def test_support_bot_uses_fast_8b_tier_first(db, monkeypatch):
    """Support Bot passes tier='support' so it hits llama-3.1-8b-instant first (saving 70B quota)."""
    cloud_ai_router.configure(
        keys=_TEST_KEYS,
        mode="groq_first",
        primary_model=DEFAULT_PRIMARY_MODEL,
        fast_model=DEFAULT_FAST_MODEL,
    )
    called_models: list[str] = []

    async def fake_post(self, url, headers=None, json=None, timeout=None):
        called_models.append((json or {}).get("model", ""))
        return _groq_ok("Ji, aap EasyPaisa ya JazzCash se payment kar ke screenshot bhej sakte hain.")

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    res = asyncio.run(build_support_ai_reply(db, user_message="payment kaise karun?", record_hits=False))
    assert res["ok"] is True
    assert res["model_used"] == f"groq/{DEFAULT_FAST_MODEL}"
    assert called_models == [DEFAULT_FAST_MODEL]


def test_admin_groq_save_masked_preserve_and_test_keys(client, db, monkeypatch):
    """Admin Panel saves 5 keys, masks them on GET, preserves them when re-saved with 1 new key, and tests each key status."""
    csrf = _bootstrap_admin(client)

    # Save 5 real keys
    save_resp = client.put(
        "/api/admin/ai/groq",
        headers=csrf,
        json={
            "mode": "groq_first",
            "primary_model": DEFAULT_PRIMARY_MODEL,
            "fast_model": DEFAULT_FAST_MODEL,
            "api_keys_text": "\n".join(_TEST_KEYS),
        },
    )
    assert save_resp.status_code == 200
    g = save_resp.json()["groq"]
    assert g["key_count"] == 5
    for real_key in _TEST_KEYS:
        assert real_key not in json.dumps(save_resp.json())

    # Audit log must never contain raw secret keys
    audit = db.query(AuditLog).filter(AuditLog.action == "ai.groq_updated").order_by(AuditLog.created_at.desc()).first()
    assert audit is not None
    for real_key in _TEST_KEYS:
        assert real_key not in (audit.details_json or "")

    # GET returns only masked placeholders
    get_resp = client.get("/api/admin/ai/groq")
    assert get_resp.status_code == 200
    masked_data = get_resp.json()
    assert masked_data["key_count"] == 5
    assert masked_data["masked_keys"] == [mask_api_key(k) for k in _TEST_KEYS]
    for real_key in _TEST_KEYS:
        assert real_key not in json.dumps(masked_data)

    # Re-saving the masked textarea + 1 new key preserves all 5 original real keys + adds the 6th
    sixth_key = "gsk_hotel6666666666666666ffff"
    update_resp = client.put(
        "/api/admin/ai/groq",
        headers=csrf,
        json={
            "mode": "groq_only",
            "primary_model": DEFAULT_PRIMARY_MODEL,
            "fast_model": DEFAULT_FAST_MODEL,
            "api_keys_text": masked_data["masked_textarea"] + f"\n{sixth_key}",
        },
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["groq"]["key_count"] == 6
    assert update_resp.json()["groq"]["mode"] == "groq_only"
    assert cloud_ai_router.get_raw_keys_copy() == _TEST_KEYS + [sixth_key]

    # DB persistence check
    row = db.get(SystemSetting, "groq_cloud")
    assert row is not None
    stored = json.loads(row.value_json)
    assert len(stored["api_keys"]) == 6
    assert stored["mode"] == "groq_only"

    # Test All Keys endpoint reports per-key valid / rate_limited / invalid without leaking secrets
    async def fake_probe(self, url, headers=None, json=None, timeout=None):
        token = (headers or {}).get("Authorization", "").replace("Bearer ", "")
        if token == _TEST_KEYS[1]:
            return _mock_response(429)
        if token == _TEST_KEYS[2]:
            return _mock_response(401)
        return _groq_ok("ok")

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_probe)

    test_resp = client.post(
        "/api/admin/ai/groq/test",
        headers=csrf,
        json={"api_keys_text": update_resp.json()["groq"]["masked_textarea"]},
    )
    assert test_resp.status_code == 200
    body = test_resp.json()
    assert body["total"] == 6
    assert body["valid"] == 4
    assert body["rate_limited"] == 1
    assert body["invalid"] == 1
    statuses = [r["status"] for r in body["results"]]
    assert statuses == ["valid", "rate_limited", "invalid", "valid", "valid", "valid"]
    for real_key in _TEST_KEYS + [sixth_key]:
        assert real_key not in json.dumps(body)


def test_telegram_and_whatsapp_replies_powered_by_groq(db, monkeypatch):
    """Both Telegram (handle_user_message) and WhatsApp (handle_whatsapp_incoming) route through Groq Cloud."""
    cloud_ai_router.configure(
        keys=_TEST_KEYS,
        mode="groq_first",
        primary_model=DEFAULT_PRIMARY_MODEL,
        fast_model=DEFAULT_FAST_MODEL,
    )

    async def fake_post(self, url, headers=None, json=None, timeout=None):
        return _groq_ok("Alina: Yaar aaj thori thakan lag rahi thi, tum batao kaisa guzra din?")

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    # 1. Telegram companion message
    tg_user, _ = get_or_register_telegram_user(
        db,
        telegram_user_id=778801,
        chat_id=778801,
        first_name="Ahsan",
        bot_key="alina",
    )
    db.commit()

    tg_turn = asyncio.run(
        handle_user_message(
            db,
            user=tg_user,
            text="Aaj office mein bahut kaam tha yaar",
            bot_key="alina",
            channel="telegram",
        )
    )
    assert tg_turn.ok is True
    assert tg_turn.model_used == f"groq/{DEFAULT_PRIMARY_MODEL}"
    assert not tg_turn.reply_text.startswith("Alina:")

    # 2. WhatsApp companion message (non-greeting so it uses full AI pipeline)
    wa_res = asyncio.run(
        handle_whatsapp_incoming(
            db,
            app_state=None,
            payload={
                "event": "message",
                "payload": {
                    "from": "923001234567@c.us",
                    "body": "Aaj office mein bahut kaam tha yaar",
                    "fromMe": False,
                },
            },
            send_reply=False,
        )
    )
    assert wa_res["ok"] is True
    assert wa_res["action"] == "chat"
    assert not wa_res["reply"].startswith("Alina:")
    assert cloud_ai_router.total_succeeded == 2


def test_output_cleaner_and_anti_hindi_language_rules():
    """Verify speaker prefix/rule stripping and explicit Hindi/Sanskrit prohibition."""
    dirty = "Ryan: Yaar main bilkul theek hoon!\nReply in 1-2 sentences max, warm and human-like."
    cleaned = sanitize_model_output(dirty)
    assert cleaned == "Yaar main bilkul theek hoon!"
    assert "Reply in 1-2" not in cleaned
    assert "Ryan:" not in cleaned

    ru_rules = language_instruction("roman_ur", gender="female").lower()
    ur_rules = language_instruction("ur", gender="male").lower()
    for forbidden in ("jeevan", "samay", "dhyan", "dukh", "watan", "nihal"):
        assert forbidden in ru_rules
        assert forbidden in ur_rules


def test_groq_only_default_skips_ollama_and_returns_friendly_cooldown_message(client, monkeypatch):
    """Default mode is groq_only; rate-limited keys return friendly retry hint and NEVER contact local Ollama."""
    from app.config import Settings

    assert Settings(_env_file=None).ai_provider_mode == "groq_only"

    cloud_ai_router.configure(
        keys=_TEST_KEYS,
        mode="groq_only",
        primary_model=DEFAULT_PRIMARY_MODEL,
        fast_model=DEFAULT_FAST_MODEL,
    )

    ollama_called = False

    async def fake_post(self, url, headers=None, json=None, timeout=None):
        nonlocal ollama_called
        if "api.groq.com" in str(url):
            return _mock_response(429, headers={"retry-after": "30"})
        ollama_called = True
        raise AssertionError("Should never contact stopped local Ollama in groq_only mode")

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    # 1. All 5 keys rate-limited -> friendly retry/cooldown error, zero Ollama calls
    res = asyncio.run(ai_engine.generate_chat([{"role": "user", "content": "hi"}]))
    assert res.ok is False
    assert res.error_code == "groq_rate_limited"
    assert "seconds" in (res.error_message or "").lower()
    assert ollama_called is False

    # 2. check_health() skips local Ollama completely
    health = asyncio.run(ai_engine.check_health())
    assert health["ollama_disabled"] is True
    assert health["ollama_reachable"] is False
    assert health["installed_models"] == []

    # 3. GET /api/admin/ai/catalog skips local Ollama completely
    csrf = _bootstrap_admin(client)
    cat_resp = client.get("/api/admin/ai/catalog", headers=csrf)
    assert cat_resp.status_code == 200
    assert cat_resp.json()["ollama_disabled"] is True
    assert cat_resp.json()["ollama_reachable"] is False


def test_404_deprecated_model_auto_discovers_live_models(monkeypatch):
    """HTTP 404 model_not_found triggers GET /openai/v1/models, auto-heals models, and completes both key test and chat."""
    from app.services.cloud_ai_router import normalize_groq_model

    assert normalize_groq_model("llama-3.3-70b-versatile") == "qwen/qwen3.8-27b"
    assert normalize_groq_model("llama-3.1-8b-instant") == "openai/gpt-oss-20b"

    cloud_ai_router.configure(
        keys=_TEST_KEYS,
        mode="groq_only",
        primary_model="retired-model-old",
        fast_model="retired-fast-old",
    )
    # Bypass configure() normalization intentionally to test live HTTP 404 recovery
    cloud_ai_router.primary_model = "retired-model-old"
    cloud_ai_router.fast_model = "retired-fast-old"

    async def fake_get(self, url, headers=None, timeout=None):
        assert "openai/v1/models" in str(url)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "whisper-large-v3", "active": True},
                    {"id": "meta-llama/llama-4-scout-17b-16e-instruct", "active": True},
                    {"id": "openai/gpt-oss-20b", "active": True},
                ]
            },
            request=httpx.Request("GET", str(url)),
        )

    async def fake_post(self, url, headers=None, json=None, timeout=None):
        model = (json or {}).get("model", "")
        if "retired" in model:
            return _mock_response(
                404,
                {"error": {"message": f"The model `{model}` does not exist.", "code": "model_not_found"}},
            )
        return _groq_ok("Haan jaan, sab bilkul set chal raha hai!")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    # 1. Key tester heals HTTP 404 via /models and reports Valid with discovered model
    test_results = asyncio.run(cloud_ai_router.test_all_keys(_TEST_KEYS[:2]))
    assert all(r["status"] == "valid" for r in test_results)
    assert "openai/gpt-oss-20b" in test_results[0]["detail"]
    assert cloud_ai_router.fast_model == "openai/gpt-oss-20b"

    # 2. generate_chat heals HTTP 404 on retired primary_model and delivers reply on first attempt
    cloud_ai_router.primary_model = "retired-model-old"
    cloud_ai_router._live_models_cache = []
    chat_res = asyncio.run(
        cloud_ai_router.generate_chat([{"role": "user", "content": "kya haal ha"}], tier="companion")
    )
    assert chat_res.ok is True
    assert "set chal raha hai" in chat_res.content
    assert chat_res.model_used == "groq/meta-llama/llama-4-scout-17b-16e-instruct" or chat_res.model_used == "groq/openai/gpt-oss-20b"


def test_cross_process_polling_sync_loads_keys_from_db(db, monkeypatch):
    """Simulate separate Telegram polling process with 0 keys in RAM auto-loading keys saved to SQLite by Admin Panel."""
    # Admin Panel saves keys into SQLite while polling worker starts with 0 keys in RAM
    db.merge(
        SystemSetting(
            key="groq_cloud",
            category="ai",
            value_json=json.dumps(
                {
                    "mode": "groq_only",
                    "api_keys": _TEST_KEYS,
                    "primary_model": DEFAULT_PRIMARY_MODEL,
                    "fast_model": DEFAULT_FAST_MODEL,
                    "timeout_seconds": 8.0,
                }
            ),
        )
    )
    db.commit()

    cloud_ai_router.configure(keys=[], mode="groq_only", source="none")
    cloud_ai_router._last_db_json = None
    cloud_ai_router._last_db_sync_ts = 0.0
    assert cloud_ai_router.has_keys is False

    async def fake_post(self, url, headers=None, json=None, timeout=None):
        return _groq_ok("Haan jaan, ab bilkul instant reply aa raha ha!")

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    res = asyncio.run(ai_engine.generate_chat([{"role": "user", "content": "hi"}]))
    assert res.ok is True
    assert cloud_ai_router.key_count == 5
    assert "instant reply aa raha ha" in res.content


def test_personas_no_chai_cliche_and_gender_paired_best_friends(db):
    """Alina (for boys) and Ryan (for girls) have real-life best-friend prompts without chai/coffee clichés."""
    from app.services.character_service import DEFAULT_CHARACTERS, get_character_by_slug
    from app.services.conversation_service import build_instant_greeting_reply
    from app.services.prompt_manager import build_character_prompt

    by_slug = {c["slug"]: c for c in DEFAULT_CHARACTERS}
    for slug in ("alina", "ryan"):
        char_def = by_slug[slug]
        blob = " ".join(
            [
                char_def["backstory"],
                char_def["interests"],
                char_def["welcome_message"],
                json.dumps(char_def["example_conversations"], ensure_ascii=False),
            ]
        ).lower()
        assert "chai" not in blob, f"{slug} persona should not prime chai"
        assert "coffee" not in blob, f"{slug} persona should not prime coffee"
        assert "espresso" not in blob, f"{slug} persona should not prime espresso"

    # Build real prompts against seeded DB rows
    tg_user, _ = get_or_register_telegram_user(db, telegram_user_id=991100, chat_id=991100, first_name="Test", bot_key="alina")
    alina = get_character_by_slug(db, "alina")
    ryan = get_character_by_slug(db, "ryan")
    assert alina is not None and ryan is not None

    p_alina = build_character_prompt(
        character=alina,
        user=tg_user,
        memories=[],
        summary=None,
        recent_messages=[],
        user_message="kya haal hai?",
        detected_language="roman_ur",
        bot_key="alina",
    )
    assert "ANTI-CLICHÉ" in p_alina.system_prompt
    assert "kaise ho" in p_alina.system_prompt.lower()
    assert "kar rahi hoon" in p_alina.system_prompt.lower()
    assert "guy" in p_alina.system_prompt.lower()

    p_ryan = build_character_prompt(
        character=ryan,
        user=tg_user,
        memories=[],
        summary=None,
        recent_messages=[],
        user_message="kya haal hai?",
        detected_language="roman_ur",
        bot_key="ryan",
    )
    assert "ANTI-CLICHÉ" in p_ryan.system_prompt
    assert "kaisi ho" in p_ryan.system_prompt.lower()
    assert "kar raha hoon" in p_ryan.system_prompt.lower()
    assert "girl" in p_ryan.system_prompt.lower()

    # Instant greeting checks for Roman Urdu / Urdu / EN
    for _ in range(10):
        g_ryan_ru = build_instant_greeting_reply(bot_key="ryan", character_name="Ryan", gender="male", detected_language="roman_ur", text="gm")
        g_ryan_en = build_instant_greeting_reply(bot_key="ryan", character_name="Ryan", gender="male", detected_language="en", text="gm")
        g_ryan_ur = build_instant_greeting_reply(bot_key="ryan", character_name="Ryan", gender="male", detected_language="ur", text="kkrh")
        assert "chai" not in g_ryan_ru.lower() and "coffee" not in g_ryan_ru.lower()
        assert "chai" not in g_ryan_en.lower() and "coffee" not in g_ryan_en.lower()
        assert "کیا کر رہی ہو" in g_ryan_ur
        g_alina_ur = build_instant_greeting_reply(bot_key="alina", character_name="Alina", gender="female", detected_language="ur", text="kkrh")
        assert "کیا کر رہے ہو" in g_alina_ur


def test_builtin_training_packs_and_spelling_tolerant_rag(db):
    """Curated Alina & Ryan Roman Urdu packs seed idempotently, parse Boy/Girl turns, and match broken spellings."""
    from app.services.training_service import (
        parse_training_text,
        retrieve_training_context,
        seed_builtin_training_packs,
    )

    first = seed_builtin_training_packs(db)
    assert first["created"] == 4
    second = seed_builtin_training_packs(db)
    assert second["created"] == 0 and second["updated"] == 0 and second["skipped"] == 4

    # 1. Broken spelling / informal Roman Urdu matches exact curated examples (no chai spam)
    res_alina_topic = retrieve_training_context(
        db,
        bot_key="alina",
        query="Chalo koi topic start karo romantic and loving phir ham aci pa bat kara ga",
        record_hits=False,
    )
    assert res_alina_topic.matched_example is not None
    assert "chai" not in res_alina_topic.matched_example[1].lower()
    assert "weekend" in res_alina_topic.matched_example[1].lower()

    res_ryan_topic = retrieve_training_context(
        db,
        bot_key="ryan",
        query="Chalo koi topic start karo romantic and loving phir ham aci pa bat kara ga",
        record_hits=False,
    )
    assert res_ryan_topic.matched_example is not None
    assert "chai" not in res_ryan_topic.matched_example[1].lower()
    assert "chahogi" in res_ryan_topic.matched_example[1].lower()

    # 2. SMS typo / mood matching
    res_alina_mood = retrieve_training_context(db, bot_key="alina", query="mood off ha aaj", record_hits=False)
    assert res_alina_mood.matched_example is not None
    assert "tension" in res_alina_mood.matched_example[1].lower()

    res_ryan_mood = retrieve_training_context(db, bot_key="ryan", query="mood off ha aaj", record_hits=False)
    assert res_ryan_mood.matched_example is not None
    assert "tension" in res_ryan_mood.matched_example[1].lower()

    # 3. Boy/Girl multi-turn parser skips decorative headers and preserves speaker direction
    sample_bf = (
        "====================================\n"
        "### CONVERSATION 02 | PERSONA: BOYFRIEND | TONE: PLAYFUL\n"
        "Girl: Batao aaj main kaisi lag rahi hoon?\n"
        "Boy: Mashallah zabardast lag rahi ho!\n"
    )
    parsed_bf = parse_training_text(sample_bf)
    assert len(parsed_bf) == 1
    assert parsed_bf[0].user_prompt == "Batao aaj main kaisi lag rahi hoon?"
    assert parsed_bf[0].assistant_reply == "Mashallah zabardast lag rahi ho!"

    sample_gf = (
        "### CONVERSATION 01 | PERSONA: GIRLFRIEND | TONE: CARING\n"
        "Boy: Yaar aaj bohot thak gaya hoon.\n"
        "Girl: Abhi utho aur thoda rest karo!\n"
    )
    parsed_gf = parse_training_text(sample_gf)
    assert len(parsed_gf) == 1
    assert parsed_gf[0].user_prompt == "Yaar aaj bohot thak gaya hoon."
    assert parsed_gf[0].assistant_reply == "Abhi utho aur thoda rest karo!"


def test_whatsapp_antiban_typing_rate_and_event_guards(db, monkeypatch):
    """Verify WhatsApp anti-ban: 1.5s–3.0s typing delay sequence, 12/min per-user & global limits, and ignore rules."""
    from app.config import Settings
    from app.services import whatsapp_service as ws

    assert Settings(_env_file=None).waha_rate_limit_per_user_per_minute == 12
    assert Settings(_env_file=None).waha_global_rate_limit_per_minute == 30

    # 1. Typing delay scales proportionally and clamps strictly to [1.5, 3.0]
    short_d = ws.compute_typing_delay_seconds("Hi")
    long_d = ws.compute_typing_delay_seconds("x" * 500)
    assert 1.5 <= short_d <= 3.0
    assert 1.5 <= long_d <= 3.0
    assert long_d >= short_d

    # 2. send_humanized_wa_reply calls startTyping -> sleep(1.5..3.0) -> stopTyping -> sendText
    events: list[tuple] = []

    async def fake_typing(chat_id, active):
        events.append(("typing", active))

    async def fake_sleep(secs):
        events.append(("sleep", secs))

    async def fake_send(chat_id, text):
        events.append(("send", text))
        return True

    monkeypatch.setattr(ws, "waha_set_typing", fake_typing)
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(ws, "waha_send_text", fake_send)

    ok = asyncio.run(ws.send_humanized_wa_reply("923001112223@c.us", "Hey! Bilkul theek hoon yaar, sunao?"))
    assert ok is True
    assert events[0] == ("typing", True)
    assert events[1][0] == "sleep" and 1.5 <= events[1][1] <= 3.0
    assert events[2] == ("typing", False)
    assert events[3][0] == "send"

    # 3. Ignore self-messages, groups, statuses, and call events strictly
    for bad_payload, expected_reason in (
        ({"event": "message", "payload": {"from": "923001112223@c.us", "fromMe": True, "body": "hi"}}, "from_me"),
        ({"event": "message", "payload": {"from": "923001112223@c.us", "key": {"fromMe": True}, "body": "hi"}}, "from_me"),
        ({"event": "message", "payload": {"from": "123456@g.us", "fromMe": False, "body": "hi"}}, "group_or_status"),
        ({"event": "message", "payload": {"from": "status@broadcast", "fromMe": False, "body": "hi"}}, "group_or_status"),
        ({"event": "call.received", "payload": {"from": "923001112223@c.us"}}, "event:call.received"),
        ({"event": "message", "payload": {"from": "923001112223@c.us", "type": "call_log", "body": ""}}, "non_chat_type:call_log"),
    ):
        res = asyncio.run(ws.handle_whatsapp_incoming(db, None, bad_payload, send_reply=False))
        assert res.get("ignored") == expected_reason

    # 4. Per-user 12/min limit & global limit enforced
    ws._WA_RATE_BUCKETS.clear()
    ws._WA_GLOBAL_RATE_BUCKET.clear()
    for _ in range(12):
        assert ws._wa_rate_allowed("923001112223@c.us", 12, 30) is True
    assert ws._wa_rate_allowed("923001112223@c.us", 12, 30) is False
    # Different user still allowed under global limit
    assert ws._wa_rate_allowed("923009998887@c.us", 12, 30) is True
    # Fill remaining global cap to 30
    ws._WA_RATE_BUCKETS.clear()
    ws._WA_GLOBAL_RATE_BUCKET.clear()
    for i in range(30):
        assert ws._wa_rate_allowed(f"9230000000{i:02d}@c.us", 12, 30) is True
    assert ws._wa_rate_allowed("923009999999@c.us", 12, 30) is False


def test_admin_users_channel_separation_and_search(client, db):
    """GET /api/admin/users separates Telegram vs WhatsApp users with accurate counts and phone search."""
    from app.services.whatsapp_service import get_or_register_whatsapp_user

    csrf = _bootstrap_admin(client)

    tg_user, _ = get_or_register_telegram_user(
        db, telegram_user_id=770011, chat_id=770011, first_name="Hamza", username="hamza_tg", bot_key="alina"
    )
    wa_user, _ = get_or_register_whatsapp_user(db, whatsapp_phone="923004445556@c.us", push_name="Ayesha WA")
    # Also create a linked TG+WA user
    both_user, _ = get_or_register_telegram_user(
        db, telegram_user_id=770022, chat_id=770022, first_name="Zainab Both", username="zainab_both", bot_key="ryan"
    )
    both_user.whatsapp_phone = "923112223334@c.us"
    db.commit()

    r_all = client.get("/api/admin/users?channel=all", headers=csrf)
    assert r_all.status_code == 200
    d_all = r_all.json()
    assert d_all["telegram_count"] == 2
    assert d_all["whatsapp_count"] == 2
    assert d_all["all_count"] == 3

    r_tg = client.get("/api/admin/users?channel=telegram", headers=csrf)
    assert r_tg.status_code == 200
    tg_ids = {u["id"] for u in r_tg.json()["items"]}
    assert tg_user.id in tg_ids and both_user.id in tg_ids
    assert wa_user.id not in tg_ids

    r_wa = client.get("/api/admin/users?channel=whatsapp", headers=csrf)
    assert r_wa.status_code == 200
    wa_ids = {u["id"] for u in r_wa.json()["items"]}
    assert wa_user.id in wa_ids and both_user.id in wa_ids
    assert tg_user.id not in wa_ids

    r_search = client.get("/api/admin/users?q=923004445556", headers=csrf)
    assert r_search.status_code == 200
    assert len(r_search.json()["items"]) == 1
    assert r_search.json()["items"][0]["id"] == wa_user.id
    assert r_search.json()["items"][0]["channels"] == ["whatsapp"]

    # Dedicated WhatsApp status endpoint includes anti-ban summary and WA-only user count
    st = client.get("/api/admin/whatsapp/status", headers=csrf)
    assert st.status_code == 200
    assert st.json()["whatsapp_only_users"] == 1
    assert st.json()["antiban"]["per_user_per_minute"] == 12
    assert st.json()["antiban"]["global_per_minute"] == 30


def test_admin_telegram_token_save_mask_and_push_live(client, db, monkeypatch, tmp_path):
    """Admin can update & push Alina/Ryan/Support bot tokens without ever leaking raw tokens."""
    from app.config import clear_bot_token_overrides
    from app.models.admin import AuditLog
    import app.telegram.bot as tg_bot_mod

    fake_token = "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw"
    pushed_keys: list[str] = []

    async def fake_get(self, url, *args, **kwargs):
        assert "api.telegram.org/bot" in str(url) and "/getMe" in str(url)
        return httpx.Response(
            200,
            json={"ok": True, "result": {"username": "AlinaLiveTestBot", "first_name": "Alina"}},
            request=httpx.Request("GET", str(url)),
        )

    class _FakeBotApp:
        def __init__(self, key):
            self.key = key
            self.bot = self

        async def initialize(self):
            return None

        async def start(self):
            return None

        async def stop(self):
            return None

        async def shutdown(self):
            return None

    async def fake_register(app_obj, bot_key=None):
        pushed_keys.append(str(bot_key))

    import app.admin.routes as admin_routes_mod
    from app.config import sync_bot_env_file as real_sync_env

    fake_env = tmp_path / ".env"
    fake_env.write_text("ALINA_BOT_TOKEN=old_token\nALINA_BOT_USERNAME=OldAlinaBot\n", encoding="utf-8")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(tg_bot_mod, "build_telegram_application", lambda k: _FakeBotApp(k))
    monkeypatch.setattr(tg_bot_mod, "register_bot_commands", fake_register)
    monkeypatch.setattr(
        admin_routes_mod,
        "sync_bot_env_file",
        lambda k, t, u="": real_sync_env(k, t, u, env_path=fake_env),
    )

    try:
        csrf = _bootstrap_admin(client)

        # Reject malformed token
        bad = client.put("/api/admin/bots/alina/token", json={"token": "not-a-token"}, headers=csrf)
        assert bad.status_code == 400

        # Valid token saves, verifies via getMe, masks, and pushes commands live
        ok = client.put(
            "/api/admin/bots/alina/token",
            json={"token": fake_token, "push": True},
            headers=csrf,
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["ok"] is True
        assert body["username"] == "AlinaLiveTestBot"
        assert body["token_source"] == "db"
        assert body["masked_token"] == "123456789:****Dsaw"
        assert fake_token not in json.dumps(body)
        assert pushed_keys == ["alina"]

        # GET /api/admin/bots returns masked token only
        bots_resp = client.get("/api/admin/bots", headers=csrf)
        assert bots_resp.status_code == 200
        assert fake_token not in bots_resp.text
        alina_row = next(b for b in bots_resp.json()["bots"] if b["bot_key"] == "alina")
        assert alina_row["masked_token"] == "123456789:****Dsaw"
        assert alina_row["token_source"] == "db"

        # Audit log never contains raw token
        audits = db.query(AuditLog).filter(AuditLog.action == "bot.token_updated").all()
        assert len(audits) == 1
        assert fake_token not in (audits[0].details_json or "")

        # Separate push endpoint works cleanly
        push_resp = client.post("/api/admin/bots/alina/push", headers=csrf)
        assert push_resp.status_code == 200
        assert push_resp.json()["commands_pushed"] is True
        assert fake_token not in push_resp.text
        assert pushed_keys == ["alina", "alina"]
    finally:
        clear_bot_token_overrides()


def test_admin_unlimited_and_delete_controls(client, db):
    """Admin can grant/revoke lifetime unlimited access and delete tickets, orders, and users with full audit trails."""
    from app.models.billing import Subscription
    from app.models.support import SubscriptionOrder, SupportTicket
    from app.models.user import TelegramAccount, User
    from app.services.usage_service import check_daily_quota, seed_default_plans
    from app.services.whatsapp_service import get_or_register_whatsapp_user

    seed_default_plans(db)
    db.commit()
    csrf = _bootstrap_admin(client)

    tg_user, _ = get_or_register_telegram_user(
        db, telegram_user_id=880011, chat_id=880011, first_name="Bilal", username="bilal_test", bot_key="alina"
    )
    wa_user, _ = get_or_register_whatsapp_user(db, whatsapp_phone="923009998877@c.us", push_name="Sana Delete")
    tg_user_id = tg_user.id
    wa_user_id = wa_user.id
    db.commit()

    # 1. Grant lifetime Unlimited Access (CSRF enforced)
    assert client.post(f"/api/admin/users/{tg_user_id}/unlimited", json={"enabled": True}).status_code == 403
    grant_resp = client.post(
        f"/api/admin/users/{tg_user_id}/unlimited",
        json={"enabled": True},
        headers=csrf,
    )
    assert grant_resp.status_code == 200
    assert grant_resp.json()["is_unlimited"] is True
    assert grant_resp.json()["plan_code"] == "unlimited"
    assert grant_resp.json()["expires_at"] is None

    db.expire_all()
    sub = db.get(Subscription, grant_resp.json()["subscription_id"])
    assert sub is not None and sub.expires_at is None

    allowed, _, limit, active_plan = check_daily_quota(db, tg_user_id)
    assert allowed is True
    assert limit == 999999
    assert active_plan.code == "unlimited"
    db.commit()

    users_list = client.get("/api/admin/users?channel=telegram", headers=csrf)
    assert users_list.status_code == 200
    bilal_row = next(u for u in users_list.json()["items"] if u["id"] == tg_user_id)
    assert bilal_row["is_unlimited"] is True
    assert bilal_row["daily_limit"] == 999999

    # 2. Revoke Unlimited Access -> returns to free plan
    revoke_resp = client.post(
        f"/api/admin/users/{tg_user_id}/unlimited",
        json={"enabled": False},
        headers=csrf,
    )
    assert revoke_resp.status_code == 200
    assert revoke_resp.json()["is_unlimited"] is False
    assert revoke_resp.json()["plan_code"] == "free"

    # 3. Create sample orders and tickets, capturing plain string IDs before deleting
    order1 = SubscriptionOrder(
        user_id=tg_user_id,
        plan_code="premium",
        payment_method="easypaisa",
        payment_reference="TRX-DEL-01",
        status="pending",
    )
    order2 = SubscriptionOrder(
        user_id=wa_user_id,
        plan_code="vip",
        payment_method="jazzcash",
        payment_reference="TRX-CASCADE-02",
        status="approved",
    )
    ticket1 = SupportTicket(
        user_id=tg_user_id,
        subject="Help",
        message="Need support please",
        status="open",
    )
    ticket2 = SupportTicket(
        user_id=wa_user_id,
        subject="Cascade Ticket",
        message="Should be deleted with user",
        status="open",
    )
    db.add_all([order1, order2, ticket1, ticket2])
    db.flush()
    order1_id = order1.id
    order2_id = order2.id
    ticket1_id = ticket1.id
    ticket2_id = ticket2.id
    db.commit()

    # Delete payment order (404 on repeat)
    del_order = client.delete(f"/api/admin/billing/orders/{order1_id}", headers=csrf)
    assert del_order.status_code == 200
    assert del_order.json()["status"] == "deleted"
    db.expire_all()
    assert db.get(SubscriptionOrder, order1_id) is None
    db.commit()
    assert client.delete(f"/api/admin/billing/orders/{order1_id}", headers=csrf).status_code == 404

    # 4. Delete support ticket (404 on repeat)
    del_ticket = client.delete(f"/api/admin/support/tickets/{ticket1_id}", headers=csrf)
    assert del_ticket.status_code == 200
    assert del_ticket.json()["status"] == "deleted"
    db.expire_all()
    assert db.get(SupportTicket, ticket1_id) is None
    db.commit()
    assert client.delete(f"/api/admin/support/tickets/{ticket1_id}", headers=csrf).status_code == 404

    # 5. Delete user permanently (cascades orders/tickets/accounts)
    del_user = client.delete(f"/api/admin/users/{wa_user_id}", headers=csrf)
    assert del_user.status_code == 200
    assert del_user.json()["status"] == "deleted"
    db.expire_all()
    assert db.get(User, wa_user_id) is None
    assert db.get(SubscriptionOrder, order2_id) is None
    assert db.get(SupportTicket, ticket2_id) is None
    db.commit()
    assert client.delete(f"/api/admin/users/{wa_user_id}", headers=csrf).status_code == 404

    # Also verify telegram user delete cascades TelegramAccount cleanly
    assert db.query(TelegramAccount).filter(TelegramAccount.user_id == tg_user_id).count() >= 1
    db.commit()
    assert client.delete(f"/api/admin/users/{tg_user_id}", headers=csrf).status_code == 200
    db.expire_all()
    assert db.query(TelegramAccount).filter(TelegramAccount.user_id == tg_user_id).count() == 0

    # 6. Audit trail recorded all actions
    actions = {a.action for a in db.query(AuditLog).all()}
    assert {
        "user.unlimited_granted",
        "user.unlimited_revoked",
        "billing.order_deleted",
        "support.ticket_deleted",
        "user.deleted",
    }.issubset(actions)


def test_age_verification_gate_and_mature_mode_non_explicit(client, db):
    """18+ DOB gate blocks under-18 users, unlocks non-explicit Mature Romance for adults, and keeps explicit/nudity filters active."""
    from datetime import date

    from app.security.sanitize import detect_unsafe_request
    from app.services.age_verification import (
        get_age_verification_status,
        verify_user_dob,
    )
    from app.services.relationship_service import VALID_DYNAMIC_MODES, dynamic_mode_guidance
    from app.services.whatsapp_service import get_or_register_whatsapp_user, handle_whatsapp_incoming

    assert "mature" in VALID_DYNAMIC_MODES
    guidance = dynamic_mode_guidance(
        dynamic_mode="mature",
        affection_stage="Close",
        affection_score=55,
        current_mood="flirty",
        affection_style="bold & caring",
    )
    assert "non-explicit" in guidance.lower()
    assert "no nudity" in guidance.lower()

    # Safety filter for explicit/nudity MUST stay active regardless of age verification
    assert detect_unsafe_request("send me nude pics") == "adult_explicit"
    assert detect_unsafe_request("start nsfw roleplay") == "adult_explicit"

    csrf = _bootstrap_admin(client)
    minor_user, _ = get_or_register_telegram_user(
        db, telegram_user_id=990111, chat_id=990111, first_name="Minor", bot_key="alina"
    )
    minor_id = minor_user.id
    wa_user, _ = get_or_register_whatsapp_user(db, whatsapp_phone="923005554433@c.us", push_name="Adult WA")
    wa_id = wa_user.id
    db.commit()

    # Under-18 DOB is blocked and cannot bypass via re-submitting an older DOB
    under18_dob = date(date.today().year - 16, 6, 15).strftime("%d-%m-%Y")
    res_minor = verify_user_dob(db, minor_id, under18_dob, source="telegram_dob")
    assert res_minor["verified"] is False
    assert res_minor["under_18_blocked"] is True
    retry_dob = date(date.today().year - 25, 1, 10).strftime("%d-%m-%Y")
    res_retry = verify_user_dob(db, minor_id, retry_dob, source="telegram_dob")
    assert res_retry["verified"] is False
    assert res_retry["under_18_blocked"] is True
    db.commit()

    # WhatsApp /vibe mature locked until /ageverify passes
    locked = asyncio.run(
        handle_whatsapp_incoming(
            db,
            None,
            {"event": "message", "payload": {"from": "923005554433@c.us", "fromMe": False, "body": "/vibe mature"}},
            send_reply=False,
        )
    )
    assert locked["action"] == "vibe_age_locked"

    adult_dob = date(date.today().year - 22, 3, 20).strftime("%d-%m-%Y")
    verified = asyncio.run(
        handle_whatsapp_incoming(
            db,
            None,
            {"event": "message", "payload": {"from": "923005554433@c.us", "fromMe": False, "body": f"/ageverify {adult_dob}"}},
            send_reply=False,
        )
    )
    assert verified["action"] == "age_verify"
    assert get_age_verification_status(db, wa_id)["verified"] is True

    unlocked = asyncio.run(
        handle_whatsapp_incoming(
            db,
            None,
            {"event": "message", "payload": {"from": "923005554433@c.us", "fromMe": False, "body": "/vibe mature"}},
            send_reply=False,
        )
    )
    assert unlocked["action"] == "vibe_updated"
    db.commit()

    # Admin API enforces CSRF and updates status with audit log
    assert client.post(f"/api/admin/users/{minor_id}/age-verify", json={"action": "reset"}).status_code == 403
    r_reset = client.post(f"/api/admin/users/{minor_id}/age-verify", json={"action": "reset"}, headers=csrf)
    assert r_reset.status_code == 200
    assert r_reset.json()["under_18_blocked"] is False
    assert r_reset.json()["verified"] is False

    r_verify = client.post(f"/api/admin/users/{minor_id}/age-verify", json={"action": "verify"}, headers=csrf)
    assert r_verify.status_code == 200
    assert r_verify.json()["verified"] is True

    r_block = client.post(f"/api/admin/users/{wa_id}/age-verify", json={"action": "block"}, headers=csrf)
    assert r_block.status_code == 200
    assert r_block.json()["under_18_blocked"] is True
    assert r_block.json()["verified"] is False

    db.expire_all()
    actions = {a.action for a in db.query(AuditLog).all()}
    assert {
        "user.age_verify_reset",
        "user.age_verify_verify",
        "user.age_verify_block",
    }.issubset(actions)


def test_sfw_media_gallery_upload_gate_and_delete(client, db):
    """SFW Media Gallery validates magic bytes, enforces CSRF, respects 18+ flag on random pick, and cleans up files on delete."""
    from app.services.media_gallery import pick_random_media, resolve_gallery_file

    csrf = _bootstrap_admin(client)
    tiny_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    tiny_ogg = b"OggS" + b"\x00" * 32

    # 1. CSRF required
    assert client.post(
        "/api/admin/media",
        files={"file": ("a.png", tiny_png, "image/png")},
        data={"media_type": "photo", "bot_key": "alina"},
    ).status_code == 403

    # 2. Reject fake disguised image (invalid magic bytes)
    bad = client.post(
        "/api/admin/media",
        files={"file": ("evil.jpg", b"not-an-image", "image/jpeg")},
        data={"media_type": "photo", "bot_key": "alina"},
        headers=csrf,
    )
    assert bad.status_code == 400

    # 3. Upload valid SFW 18+-tagged photo & voice note
    up_photo = client.post(
        "/api/admin/media",
        files={"file": ("cute.png", tiny_png, "image/png")},
        data={"media_type": "photo", "bot_key": "alina", "caption": "Sweet smile", "mood": "mature", "is_adult_only": "true"},
        headers=csrf,
    )
    assert up_photo.status_code == 200
    photo_item = up_photo.json()["item"]
    photo_id = photo_item["id"]
    photo_fname = photo_item["filename"]

    up_voice = client.post(
        "/api/admin/media",
        files={"file": ("note.ogg", tiny_ogg, "audio/ogg")},
        data={"media_type": "voice", "bot_key": "ryan", "caption": "Hey there", "mood": "sweet", "is_adult_only": "false"},
        headers=csrf,
    )
    assert up_voice.status_code == 200
    voice_id = up_voice.json()["item"]["id"]

    # 4. List endpoint reports accurate counts
    listed = client.get("/api/admin/media", headers=csrf)
    assert listed.status_code == 200
    assert listed.json()["photo_count"] == 1
    assert listed.json()["voice_count"] == 1

    # 5. pick_random_media respects is_adult_only gate for uploaded items
    db.expire_all()
    assert pick_random_media(db, bot_key="alina", media_type="photo", allow_mature=False, include_bundled=False) is None
    picked_adult = pick_random_media(db, bot_key="alina", media_type="photo", allow_mature=True, include_bundled=False)
    assert picked_adult is not None and picked_adult[0]["id"] == photo_id
    picked_voice = pick_random_media(db, bot_key="ryan", media_type="voice", allow_mature=False, include_bundled=False)
    assert picked_voice is not None and picked_voice[0]["id"] == voice_id
    # Built-in bundled SFW portraits work out of the box for both bots
    bundled_alina = pick_random_media(db, bot_key="alina", media_type="photo", allow_mature=False, include_bundled=True)
    bundled_ryan = pick_random_media(db, bot_key="ryan", media_type="photo", allow_mature=False, include_bundled=True)
    assert bundled_alina is not None and bundled_alina[1].is_file()
    assert bundled_ryan is not None and bundled_ryan[1].is_file()
    assert resolve_gallery_file("../../etc/passwd") is None
    db.commit()

    # 6. Delete removes DB entry and file on disk
    del_photo = client.delete(f"/api/admin/media/{photo_id}", headers=csrf)
    assert del_photo.status_code == 200
    assert resolve_gallery_file(photo_fname) is None
    assert client.delete(f"/api/admin/media/{photo_id}", headers=csrf).status_code == 404
    assert client.delete(f"/api/admin/media/{voice_id}", headers=csrf).status_code == 200

    db.expire_all()
    actions = {a.action for a in db.query(AuditLog).all()}
    assert {"media.uploaded", "media.deleted"}.issubset(actions)


def test_natural_photo_request_and_no_repeat_rotation(db):
    """Natural EN/Roman Urdu photo requests trigger 9+9 consistent SFW portraits with no-repeat rotation."""
    from app.security.sanitize import detect_unsafe_request
    from app.services.media_gallery import (
        _BUNDLED_STATIC_GALLERY,
        _resolve_bundled_file,
        is_photo_request,
        pick_random_media,
    )

    alina_items = [it for it in _BUNDLED_STATIC_GALLERY if it["bot_key"] == "alina"]
    ryan_items = [it for it in _BUNDLED_STATIC_GALLERY if it["bot_key"] == "ryan"]
    assert len(alina_items) == 9
    assert len(ryan_items) == 9
    for it in _BUNDLED_STATIC_GALLERY:
        fp = _resolve_bundled_file(it["filename"])
        assert fp is not None and fp.is_file() and fp.read_bytes().startswith(b"\xff\xd8\xff")

    # Positive natural-language requests (EN / Roman Urdu / Urdu)
    for msg in (
        "pic bhejo",
        "apni photo dikhao please",
        "ek selfie bhej do",
        "send me a pic",
        "show me your photo",
        "aur pic bhejo",
        "تصویر بھیجو",
        "selfie",
    ):
        assert is_photo_request(msg) is True, f"Expected photo request for: {msg!r}"

    # Negative / unrelated phrases must NOT auto-send photos
    for msg in (
        "hello kaisi ho aaj",
        "don't send pic",
        "photo mat bhejna",
        "I had a long day at work today",
    ):
        assert is_photo_request(msg) is False, f"Unexpected photo request for: {msg!r}"

    # Explicit/nudity requests MUST stay blocked by safety filter
    assert detect_unsafe_request("send nude photo") == "adult_explicit"

    # No-repeat rotation returns all 9 unique photos before repeating
    seen_alina = set()
    for _ in range(9):
        picked = pick_random_media(db, bot_key="alina", media_type="photo", user_id="rot_user_a")
        assert picked is not None
        seen_alina.add(picked[0]["filename"])
    assert len(seen_alina) == 9

    seen_ryan = set()
    for _ in range(9):
        picked = pick_random_media(db, bot_key="ryan", media_type="photo", user_id="rot_user_r")
        assert picked is not None
        seen_ryan.add(picked[0]["filename"])
    assert len(seen_ryan) == 9

    # Scene-hint matching picks relevant photo
    gym_pick = pick_random_media(db, bot_key="ryan", media_type="photo", user_id="hint_u", hint_text="gym pic bhejo")
    assert gym_pick is not None and "gym" in gym_pick[0]["filename"]
