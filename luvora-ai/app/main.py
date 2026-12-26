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
from app.security.sanitize import SecretRedactingFilter
from app.services.character_service import seed_default_characters
from app.services.usage_service import seed_default_plans
from app.telegram.bot import build_telegram_application, register_bot_commands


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

    # Initialize schema & idempotent defaults
    init_db()
    with session_scope() as db:
        seed_default_plans(db)
        seed_default_characters(db)
        ensure_initial_admin(db)

    # Initialize Telegram bot application if token is present
    tg_app = build_telegram_application()
    app.state.telegram_app = tg_app
    if tg_app is not None:
        await tg_app.initialize()
        await tg_app.start()
        await register_bot_commands(tg_app)
        if settings.effective_telegram_mode == "webhook" and settings.webhook_secret_token:
            await tg_app.bot.set_webhook(
                url=settings.webhook_full_url,
                secret_token=settings.webhook_secret_token,
                drop_pending_updates=True,
            )

    # Warm up the active local AI model in the background so boot stays instant
    import asyncio
    from app.services.ai_engine import ai_engine

    warmup_task = asyncio.create_task(ai_engine.warmup())

    yield

    if not warmup_task.done():
        warmup_task.cancel()
    if tg_app is not None:
        await tg_app.stop()
        await tg_app.shutdown()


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
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts_list + ["testserver"])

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
