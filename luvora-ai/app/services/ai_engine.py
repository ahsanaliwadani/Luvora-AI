"""Fast local AI inference engine backed by Ollama with 60s model cache, persistent HTTP pool, circuit breaker, and output sanitization."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx
import psutil

from app.config import Settings, get_settings
from app.security.sanitize import redact_secrets, sanitize_model_output

logger = logging.getLogger(__name__)

_MODEL_TAG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{1,120}$")

RECOMMENDED_MODELS: list[dict[str, Any]] = [
    {
        "tag": "qwen2.5:3b-instruct-q4_K_M",
        "label": "Qwen 2.5 · 3B Instruct (Recommended)",
        "ram": "~2.10 GB",
        "speed": "Best Quality",
        "strength": "Cleanest Roman Urdu, Urdu Nastaliq & English on 6 GB RAM",
    },
    {
        "tag": "qwen2.5:1.5b-instruct-q4_K_M",
        "label": "Qwen 2.5 · 1.5B Instruct (Fast Backup)",
        "ram": "~1.15 GB",
        "speed": "Fast + Smart",
        "strength": "Low-latency backup when 1 OCPU exceeds 15s",
    },
    {
        "tag": "alina-model:latest",
        "label": "Alina Custom (3B Anti-Gibberish)",
        "ram": "~2.10 GB",
        "speed": "Persona-Locked",
        "strength": "Custom Modelfile: female Pakistani grammar + strict SMS rules",
    },
    {
        "tag": "ryan-model:latest",
        "label": "Ryan Custom (3B Anti-Gibberish)",
        "ram": "~2.10 GB",
        "speed": "Persona-Locked",
        "strength": "Custom Modelfile: male Pakistani grammar + strict SMS rules",
    },
    {
        "tag": "llama3.2:1b-instruct-q4_K_M",
        "label": "Llama 3.2 · 1B Instruct",
        "ram": "~0.85 GB",
        "speed": "Ultra-Fast",
        "strength": "Very warm, natural English texting rhythm",
    },
    {
        "tag": "smollm2:1.7b",
        "label": "SmolLM2 · 1.7B",
        "ram": "~1.20 GB",
        "speed": "Fast",
        "strength": "Playful expressive English dialogue",
    },
    {
        "tag": "gemma2:2b-instruct-q4_K_M",
        "label": "Gemma 2 · 2B Instruct",
        "ram": "~1.70 GB",
        "speed": "Balanced",
        "strength": "Descriptive cozy storytelling & witty banter",
    },
    {
        "tag": "llama3.2:3b-instruct-q4_K_M",
        "label": "Llama 3.2 · 3B Instruct",
        "ram": "~2.10 GB",
        "speed": "Rich RP",
        "strength": "Deep emotional nuance & high English consistency",
    },
]

_BLOCKED_FALLBACK_MODELS: frozenset[str] = frozenset({"qwen2.5:0.5b-instruct-q4_K_M"})


def validate_model_tag(model_name: str) -> str:
    cleaned = (model_name or "").strip()
    if not cleaned or ".." in cleaned or not _MODEL_TAG_RE.match(cleaned):
        raise ValueError("Invalid Ollama model tag. Use characters like llama3.2:1b-instruct-q4_K_M.")
    return cleaned


@dataclass
class InferenceResult:
    ok: bool
    content: str
    model_used: str
    latency_ms: int
    error_code: str | None = None
    error_message: str | None = None


class OllamaAIEngine:
    """Managed Ollama inference client optimized for fast low-RAM ARM64 responses."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._semaphore = asyncio.Semaphore(self.settings.ollama_concurrency_limit)
        self._waiting = 0
        self._active = 0
        self._state_lock = asyncio.Lock()

        # Model list cache eliminates redundant GET /api/tags before every chat message
        self._models_cache: list[str] = []
        self._models_cache_ts: float = 0.0
        self._models_cache_ttl: float = 60.0

        # Persistent keep-alive HTTP client pool
        self._http_client: httpx.AsyncClient | None = None

        # Circuit breaker protects 1 OCPU VPS from cascading timeouts
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0
        self._circuit_threshold = 3
        self._circuit_cooldown_seconds = 12.0

        # Lightweight runtime metrics
        self._total_requests = 0
        self._total_succeeded = 0
        self._total_failed = 0
        self._total_latency_ms = 0
        self._last_error_code: str | None = None

        # Runtime-tunable overrides (updated safely from admin AI settings)
        self.primary_model = self.settings.ollama_primary_model
        self.fallback_model = self.settings.ollama_fallback_model
        self.temperature = self.settings.ollama_temperature
        self.top_p = self.settings.ollama_top_p
        self.max_tokens = self.settings.ollama_max_tokens
        self.num_ctx = self.settings.ollama_num_ctx
        self.concurrency_limit = self.settings.ollama_concurrency_limit
        self.queue_max_size = self.settings.ollama_queue_max_size

        # Background Ollama model pull tracker
        self._pull_task: asyncio.Task[None] | None = None
        self._pull_state: dict[str, Any] = {
            "active": False,
            "model": "",
            "status": "idle",
            "completed": 0,
            "total": 0,
            "percent": 0,
            "error": None,
        }

    def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                base_url=self.settings.ollama_host,
                timeout=httpx.Timeout(float(self.settings.ollama_timeout_seconds), connect=5.0),
            )
        return self._http_client

    def _effective_threads(self) -> int:
        if self.settings.ollama_num_threads and self.settings.ollama_num_threads > 0:
            return self.settings.ollama_num_threads
        return max(1, os.cpu_count() or 1)

    def update_runtime_config(
        self,
        *,
        primary_model: str | None = None,
        fallback_model: str | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        max_tokens: int | None = None,
        num_ctx: int | None = None,
        concurrency_limit: int | None = None,
        queue_max_size: int | None = None,
    ) -> None:
        if primary_model is not None:
            self.primary_model = primary_model.strip()
        if fallback_model is not None:
            self.fallback_model = fallback_model.strip()
        if temperature is not None:
            self.temperature = temperature
        if top_p is not None:
            self.top_p = top_p
        if max_tokens is not None:
            self.max_tokens = max_tokens
        if num_ctx is not None:
            self.num_ctx = num_ctx
        if queue_max_size is not None:
            self.queue_max_size = queue_max_size
        if concurrency_limit is not None and concurrency_limit != self.concurrency_limit:
            self.concurrency_limit = concurrency_limit
            self._semaphore = asyncio.Semaphore(concurrency_limit)
        # Invalidate cache so new model selection applies immediately
        self._models_cache_ts = 0.0

    def load_runtime_settings_from_db(self, db: Any) -> bool:
        """Load persisted SystemSetting('ai_runtime') on startup and automatically avoid legacy 0.5B fallback."""
        from app.models.admin import SystemSetting

        row = db.get(SystemSetting, "ai_runtime")
        if not row or not row.value_json:
            return False
        try:
            stored = json.loads(row.value_json)
            if not isinstance(stored, dict):
                return False
        except json.JSONDecodeError:
            return False

        primary = stored.get("primary_model")
        fallback = stored.get("fallback_model")
        migrated = False
        if isinstance(primary, str) and primary.strip() in _BLOCKED_FALLBACK_MODELS:
            primary = self.settings.ollama_primary_model
            stored["primary_model"] = primary
            migrated = True
        if isinstance(fallback, str) and fallback.strip() in _BLOCKED_FALLBACK_MODELS:
            fallback = self.settings.ollama_fallback_model
            stored["fallback_model"] = fallback
            migrated = True

        self.update_runtime_config(
            primary_model=primary if isinstance(primary, str) and primary.strip() else None,
            fallback_model=fallback if isinstance(fallback, str) and fallback.strip() else None,
            temperature=float(stored["temperature"]) if stored.get("temperature") is not None else None,
            top_p=float(stored["top_p"]) if stored.get("top_p") is not None else None,
            max_tokens=int(stored["max_tokens"]) if stored.get("max_tokens") is not None else None,
            num_ctx=int(stored["num_ctx"]) if stored.get("num_ctx") is not None else None,
            concurrency_limit=int(stored["concurrency_limit"]) if stored.get("concurrency_limit") is not None else None,
            queue_max_size=int(stored["queue_max_size"]) if stored.get("queue_max_size") is not None else None,
        )
        if migrated:
            row.value_json = json.dumps(stored)
            db.flush()
            logger.info(
                "Upgraded legacy 0.5B ai_runtime setting -> primary=%s fallback=%s",
                self.primary_model,
                self.fallback_model,
            )
        return True

    @property
    def circuit_state(self) -> str:
        return "open" if time.monotonic() < self._circuit_open_until else "closed"

    def _record_success(self, latency_ms: int) -> None:
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0
        self._total_succeeded += 1
        self._total_latency_ms += latency_ms
        self._last_error_code = None

    def _record_failure(self, code: str) -> None:
        self._total_failed += 1
        self._last_error_code = code
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._circuit_threshold:
            self._circuit_open_until = time.monotonic() + self._circuit_cooldown_seconds
            logger.warning(
                "AI circuit breaker opened for %.0fs after %d consecutive failures (last=%s)",
                self._circuit_cooldown_seconds,
                self._consecutive_failures,
                code,
            )

    @staticmethod
    def get_system_resources() -> dict[str, Any]:
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage(".")
        cpu_pct = psutil.cpu_percent(interval=None)
        return {
            "cpu_percent": round(cpu_pct, 1),
            "ram_used_mb": round(vm.used / (1024 * 1024), 1),
            "ram_total_mb": round(vm.total / (1024 * 1024), 1),
            "ram_available_mb": round(vm.available / (1024 * 1024), 1),
            "ram_percent": round(vm.percent, 1),
            "disk_used_gb": round(disk.used / (1024**3), 2),
            "disk_total_gb": round(disk.total / (1024**3), 2),
            "disk_percent": round(disk.percent, 1),
        }

    async def list_installed_models(self, *, use_cache: bool = False) -> tuple[bool, list[str], str | None]:
        now = time.monotonic()
        if use_cache and self._models_cache and (now - self._models_cache_ts) < self._models_cache_ttl:
            return True, list(self._models_cache), None

        try:
            client = self._get_client()
            resp = await client.get("/api/tags", timeout=5.0)
            resp.raise_for_status()
            payload = resp.json()
            models = [str(m.get("name", "")) for m in payload.get("models", []) if m.get("name")]
            self._models_cache = models
            self._models_cache_ts = now
            return True, models, None
        except Exception as exc:
            err = redact_secrets(str(exc))
            return False, [], err

    async def check_health(self) -> dict[str, Any]:
        reachable, models, error = await self.list_installed_models(use_cache=False)
        resources = self.get_system_resources()
        primary_available = self.primary_model in models
        fallback_available = self.fallback_model in models
        active_model = self.primary_model if primary_available else (self.fallback_model if fallback_available else "")
        avg_latency = (
            round(self._total_latency_ms / self._total_succeeded, 1) if self._total_succeeded > 0 else None
        )

        return {
            "ollama_reachable": reachable,
            "ollama_host": self.settings.ollama_host,
            "primary_model": self.primary_model,
            "primary_available": primary_available,
            "fallback_model": self.fallback_model,
            "fallback_available": fallback_available,
            "active_model": active_model,
            "installed_models": models,
            "queue_waiting": self._waiting,
            "active_requests": self._active,
            "concurrency_limit": self.concurrency_limit,
            "queue_max_size": self.queue_max_size,
            "circuit_state": self.circuit_state,
            "metrics": {
                "total_requests": self._total_requests,
                "total_succeeded": self._total_succeeded,
                "total_failed": self._total_failed,
                "avg_latency_ms": avg_latency,
                "last_error_code": self._last_error_code,
            },
            "resources": resources,
            "memory_pressure": resources["ram_percent"] >= self.settings.ollama_ram_warn_percent,
            "error": error,
        }

    def _choose_model(self, installed: list[str], memory_pressure: bool) -> str | None:
        if memory_pressure and self.fallback_model in installed and self.fallback_model not in _BLOCKED_FALLBACK_MODELS:
            return self.fallback_model
        if self.primary_model in installed and self.primary_model not in _BLOCKED_FALLBACK_MODELS:
            return self.primary_model
        if self.fallback_model in installed and self.fallback_model not in _BLOCKED_FALLBACK_MODELS:
            return self.fallback_model
        # Never auto-fallback to broken 0.5B model; prioritize clean multilingual models first
        for candidate in (
            "qwen2.5:3b-instruct-q4_K_M",
            "qwen2.5:1.5b-instruct-q4_K_M",
            "alina-model:latest",
            "ryan-model:latest",
            "llama3.2:3b-instruct-q4_K_M",
            "gemma2:2b-instruct-q4_K_M",
            "smollm2:1.7b",
            "llama3.2:1b-instruct-q4_K_M",
        ):
            if candidate in installed:
                return candidate
        safe_installed = [m for m in installed if m not in _BLOCKED_FALLBACK_MODELS]
        if safe_installed:
            return safe_installed[0]
        return None

    def get_pull_status(self) -> dict[str, Any]:
        return dict(self._pull_state)

    async def _run_model_pull(self, model_name: str) -> None:
        self._pull_state = {
            "active": True,
            "model": model_name,
            "status": "starting",
            "completed": 0,
            "total": 0,
            "percent": 0,
            "error": None,
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.settings.ollama_host,
                timeout=httpx.Timeout(900.0, connect=8.0),
            ) as pull_client:
                async with pull_client.stream("POST", "/api/pull", json={"name": model_name, "stream": True}) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            evt = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if evt.get("error"):
                            raise RuntimeError(str(evt["error"]))
                        total = int(evt.get("total") or 0)
                        completed = int(evt.get("completed") or 0)
                        pct = int(round((completed / total) * 100)) if total > 0 else self._pull_state.get("percent", 0)
                        self._pull_state.update(
                            {
                                "status": str(evt.get("status") or "downloading")[:80],
                                "completed": completed,
                                "total": total,
                                "percent": min(100, max(0, pct)),
                            }
                        )
            self._models_cache_ts = 0.0
            self._pull_state.update({"active": False, "status": "completed", "percent": 100, "error": None})
            logger.info("Successfully pulled Ollama model '%s'", model_name)
        except Exception as exc:
            err = redact_secrets(str(exc))
            self._pull_state.update({"active": False, "status": "failed", "error": err[:240]})
            logger.warning("Failed to pull Ollama model '%s': %s", model_name, err)

    def start_model_pull(self, model_name: str) -> dict[str, Any]:
        cleaned = validate_model_tag(model_name)
        if self._pull_task and not self._pull_task.done():
            raise RuntimeError(f"Already pulling '{self._pull_state.get('model')}' — wait for it to finish.")
        self._pull_state = {
            "active": True,
            "model": cleaned,
            "status": "queued",
            "completed": 0,
            "total": 0,
            "percent": 0,
            "error": None,
        }
        self._pull_task = asyncio.create_task(self._run_model_pull(cleaned))
        return self.get_pull_status()

    async def generate_chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens_override: int | None = None,
        temperature_override: float | None = None,
        repeat_penalty_override: float | None = None,
        model_override: str | None = None,
    ) -> InferenceResult:
        start = time.monotonic()
        self._total_requests += 1

        if self.circuit_state == "open":
            remaining = max(1, int(self._circuit_open_until - time.monotonic()))
            return InferenceResult(
                ok=False,
                content="",
                model_used="",
                latency_ms=int((time.monotonic() - start) * 1000),
                error_code="circuit_open",
                error_message=f"The local AI engine is recovering from recent errors. Please retry in {remaining} seconds.",
            )

        async with self._state_lock:
            if self._waiting >= self.queue_max_size:
                self._record_failure("queue_full")
                return InferenceResult(
                    ok=False,
                    content="",
                    model_used="",
                    latency_ms=int((time.monotonic() - start) * 1000),
                    error_code="queue_full",
                    error_message="The local AI server is currently busy. Please try again in a few seconds.",
                )
            self._waiting += 1

        try:
            await asyncio.wait_for(self._semaphore.acquire(), timeout=float(self.settings.ollama_timeout_seconds))
        except asyncio.TimeoutError:
            async with self._state_lock:
                self._waiting = max(0, self._waiting - 1)
            self._record_failure("queue_timeout")
            return InferenceResult(
                ok=False,
                content="",
                model_used="",
                latency_ms=int((time.monotonic() - start) * 1000),
                error_code="queue_timeout",
                error_message="Your request waited too long in queue. Please send it again shortly.",
            )

        async with self._state_lock:
            self._waiting = max(0, self._waiting - 1)
            self._active += 1

        try:
            reachable, installed, _err = await self.list_installed_models(use_cache=True)
            if not reachable:
                self._record_failure("ollama_unreachable")
                return InferenceResult(
                    ok=False,
                    content="",
                    model_used="",
                    latency_ms=int((time.monotonic() - start) * 1000),
                    error_code="ollama_unreachable",
                    error_message="The local AI engine is currently offline or unreachable.",
                )

            resources = self.get_system_resources()
            memory_pressure = resources["ram_percent"] >= self.settings.ollama_ram_warn_percent
            if model_override and model_override in installed and not memory_pressure:
                model_name = model_override
            else:
                model_name = self._choose_model(installed, memory_pressure)
            if not model_name:
                self._record_failure("model_missing")
                return InferenceResult(
                    ok=False,
                    content="",
                    model_used="",
                    latency_ms=int((time.monotonic() - start) * 1000),
                    error_code="model_missing",
                    error_message="No local AI model is installed on the server.",
                )

            keep_alive_val: str | int = -1 if self.settings.ollama_keep_alive == "-1" else self.settings.ollama_keep_alive
            payload = {
                "model": model_name,
                "messages": messages,
                "stream": False,
                "keep_alive": keep_alive_val,
                "options": {
                    "temperature": temperature_override if temperature_override is not None else self.temperature,
                    "top_p": self.top_p,
                    "top_k": 36,
                    "repeat_penalty": repeat_penalty_override if repeat_penalty_override is not None else 1.15,
                    "num_batch": 128,
                    "num_predict": max_tokens_override or self.max_tokens,
                    "num_ctx": self.num_ctx,
                    "num_thread": self._effective_threads(),
                    "stop": ["\nUser:", "\nAssistant:", "\n{{user}}:", "<|im_end|>", "<|eot_id|>", "<|end_of_text|>"],
                },
            }

            client = self._get_client()
            last_error = ""
            attempts = self.settings.ollama_max_retries + 1
            for attempt in range(attempts):
                try:
                    resp = await client.post("/api/chat", json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                    raw_text = str((data.get("message") or {}).get("content", ""))
                    text = sanitize_model_output(raw_text)
                    if not text:
                        raise ValueError("Ollama returned an empty response body.")
                    latency_ms = int((time.monotonic() - start) * 1000)
                    self._record_success(latency_ms)
                    return InferenceResult(
                        ok=True,
                        content=text,
                        model_used=model_name,
                        latency_ms=latency_ms,
                    )
                except httpx.TimeoutException:
                    last_error = "timeout"
                    logger.warning("Ollama timeout (attempt %d/%d, model=%s)", attempt + 1, attempts, model_name)
                except Exception as exc:
                    last_error = redact_secrets(str(exc))
                    self._models_cache_ts = 0.0
                    logger.warning("Ollama error (attempt %d/%d, model=%s): %s", attempt + 1, attempts, model_name, last_error)

                if attempt + 1 < attempts:
                    if model_name != self.fallback_model and self.fallback_model in installed:
                        model_name = self.fallback_model
                        payload["model"] = model_name
                    await asyncio.sleep(0.4)

            self._record_failure("inference_failed")
            return InferenceResult(
                ok=False,
                content="",
                model_used=model_name,
                latency_ms=int((time.monotonic() - start) * 1000),
                error_code="inference_failed",
                error_message="Local AI timed out. Please try a shorter message or retry in a moment.",
            )
        finally:
            async with self._state_lock:
                self._active = max(0, self._active - 1)
            self._semaphore.release()

    async def warmup(self, model_override: str | None = None) -> dict[str, Any]:
        """Preload the active model into RAM (keep_alive=-1) so the first user message responds immediately."""
        start = time.monotonic()
        reachable, installed, err = await self.list_installed_models(use_cache=False)
        if not reachable:
            logger.warning("Ollama warmup skipped: server unreachable (%s)", err)
            return {"ok": False, "model": "", "latency_ms": 0, "error": err or "Ollama unreachable"}

        target = model_override.strip() if model_override else self._choose_model(installed, memory_pressure=False)
        if not target:
            logger.warning("Ollama warmup skipped: no models installed")
            return {"ok": False, "model": "", "latency_ms": 0, "error": "No models installed"}

        keep_alive_val: str | int = -1 if self.settings.ollama_keep_alive == "-1" else self.settings.ollama_keep_alive
        payload = {
            "model": target,
            "messages": [{"role": "user", "content": "hi"}],
            "stream": False,
            "keep_alive": keep_alive_val,
            "options": {
                "num_predict": 1,
                "num_ctx": self.num_ctx,
                "num_thread": self._effective_threads(),
            },
        }
        try:
            client = self._get_client()
            resp = await client.post("/api/chat", json=payload, timeout=120.0)
            resp.raise_for_status()
            latency_ms = int((time.monotonic() - start) * 1000)
            logger.info("Ollama model '%s' warmed and pinned in RAM (%d ms)", target, latency_ms)
            return {"ok": True, "model": target, "latency_ms": latency_ms, "error": None}
        except Exception as exc:
            err_msg = redact_secrets(str(exc))
            logger.warning("Ollama warmup failed for '%s': %s", target, err_msg)
            return {"ok": False, "model": target, "latency_ms": int((time.monotonic() - start) * 1000), "error": err_msg}


# Shared singleton for FastAPI + Telegram bot handlers
ai_engine = OllamaAIEngine()
