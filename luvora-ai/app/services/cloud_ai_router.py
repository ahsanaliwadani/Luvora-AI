"""5-Key Groq Cloud AI Router with async-safe round-robin rotation, 429 cooldown tracking, dual-model waterfall, and automatic 404 live model discovery."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from app.config import get_settings
from app.security.sanitize import redact_secrets, sanitize_model_output

logger = logging.getLogger(__name__)

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
VALID_AI_MODES = ("groq_first", "groq_only", "ollama_only")
DEFAULT_PRIMARY_MODEL = "openai/gpt-oss-120b"
DEFAULT_FAST_MODEL = "openai/gpt-oss-20b"

_DEPRECATED_MODEL_REPLACEMENTS: dict[str, str] = {
    "llama-3.3-70b-versatile": "openai/gpt-oss-120b",
    "llama-3.1-8b-instant": "openai/gpt-oss-20b",
    "llama3-70b-8192": "openai/gpt-oss-120b",
    "llama3-8b-8192": "openai/gpt-oss-20b",
    "llama-3.2-90b-vision-preview": "meta-llama/llama-4-maverick-17b-128e-instruct",
    "llama-3.2-11b-vision-preview": "meta-llama/llama-4-scout-17b-16e-instruct",
}

_PREFERRED_PRIMARY_ORDER: tuple[str, ...] = (
    "openai/gpt-oss-120b",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "qwen/qwen3-32b",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "openai/gpt-oss-20b",
)

_PREFERRED_FAST_ORDER: tuple[str, ...] = (
    "openai/gpt-oss-20b",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "qwen/qwen3-32b",
    "openai/gpt-oss-120b",
)

_NON_CHAT_MODEL_RE = re.compile(
    r"(?:whisper|prompt-guard|llama-guard|safeguard|tts|playai|orpheus|embed|distil|compound)",
    re.IGNORECASE,
)

ProviderMode = Literal["groq_first", "groq_only", "ollama_only"]

_SPLIT_RE = re.compile(r"[\s,;]+")


def normalize_groq_model(model_name: str | None, *, fallback: str = DEFAULT_PRIMARY_MODEL) -> str:
    """Normalize and auto-upgrade decommissioned Groq model IDs to current live replacements."""
    cleaned = (model_name or "").strip()
    if not cleaned:
        return fallback
    return _DEPRECATED_MODEL_REPLACEMENTS.get(cleaned, cleaned)


def parse_api_keys(raw: str | list[str] | None) -> list[str]:
    """Parse newline- or comma-separated Groq API keys, ignoring comments, trimming quotes, and deduplicating."""
    if raw is None:
        return []
    lines = raw if isinstance(raw, list) else str(raw or "").splitlines()
    tokens: list[str] = []
    for raw_line in lines:
        line = str(raw_line or "").strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"\s+#.*$", "", line)
        tokens.extend(_SPLIT_RE.split(line))
    seen: set[str] = set()
    out: list[str] = []
    for tok in tokens:
        cleaned = tok.strip().strip('"').strip("'")
        if not cleaned or cleaned.startswith("#"):
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out


def mask_api_key(key: str) -> str:
    """Return a safe masked display string like gsk_****abcd without exposing secrets."""
    val = (key or "").strip()
    if not val:
        return ""
    if len(val) <= 8:
        return "****"
    return f"{val[:4]}****{val[-4:]}"


def is_masked_key(value: str) -> bool:
    """Return True if the submitted textarea line looks like a masked placeholder."""
    return "****" in (value or "").strip()


def merge_submitted_keys(raw_text: str, existing_keys: list[str], *, clear_keys: bool = False) -> list[str]:
    """Merge Admin Panel textarea lines while preserving stored real keys for unchanged masked entries."""
    if clear_keys:
        return []
    lines = parse_api_keys(raw_text)
    if not lines:
        return []

    masked_to_real: dict[str, list[str]] = {}
    for k in existing_keys:
        masked_to_real.setdefault(mask_api_key(k), []).append(k)

    merged: list[str] = []
    seen: set[str] = set()
    for line in lines:
        if is_masked_key(line):
            candidates = masked_to_real.get(line) or []
            if candidates:
                real = candidates.pop(0)
                if real not in seen:
                    seen.add(real)
                    merged.append(real)
        else:
            if line not in seen:
                seen.add(line)
                merged.append(line)
    return merged


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _extract_groq_error(resp: httpx.Response) -> tuple[str, str]:
    """Extract sanitized (error_code, message) from Groq API error responses."""
    err_code = ""
    err_msg = ""
    try:
        body = resp.json()
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            err_code = str(err.get("code") or err.get("type") or "").strip()
            err_msg = str(err.get("message") or "").strip()
    except Exception:
        err_msg = (resp.text or "").strip()
    detail = redact_secrets(err_msg)[:140]
    return err_code, detail


def _is_model_unavailable_response(resp: httpx.Response, err_code: str, detail: str) -> bool:
    if resp.status_code == 404:
        return True
    low_code = err_code.lower()
    low_detail = detail.lower()
    return resp.status_code == 400 and (
        "model_not_found" in low_code
        or "decommissioned" in low_code
        or "decommissioned" in low_detail
        or "does not exist" in low_detail
        or "not found" in low_detail
    )


def _pick_preferred_model(live_models: list[str], preferred_order: tuple[str, ...]) -> str:
    live_set = set(live_models)
    for candidate in preferred_order:
        if candidate in live_set:
            return candidate
    return live_models[0] if live_models else ""


def _build_chat_payload(
    *,
    model_name: str,
    messages: list[dict[str, str]],
    temperature: float,
    top_p: float,
    max_tokens: int,
) -> dict[str, Any]:
    is_gpt_oss = model_name.startswith("openai/gpt-oss")
    effective_tokens = max(int(max_tokens), 220) if is_gpt_oss else int(max_tokens)
    payload: dict[str, Any] = {
        "model": model_name,
        "messages": messages,
        "temperature": float(temperature),
        "top_p": float(top_p),
        "max_tokens": effective_tokens,
    }
    if is_gpt_oss:
        payload["reasoning_effort"] = "low"
    return payload


@dataclass
class CloudInferenceResult:
    ok: bool
    content: str
    model_used: str
    latency_ms: int
    key_index: int = -1
    error_code: str | None = None
    error_message: str | None = None


class GroqCloudRouter:
    """Round-robin multi-key Groq router with per-(key, model) cooldowns, dual-model waterfall, and 404 live model discovery."""

    def __init__(self) -> None:
        settings = get_settings()
        self._lock = asyncio.Lock()
        self._rr_index: int = 0
        self._cooldowns: dict[tuple[str, str], float] = {}
        self._http_client: httpx.AsyncClient | None = None
        self._live_models_cache: list[str] = []
        self._live_models_cache_ts: float = 0.0
        self._last_db_json: str | None = None
        self._last_db_sync_ts: float = 0.0

        self.mode: ProviderMode = settings.ai_provider_mode if settings.ai_provider_mode in VALID_AI_MODES else "groq_only"
        self.primary_model: str = normalize_groq_model(settings.groq_primary_model, fallback=DEFAULT_PRIMARY_MODEL)
        self.fast_model: str = normalize_groq_model(settings.groq_fast_model, fallback=DEFAULT_FAST_MODEL)
        self.timeout_seconds: float = float(settings.groq_timeout_seconds or 8.0)

        env_keys = parse_api_keys(settings.groq_api_keys)
        self._keys: list[str] = list(env_keys)
        self._source: str = "env" if env_keys else "none"

        # Live runtime telemetry (never exposes secrets)
        self.last_latency_ms: int = 0
        self.last_model_used: str = ""
        self.last_tier: str = ""
        self.last_key_index: int = -1
        self.last_error_code: str | None = None
        self.total_succeeded: int = 0
        self.total_failed: int = 0
        self.total_429: int = 0
        self.total_ollama_fallbacks: int = 0

    @property
    def has_keys(self) -> bool:
        return bool(self._keys)

    @property
    def key_count(self) -> int:
        return len(self._keys)

    def get_raw_keys_copy(self) -> list[str]:
        return list(self._keys)

    def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout_seconds, connect=4.0),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._http_client

    def configure(
        self,
        *,
        keys: list[str] | None = None,
        mode: str | None = None,
        primary_model: str | None = None,
        fast_model: str | None = None,
        timeout_seconds: float | None = None,
        source: str | None = None,
    ) -> None:
        if mode is not None and mode in VALID_AI_MODES:
            self.mode = mode  # type: ignore[assignment]
        if primary_model is not None and primary_model.strip():
            self.primary_model = normalize_groq_model(primary_model, fallback=DEFAULT_PRIMARY_MODEL)
        if fast_model is not None and fast_model.strip():
            self.fast_model = normalize_groq_model(fast_model, fallback=DEFAULT_FAST_MODEL)
        if timeout_seconds is not None:
            self.timeout_seconds = max(2.0, min(30.0, float(timeout_seconds)))
        if keys is not None:
            self._keys = parse_api_keys(keys)
            self._cooldowns.clear()
            self._rr_index = 0
            self._live_models_cache = []
            self._live_models_cache_ts = 0.0
            if source is not None:
                self._source = source
            elif self._keys:
                self._source = "db"
            else:
                self._source = "none"

    def load_from_db(self, db: Any) -> bool:
        """Load persisted SystemSetting('groq_cloud') on startup, falling back to .env GROQ_API_KEYS."""
        from app.models.admin import SystemSetting

        settings = get_settings()
        env_keys = parse_api_keys(settings.groq_api_keys)
        row = db.get(SystemSetting, "groq_cloud")
        if not row or not row.value_json:
            self.configure(
                keys=env_keys,
                mode=settings.ai_provider_mode,
                primary_model=settings.groq_primary_model,
                fast_model=settings.groq_fast_model,
                timeout_seconds=settings.groq_timeout_seconds,
                source="env" if env_keys else "none",
            )
            return False

        try:
            stored = json.loads(row.value_json)
            if not isinstance(stored, dict):
                return False
        except json.JSONDecodeError:
            return False

        stored_keys = parse_api_keys(stored.get("api_keys") or [])
        final_keys = stored_keys if stored_keys else env_keys
        final_source = "db" if stored_keys else ("env" if env_keys else "none")
        self.configure(
            keys=final_keys,
            mode=str(stored.get("mode") or settings.ai_provider_mode),
            primary_model=str(stored.get("primary_model") or settings.groq_primary_model),
            fast_model=str(stored.get("fast_model") or settings.groq_fast_model),
            timeout_seconds=float(stored.get("timeout_seconds") or settings.groq_timeout_seconds),
            source=final_source,
        )
        self._last_db_json = row.value_json
        self._last_db_sync_ts = time.monotonic()
        return True

    def sync_from_db_if_stale(self, *, force: bool = False) -> bool:
        """Reload groq_cloud config from SQLite when another worker (e.g. Admin Panel) updated it."""
        now = time.monotonic()
        if not force and self._keys and (now - self._last_db_sync_ts) < 5.0:
            return False
        self._last_db_sync_ts = now
        try:
            from app.database import session_scope
            from app.models.admin import SystemSetting

            with session_scope() as db:
                row = db.get(SystemSetting, "groq_cloud")
                if not row or not row.value_json:
                    return False
                if row.value_json == self._last_db_json:
                    return False
                return self.load_from_db(db)
        except Exception:
            return False

    def _is_on_cooldown(self, key: str, model: str, now: float) -> bool:
        kh = _key_hash(key)
        all_until = self._cooldowns.get((kh, "*"), 0.0)
        if now < all_until:
            return True
        pair_until = self._cooldowns.get((kh, model), 0.0)
        return now < pair_until

    def _mark_cooldown(self, key: str, model: str, seconds: float) -> None:
        kh = _key_hash(key)
        self._cooldowns[(kh, model)] = time.monotonic() + max(5.0, min(3600.0, seconds))

    async def _next_round_robin_order(self) -> list[tuple[int, str]]:
        """Atomically advance the round-robin pointer and return [(index, key), ...] starting at it."""
        async with self._lock:
            n = len(self._keys)
            if n == 0:
                return []
            start = self._rr_index % n
            self._rr_index = (start + 1) % n
            return [((start + offset) % n, self._keys[(start + offset) % n]) for offset in range(n)]

    def active_cooldown_count(self) -> int:
        now = time.monotonic()
        return sum(1 for until in self._cooldowns.values() if now < until)

    def min_cooldown_remaining_seconds(self) -> int:
        """Return seconds until the soonest cooled-down (key, model) pair becomes available."""
        now = time.monotonic()
        remaining = [until - now for until in self._cooldowns.values() if now < until]
        if not remaining:
            return 0
        return max(1, int(round(min(remaining))))

    def _models_for_tier(self, tier: str) -> list[str]:
        if (tier or "").lower() == "support":
            models = [self.fast_model, self.primary_model]
        else:
            models = [self.primary_model, self.fast_model]
        return list(dict.fromkeys(m for m in models if m))

    async def fetch_live_models(self, api_key: str, *, force_refresh: bool = False) -> tuple[int, list[str], str]:
        """Query Groq /openai/v1/models and return (http_status, ordered_chat_models, detail)."""
        now = time.monotonic()
        if not force_refresh and self._live_models_cache and (now - self._live_models_cache_ts) < 600.0:
            return 200, list(self._live_models_cache), "cached"

        client = self._get_client()
        try:
            resp = await client.get(
                GROQ_MODELS_URL,
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=6.0,
            )
        except Exception as exc:
            return 0, [], redact_secrets(str(exc))[:100]

        if resp.status_code != 200:
            _code, detail = _extract_groq_error(resp)
            return resp.status_code, [], detail or f"HTTP {resp.status_code}"

        try:
            data = resp.json()
            raw_items = data.get("data") if isinstance(data, dict) else []
        except Exception as exc:
            return 200, [], str(exc)[:100]

        available: list[str] = []
        for item in raw_items or []:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if not mid or _NON_CHAT_MODEL_RE.search(mid):
                continue
            if item.get("active") is False:
                continue
            available.append(mid)

        ordered: list[str] = []
        for pref in _PREFERRED_PRIMARY_ORDER + _PREFERRED_FAST_ORDER:
            if pref in available and pref not in ordered:
                ordered.append(pref)
        for mid in available:
            if mid not in ordered:
                ordered.append(mid)

        if ordered:
            self._live_models_cache = list(ordered)
            self._live_models_cache_ts = time.monotonic()
        return 200, ordered, f"{len(ordered)} active chat model(s)"

    def _auto_heal_models_from_live(self, live_models: list[str]) -> None:
        if not live_models:
            return
        live_set = set(live_models)
        if self.primary_model not in live_set:
            healed_primary = _pick_preferred_model(live_models, _PREFERRED_PRIMARY_ORDER)
            if healed_primary:
                logger.warning("Auto-switched deprecated/missing Groq primary_model %s -> %s", self.primary_model, healed_primary)
                self.primary_model = healed_primary
        if self.fast_model not in live_set:
            healed_fast = _pick_preferred_model(live_models, _PREFERRED_FAST_ORDER)
            if healed_fast:
                logger.warning("Auto-switched deprecated/missing Groq fast_model %s -> %s", self.fast_model, healed_fast)
                self.fast_model = healed_fast

    async def generate_chat(
        self,
        messages: list[dict[str, str]],
        *,
        tier: str = "companion",
        temperature: float = 0.6,
        top_p: float = 0.9,
        max_tokens: int = 110,
    ) -> CloudInferenceResult:
        """Execute Groq round-robin + dual-model waterfall with zero-downtime 429 & 404 failover."""
        start = time.monotonic()
        if not self._keys:
            return CloudInferenceResult(
                ok=False,
                content="",
                model_used="",
                latency_ms=0,
                error_code="no_groq_keys",
                error_message="No Groq API keys configured.",
            )

        strict_messages = [
            {"role": str(m.get("role")), "content": str(m.get("content") or "").strip()}
            for m in messages
            if isinstance(m, dict)
            and m.get("role") in {"system", "user", "assistant"}
            and str(m.get("content") or "").strip()
        ]
        if not strict_messages:
            return CloudInferenceResult(
                ok=False,
                content="",
                model_used="",
                latency_ms=0,
                error_code="empty_messages",
                error_message="No valid messages provided.",
            )

        queue: list[str] = self._models_for_tier(tier)
        tried_models: set[str] = set()
        ordered_keys = await self._next_round_robin_order()
        client = self._get_client()
        last_err_code = "groq_failed"
        last_err_msg = "All Groq API keys failed or hit rate limits."
        discovered_on_404 = False

        while queue:
            model_name = queue.pop(0)
            if model_name in tried_models:
                continue
            tried_models.add(model_name)

            payload = _build_chat_payload(
                model_name=model_name,
                messages=strict_messages,
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens,
            )

            for key_idx, api_key in ordered_keys:
                if self._is_on_cooldown(api_key, model_name, time.monotonic()):
                    continue

                try:
                    resp = await client.post(
                        GROQ_CHAT_URL,
                        headers={
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                        },
                        json=payload,
                        timeout=self.timeout_seconds,
                    )
                except httpx.TimeoutException:
                    last_err_code = "groq_timeout"
                    last_err_msg = f"Groq timeout on {model_name} (key #{key_idx + 1})."
                    self._mark_cooldown(api_key, model_name, 15.0)
                    logger.warning("Groq timeout model=%s key=#%d", model_name, key_idx + 1)
                    continue
                except Exception as exc:
                    last_err_code = "groq_network_error"
                    last_err_msg = redact_secrets(str(exc))[:180]
                    logger.warning("Groq network error model=%s key=#%d: %s", model_name, key_idx + 1, last_err_msg)
                    continue

                if resp.status_code == 429:
                    self.total_429 += 1
                    retry_after_raw = resp.headers.get("retry-after") or ""
                    try:
                        cooldown_s = float(retry_after_raw) if retry_after_raw else 60.0
                    except ValueError:
                        cooldown_s = 60.0
                    self._mark_cooldown(api_key, model_name, cooldown_s)
                    last_err_code = "groq_rate_limited"
                    last_err_msg = f"Rate limited (429) on {model_name}."
                    logger.info("Groq 429 cooldown %.0fs for model=%s key=#%d", cooldown_s, model_name, key_idx + 1)
                    continue

                if resp.status_code in {401, 403}:
                    self._mark_cooldown(api_key, "*", 300.0)
                    last_err_code = "groq_auth_failed"
                    last_err_msg = f"Invalid Groq key #{key_idx + 1} (HTTP {resp.status_code})."
                    logger.warning("Groq auth error HTTP %d for key=#%d (disabled 5m)", resp.status_code, key_idx + 1)
                    continue

                err_code, err_detail = ("", "") if resp.status_code == 200 else _extract_groq_error(resp)

                if _is_model_unavailable_response(resp, err_code, err_detail):
                    self._mark_cooldown(api_key, model_name, 1800.0)
                    last_err_code = err_code or f"groq_http_{resp.status_code}"
                    last_err_msg = err_detail or f"Model {model_name} unavailable on Groq (HTTP {resp.status_code})."
                    logger.warning("Groq model unavailable (%s) model=%s: %s", resp.status_code, model_name, last_err_msg)
                    if not discovered_on_404:
                        discovered_on_404 = True
                        m_status, live_models, _ = await self.fetch_live_models(api_key, force_refresh=True)
                        if m_status == 200 and live_models:
                            self._auto_heal_models_from_live(live_models)
                            pref_order = _PREFERRED_FAST_ORDER if (tier or "").lower() == "support" else _PREFERRED_PRIMARY_ORDER
                            extra_models = [m for m in pref_order if m in live_models and m not in tried_models and m not in queue]
                            for m in live_models:
                                if m not in tried_models and m not in queue and m not in extra_models:
                                    extra_models.append(m)
                            queue = extra_models[:4] + queue
                            break
                    continue

                if resp.status_code >= 500:
                    self._mark_cooldown(api_key, model_name, 20.0)
                    last_err_code = f"groq_http_{resp.status_code}"
                    last_err_msg = err_detail or f"Groq server error HTTP {resp.status_code}."
                    continue

                if resp.status_code != 200:
                    last_err_code = err_code or f"groq_http_{resp.status_code}"
                    last_err_msg = err_detail or f"HTTP {resp.status_code}"
                    logger.warning("Groq unexpected HTTP %d model=%s key=#%d: %s", resp.status_code, model_name, key_idx + 1, last_err_msg)
                    continue

                try:
                    data = resp.json()
                    raw_text = str((((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or "")
                except Exception as exc:
                    last_err_code = "groq_bad_json"
                    last_err_msg = str(exc)[:120]
                    continue

                cleaned = sanitize_model_output(raw_text)
                if not cleaned:
                    last_err_code = "groq_empty_output"
                    last_err_msg = f"Groq returned empty text on {model_name}."
                    continue

                latency_ms = int((time.monotonic() - start) * 1000)
                self.last_latency_ms = latency_ms
                self.last_model_used = model_name
                self.last_tier = "tier_1_70b" if model_name == self.primary_model else "tier_2_8b"
                self.last_key_index = key_idx
                self.last_error_code = None
                self.total_succeeded += 1
                return CloudInferenceResult(
                    ok=True,
                    content=cleaned,
                    model_used=f"groq/{model_name}",
                    latency_ms=latency_ms,
                    key_index=key_idx,
                )

        self.total_failed += 1
        self.last_error_code = last_err_code
        retry_s = self.min_cooldown_remaining_seconds()
        if last_err_code == "groq_rate_limited":
            wait_hint = f"about {retry_s} seconds" if retry_s > 0 else "a few seconds"
            last_err_msg = f"All Groq keys are temporarily busy right now — please try again in {wait_hint}."
        return CloudInferenceResult(
            ok=False,
            content="",
            model_used="",
            latency_ms=int((time.monotonic() - start) * 1000),
            error_code=last_err_code,
            error_message=last_err_msg,
        )

    async def test_single_key(self, index: int, api_key: str) -> dict[str, Any]:
        """Probe one Groq API key against the fast endpoint; on 404 model_not_found, auto-discover live models via /models."""
        masked = mask_api_key(api_key)
        started = time.monotonic()
        client = self._get_client()
        probe_model = self.fast_model or DEFAULT_FAST_MODEL

        async def _probe_chat(model_id: str) -> httpx.Response:
            payload = _build_chat_payload(
                model_name=model_id,
                messages=[{"role": "user", "content": "Reply with OK"}],
                temperature=0.0,
                top_p=1.0,
                max_tokens=64,
            )
            return await client.post(
                GROQ_CHAT_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=6.0,
            )

        try:
            resp = await _probe_chat(probe_model)
            if resp.status_code != 200:
                err_code, err_detail = _extract_groq_error(resp)
                if _is_model_unavailable_response(resp, err_code, err_detail):
                    m_status, live_models, m_detail = await self.fetch_live_models(api_key, force_refresh=True)
                    if m_status in {401, 403}:
                        latency_ms = int((time.monotonic() - started) * 1000)
                        return {"index": index + 1, "masked": masked, "status": "invalid", "latency_ms": latency_ms, "detail": f"HTTP {m_status}: {m_detail}"}
                    if m_status == 200 and live_models:
                        self._auto_heal_models_from_live(live_models)
                        alt_model = _pick_preferred_model(live_models, _PREFERRED_FAST_ORDER)
                        if alt_model and alt_model != probe_model:
                            probe_model = alt_model
                            resp = await _probe_chat(probe_model)

            latency_ms = int((time.monotonic() - started) * 1000)
            if resp.status_code == 200:
                return {"index": index + 1, "masked": masked, "status": "valid", "latency_ms": latency_ms, "detail": f"OK ({probe_model})"}
            if resp.status_code == 429:
                return {"index": index + 1, "masked": masked, "status": "rate_limited", "latency_ms": latency_ms, "detail": f"HTTP 429 ({probe_model})"}
            if resp.status_code in {401, 403}:
                _c, detail = _extract_groq_error(resp)
                return {"index": index + 1, "masked": masked, "status": "invalid", "latency_ms": latency_ms, "detail": f"HTTP {resp.status_code} ({detail or 'invalid key'})"}
            _c, detail = _extract_groq_error(resp)
            return {
                "index": index + 1,
                "masked": masked,
                "status": "error",
                "latency_ms": latency_ms,
                "detail": f"HTTP {resp.status_code}: {detail}" if detail else f"HTTP {resp.status_code}",
            }
        except Exception as exc:
            latency_ms = int((time.monotonic() - started) * 1000)
            return {
                "index": index + 1,
                "masked": masked,
                "status": "error",
                "latency_ms": latency_ms,
                "detail": redact_secrets(str(exc))[:80],
            }

    async def test_all_keys(self, keys_override: list[str] | None = None) -> list[dict[str, Any]]:
        keys = keys_override if keys_override is not None else list(self._keys)
        if not keys:
            return []
        tasks = [self.test_single_key(idx, k) for idx, k in enumerate(keys)]
        return list(await asyncio.gather(*tasks))

    def get_status(self) -> dict[str, Any]:
        masked_keys = [mask_api_key(k) for k in self._keys]
        return {
            "mode": self.mode,
            "source": self._source,
            "key_count": len(self._keys),
            "masked_keys": masked_keys,
            "masked_textarea": "\n".join(masked_keys),
            "primary_model": self.primary_model,
            "fast_model": self.fast_model,
            "timeout_seconds": self.timeout_seconds,
            "active_tier": self.last_tier or (
                "ollama" if (self.mode == "ollama_only" or (self.mode == "groq_first" and not self._keys)) else "tier_1_70b"
            ),
            "last_model_used": self.last_model_used,
            "last_latency_ms": self.last_latency_ms,
            "last_key_index": self.last_key_index,
            "last_error_code": self.last_error_code,
            "active_cooldowns": self.active_cooldown_count(),
            "metrics": {
                "total_succeeded": self.total_succeeded,
                "total_failed": self.total_failed,
                "total_429": self.total_429,
                "total_ollama_fallbacks": self.total_ollama_fallbacks,
            },
        }


# Shared singleton across FastAPI, Telegram bots, Support Bot, WhatsApp, and Admin Panel
cloud_ai_router = GroqCloudRouter()
