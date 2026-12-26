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


def test_five_key_round_robin_rotation(monkeypatch):
    """Consecutive calls rotate cleanly across key_1 -> key_2 -> key_3 -> key_4 -> key_5 -> key_1."""
    cloud_ai_router.configure(
        keys=_TEST_KEYS,
        mode="groq_first",
        primary_model=DEFAULT_PRIMARY_MODEL,
        fast_model=DEFAULT_FAST_MODEL,
    )
    seen_keys: list[str] = []
    seen_models: list[str] = []

    async def fake_post(self, url, headers=None, json=None, timeout=None):
        auth = (headers or {}).get("Authorization", "")
        seen_keys.append(auth.replace("Bearer ", ""))
        seen_models.append((json or {}).get("model", ""))
        return _groq_ok("Main bilkul theek hoon jaan, tum sunao?")

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    async def _run():
        results = []
        for _ in range(6):
            results.append(
                await cloud_ai_router.generate_chat(
                    [{"role": "system", "content": "Be Alina"}, {"role": "user", "content": "kkrh"}],
                    tier="companion",
                )
            )
        return results

    results = asyncio.run(_run())
    assert all(r.ok for r in results)
    assert all(r.model_used == f"groq/{DEFAULT_PRIMARY_MODEL}" for r in results)
    assert seen_keys == _TEST_KEYS + [_TEST_KEYS[0]]
    assert seen_models == [DEFAULT_PRIMARY_MODEL] * 6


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

    assert normalize_groq_model("llama-3.3-70b-versatile") == "openai/gpt-oss-120b"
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



