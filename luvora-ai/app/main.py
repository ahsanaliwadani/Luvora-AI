"""Main FastAPI application entry point for Luvora AI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import __version__
from app.admin.auth import ensure_initial_admin
from app.admin.routes import router as admin_router
from app.api.routes import router as api_router
from app.config import get_settings
from app.database import init_db, session_scope
from app.security.sanitize import SecretRedactingFilter, redact_secrets
from app.services.character_service import seed_default_characters
from app.services.usage_service import seed_default_plans
from app.telegram.bot import build_all_telegram_applications, register_bot_commands

logger = logging.getLogger(__name__)


def _configure_logging() -> None:
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    redactor = SecretRedactingFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(redactor)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    _configure_logging()
    settings = get_settings()
    settings.ensure_directories()

    import asyncio
    from app.services.ai_engine import ai_engine
    from app.services.cloud_ai_router import cloud_ai_router
    from app.services.training_service import seed_builtin_training_packs

    # Initialize schema, idempotent defaults & restore persisted AI runtime locks
    from app.config import load_telegram_tokens_from_db
    init_db()
    with session_scope() as db:
        seed_default_plans(db)
        seed_default_characters(db)
        seed_builtin_training_packs(db)
        ensure_initial_admin(db)
        ai_engine.load_runtime_settings_from_db(db)
        cloud_ai_router.load_from_db(db)
        load_telegram_tokens_from_db(db)

    bg_tasks: list[asyncio.Task] = []

    # Initialize all configured Telegram bot applications (Alina, Ryan, or legacy fallback)
    tg_apps = build_all_telegram_applications()
    app.state.telegram_apps = tg_apps
    app.state.telegram_app = tg_apps.get("default") or next(iter(tg_apps.values()), None)

    started_apps = []
    for bot_key, tg_app in tg_apps.items():
        try:
            await tg_app.initialize()
            await tg_app.start()
            started_apps.append((bot_key, tg_app))
            bg_tasks.append(asyncio.create_task(register_bot_commands(tg_app, bot_key=bot_key)))
            secret_tok = settings.webhook_secret_for(bot_key)
            webhook_url = settings.webhook_full_url_for(bot_key)
            if settings.effective_telegram_mode == "webhook" and secret_tok and webhook_url:
                await tg_app.bot.set_webhook(
                    url=webhook_url,
                    secret_token=secret_tok,
                    drop_pending_updates=True,
                )
                logger.info("Configured webhook for bot '%s' -> %s", bot_key, webhook_url)
        except Exception as exc:
            logger.warning("Failed initializing Telegram bot '%s': %s", bot_key, redact_secrets(str(exc)))

    # Warm up local Ollama only when explicitly enabled (never in groq_only mode)
    if cloud_ai_router.mode == "ollama_only" or (cloud_ai_router.mode == "groq_first" and not cloud_ai_router.has_keys):
        bg_tasks.append(asyncio.create_task(ai_engine.warmup()))
    else:
        logger.info(
            "Groq Cloud active (mode=%s, keys=%d, tier1=%s, tier2=%s; local Ollama skipped)",
            cloud_ai_router.mode,
            cloud_ai_router.key_count,
            cloud_ai_router.primary_model,
            cloud_ai_router.fast_model,
        )

    # Start subscription expiry reminders (24h warning) & auto-downgrade loop
    from app.services.scheduler_service import subscription_scheduler_loop
    bg_tasks.append(asyncio.create_task(subscription_scheduler_loop(app.state, interval_seconds=900)))

    yield

    for task in bg_tasks:
        if not task.done():
            task.cancel()
    for bot_key, tg_app in reversed(started_apps):
        try:
            await tg_app.stop()
            await tg_app.shutdown()
        except Exception as exc:
            logger.warning("Error shutting down Telegram bot '%s': %s", bot_key, redact_secrets(str(exc)))


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        docs_url="/api/docs" if settings.app_debug else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    if settings.allowed_hosts_list and "*" not in settings.allowed_hosts_list:
        allowed = list(dict.fromkeys([*settings.allowed_hosts_list, "127.0.0.1", "localhost", "testserver"]))
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response

    app.include_router(api_router)
    app.include_router(admin_router)

    base_dir = Path(__file__).resolve().parent
    app.mount("/static", StaticFiles(directory=str(base_dir / "static")), name="static")
    uploads_dir = Path(settings.upload_dir).resolve()
    uploads_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=str(uploads_dir)), name="uploads")

    templates = Jinja2Templates(directory=str(base_dir / "templates"))

    @app.get("/", response_class=HTMLResponse)
    async def dashboard_index(request: Request):
        return templates.TemplateResponse(request, "dashboard.html", {"app_name": settings.app_name})

    return app


app = create_app()
