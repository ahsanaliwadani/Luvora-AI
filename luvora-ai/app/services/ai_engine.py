"""Local AI inference engine backed by Ollama with ARM64 low-RAM safeguards, circuit breaker, and output sanitization."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx
import psutil

from app.config import Settings, get_settings
from app.security.sanitize import redact_secrets, sanitize_model_output

logger = logging.getLogger(__name__)


@dataclass
class InferenceResult:
    ok: bool
    content: str
    model_used: str
    latency_ms: int
    error_code: str | None = None
    error_message: str | None = None


class OllamaAIEngine:
    """Managed Ollama inference client with bounded concurrency, circuit breaker, and honest failure reporting."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._semaphore = asyncio.Semaphore(self.settings.ollama_concurrency_limit)
        self._waiting = 0
        self._active = 0
        self._state_lock = asyncio.Lock()

        # Circuit breaker protects 1 OCPU VPS from cascading timeouts
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0
        self._circuit_threshold = 3
        self._circuit_cooldown_seconds = 15.0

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

    async def list_installed_models(self) -> tuple[bool, list[str], str | None]:
        url = f"{self.settings.ollama_host}/api/tags"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                payload = resp.json()
                models = [str(m.get("name", "")) for m in payload.get("models", []) if m.get("name")]
                return True, models, None
        except Exception as exc:
            err = redact_secrets(str(exc))
            return False, [], err

    async def check_health(self) -> dict[str, Any]:
        reachable, models, error = await self.list_installed_models()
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
        if memory_pressure and self.fallback_model in installed:
            return self.fallback_model
        if self.primary_model in installed:
            return self.primary_model
        if self.fallback_model in installed:
            return self.fallback_model
        return None

    async def generate_chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens_override: int | None = None,
    ) -> InferenceResult:
        start = time.monotonic()
        self._total_requests += 1

        # Fast-fail when circuit breaker is open to preserve low-RAM responsiveness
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

        # Check queue capacity before waiting
        async with self._state_lock:
            if self._waiting >= self.queue_max_size:
                self._record_failure("queue_full")
                return InferenceResult(
                    ok=False,
                    content="",
                    model_used="",
                    latency_ms=int((time.monotonic() - start) * 1000),
                    error_code="queue_full",
                    error_message="The local AI server is currently busy with other requests. Please try again in a moment.",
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
                error_message="Your request waited too long in the queue on this server. Please send it again shortly.",
            )

        async with self._state_lock:
            self._waiting = max(0, self._waiting - 1)
            self._active += 1

        try:
            reachable, installed, _err = await self.list_installed_models()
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
            model_name = self._choose_model(installed, memory_pressure)
            if not model_name:
                logger.warning("No configured Ollama model available. Installed=%s", installed)
                self._record_failure("model_missing")
                return InferenceResult(
                    ok=False,
                    content="",
                    model_used="",
                    latency_ms=int((time.monotonic() - start) * 1000),
                    error_code="model_missing",
                    error_message="No configured local AI model is currently installed on the server.",
                )

            payload = {
                "model": model_name,
                "messages": messages,
                "stream": False,
                "keep_alive": self.settings.ollama_keep_alive,
                "options": {
                    "temperature": self.temperature,
                    "top_p": self.top_p,
                    "num_predict": max_tokens_override or self.max_tokens,
                    "num_ctx": self.num_ctx,
                    "num_thread": self.settings.ollama_num_threads,
                },
            }

            last_error = ""
            attempts = self.settings.ollama_max_retries + 1
            for attempt in range(attempts):
                try:
                    async with httpx.AsyncClient(timeout=float(self.settings.ollama_timeout_seconds)) as client:
                        resp = await client.post(f"{self.settings.ollama_host}/api/chat", json=payload)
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
                    logger.warning("Ollama inference timeout (attempt %d/%d, model=%s)", attempt + 1, attempts, model_name)
                except Exception as exc:
                    last_error = redact_secrets(str(exc))
                    logger.warning("Ollama inference error (attempt %d/%d, model=%s): %s", attempt + 1, attempts, model_name, last_error)

                if attempt + 1 < attempts:
                    if model_name != self.fallback_model and self.fallback_model in installed:
                        model_name = self.fallback_model
                        payload["model"] = model_name
                    await asyncio.sleep(1.0)

            self._record_failure("inference_failed")
            return InferenceResult(
                ok=False,
                content="",
                model_used=model_name,
                latency_ms=int((time.monotonic() - start) * 1000),
                error_code="inference_failed",
                error_message="I could not generate a reply because the local AI model did not respond in time. No fake reply was produced.",
            )
        finally:
            async with self._state_lock:
                self._active = max(0, self._active - 1)
            self._semaphore.release()


# Shared singleton for FastAPI + Telegram bot handlers
ai_engine = OllamaAIEngine()
