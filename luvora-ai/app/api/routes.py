"""Public health endpoints and authenticated dual-bot Telegram webhook receivers."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app import __version__
from app.config import get_settings
from app.database import check_database_health, get_db
from app.schemas.api import HealthResponse
from app.security.hashing import constant_time_equals
from app.services.ai_engine import ai_engine
from app.services.bot_registry import WEBHOOK_BOT_KEYS
from app.telegram.bot import process_webhook_update

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["api"])

_SEEN_UPDATES: dict[tuple[str, int], float] = {}
_SEEN_UPDATE_TTL_SECONDS = 600.0
_SEEN_UPDATE_MAX_ITEMS = 8192


def _is_duplicate_update(bot_key: str, update_id: int | None) -> bool:
    if update_id is None:
        return False
    now = time.monotonic()
    # Prune stale entries periodically
    if len(_SEEN_UPDATES) > _SEEN_UPDATE_MAX_ITEMS:
        cutoff = now - _SEEN_UPDATE_TTL_SECONDS
        stale = [k for k, ts in _SEEN_UPDATES.items() if ts < cutoff]
        for k in stale:
            _SEEN_UPDATES.pop(k, None)
        while len(_SEEN_UPDATES) >= _SEEN_UPDATE_MAX_ITEMS:
            oldest_key = next(iter(_SEEN_UPDATES))
            _SEEN_UPDATES.pop(oldest_key, None)

    cache_key = (bot_key, int(update_id))
    prev_ts = _SEEN_UPDATES.get(cache_key)
    if prev_ts is not None and (now - prev_ts) < _SEEN_UPDATE_TTL_SECONDS:
        return True
    _SEEN_UPDATES[cache_key] = now
    return False


@router.get("/health", response_model=HealthResponse)
async def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    settings = get_settings()
    db_ok = check_database_health(db)
    ai_health = await ai_engine.check_health()
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        app=settings.app_name,
        version=__version__,
        database="ok" if db_ok else "error",
        ollama_reachable=bool(ai_health["ollama_reachable"]),
        active_model=str(ai_health["active_model"]),
        telegram_mode=settings.effective_telegram_mode,
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/health/ai")
async def ai_health_check() -> dict:
    """Dedicated local AI model health and resource monitor endpoint."""
    return await ai_engine.check_health()


async def _handle_webhook_for_bot(
    bot_key: str,
    request: Request,
    secret_header: str | None,
) -> dict[str, bool]:
    settings = get_settings()
    expected_secret = settings.webhook_secret_for(bot_key)
    if not expected_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WEBHOOK_SECRET_TOKEN is not configured.",
        )

    if not secret_header or not constant_time_equals(secret_header, expected_secret):
        logger.warning("Rejected Telegram webhook request for bot '%s' with invalid secret token.", bot_key)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid webhook secret.")

    tg_apps = getattr(request.app.state, "telegram_apps", None) or {}
    tg_app = tg_apps.get(bot_key)
    if not tg_app and bot_key == "default":
        tg_app = getattr(request.app.state, "telegram_app", None)
    if not tg_app:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Telegram bot '{bot_key}' is not initialized.",
        )

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload.") from exc

    raw_update_id = payload.get("update_id") if isinstance(payload, dict) else None
    update_id = int(raw_update_id) if isinstance(raw_update_id, int) else None
    if _is_duplicate_update(bot_key, update_id):
        return {"ok": True, "deduplicated": True}

    await process_webhook_update(tg_app, payload)
    return {"ok": True}


@router.post("/telegram/webhook/{bot_key}")
async def telegram_bot_webhook(
    bot_key: str,
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, bool]:
    normalized = bot_key.strip().lower()
    if normalized not in WEBHOOK_BOT_KEYS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown Telegram bot endpoint.")
    return await _handle_webhook_for_bot(normalized, request, x_telegram_bot_api_secret_token)


@router.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, bool]:
    return await _handle_webhook_for_bot("default", request, x_telegram_bot_api_secret_token)


@router.post("/webhooks/whatsapp")
async def whatsapp_waha_webhook(
    request: Request,
    x_waha_secret: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Receive self-hosted WAHA WhatsApp webhook events (NOWEB engine)."""
    from app.services.whatsapp_service import handle_whatsapp_incoming

    settings = get_settings()
    if settings.waha_webhook_secret.strip():
        if not x_waha_secret or not constant_time_equals(x_waha_secret, settings.waha_webhook_secret.strip()):
            logger.warning("Rejected WhatsApp webhook request with invalid secret header.")
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid WhatsApp webhook secret.")

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload.") from exc

    if not settings.whatsapp_enabled:
        logger.warning("WhatsApp webhook received while WHATSAPP_ENABLED=false — reply will NOT be sent.")

    return await handle_whatsapp_incoming(
        db,
        request.app.state,
        payload if isinstance(payload, dict) else {},
        send_reply=bool(settings.whatsapp_enabled),
    )
