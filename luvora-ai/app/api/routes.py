"""Public health endpoints and authenticated Telegram webhook receiver."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app import __version__
from app.config import get_settings
from app.database import check_database_health, get_db
from app.schemas.api import HealthResponse
from app.security.hashing import constant_time_equals
from app.services.ai_engine import ai_engine
from app.telegram.bot import process_webhook_update

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["api"])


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


@router.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, bool]:
    settings = get_settings()
    if not settings.webhook_secret_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WEBHOOK_SECRET_TOKEN is not configured.",
        )

    if not x_telegram_bot_api_secret_token or not constant_time_equals(
        x_telegram_bot_api_secret_token, settings.webhook_secret_token
    ):
        logger.warning("Rejected Telegram webhook request with invalid secret token.")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid webhook secret.")

    tg_app = getattr(request.app.state, "telegram_app", None)
    if not tg_app:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Telegram bot is not initialized.")

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload.") from exc

    await process_webhook_update(tg_app, payload)
    return {"ok": True}
