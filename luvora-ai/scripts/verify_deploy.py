"""Deployment verification script checking ARM64, RAM, database, Ollama, and config."""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import httpx
import psutil

from app.config import get_settings
from app.database import SessionLocal, check_database_health


def main() -> int:
    settings = get_settings()
    ok = True
    print("=== Luvora AI Deployment Verification ===")
    print(f"Python: {sys.version.split()[0]}")
    print(f"Architecture: {platform.machine()}")

    vm = psutil.virtual_memory()
    print(f"RAM: {vm.used // (1024**2)} MB used / {vm.total // (1024**2)} MB total ({vm.percent}%)")

    # Database check
    try:
        with SessionLocal() as db:
            db_ok = check_database_health(db)
        print(f"Database: {'OK' if db_ok else 'FAILED'}")
        ok = ok and db_ok
    except Exception as exc:
        print(f"Database: FAILED ({exc})")
        ok = False

    # Config sanity
    print(f"Alina bot token configured: {'YES' if bool(settings.alina_bot_token) else 'NO'}")
    print(f"Ryan bot token configured: {'YES' if bool(settings.ryan_bot_token) else 'NO'}")
    if settings.telegram_bot_token:
        print("Legacy TELEGRAM_BOT_TOKEN configured: YES")
    print(f"Telegram effective mode: {settings.effective_telegram_mode}")
    if settings.effective_telegram_mode == "webhook" and not settings.webhook_secret_token:
        print("ERROR: WEBHOOK_SECRET_TOKEN is required for webhook mode.")
        ok = False

    # Ollama localhost check
    try:
        resp = httpx.get(f"{settings.ollama_host}/api/tags", timeout=5.0)
        resp.raise_for_status()
        models = [m.get("name") for m in resp.json().get("models", [])]
        print(f"Ollama reachable: YES (installed models: {models})")
    except Exception as exc:
        print(f"Ollama reachable: NO ({exc})")
        ok = False

    # Security permissions check on .env if present
    if os.path.exists(".env"):
        mode = oct(os.stat(".env").st_mode & 0o777)
        print(f".env permissions: {mode}")

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
