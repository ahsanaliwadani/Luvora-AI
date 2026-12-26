"""Pytest fixtures providing an isolated SQLite database for Luvora AI tests."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pytest
from fastapi.testclient import TestClient

# Configure isolated testing environment before importing app modules
_TMP_DIR = tempfile.mkdtemp(prefix="luvora-test-")
os.environ["APP_ENV"] = "testing"
os.environ["SECRET_KEY"] = "test-secret-key-for-unit-tests-only-1234567890"
os.environ["WEBHOOK_SECRET_TOKEN"] = "test-webhook-secret-token"
os.environ["SYNC_DATABASE_URL"] = f"sqlite:///{_TMP_DIR}/test.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TMP_DIR}/test.db"
os.environ["ALINA_BOT_TOKEN"] = ""
os.environ["RYAN_BOT_TOKEN"] = ""
os.environ["SUPPORT_BOT_TOKEN"] = ""
os.environ["TELEGRAM_BOT_TOKEN"] = ""
os.environ["ADMIN_COOKIE_SECURE"] = "false"
os.environ["UPLOAD_DIR"] = f"{_TMP_DIR}/uploads"
os.environ["BACKUP_DIR"] = f"{_TMP_DIR}/backups"
os.environ["LOG_DIR"] = f"{_TMP_DIR}/logs"

from app.database import Base, SessionLocal, engine
from app.main import app
from app.services.character_service import seed_default_characters
from app.services.usage_service import seed_default_plans


@pytest.fixture()
def db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    seed_default_plans(session)
    seed_default_characters(session)
    session.commit()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def tmp_backup_dir() -> Path:
    path = Path(_TMP_DIR) / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path
