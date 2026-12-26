"""Database engine, session factory, and SQLite pragmas (PostgreSQL-ready)."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""


def _is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


def _ensure_sqlite_parent_dir(url: str) -> None:
    if not _is_sqlite(url) or ":memory:" in url:
        return
    raw_path = url.split("///", 1)[-1]
    if raw_path:
        Path(raw_path).parent.mkdir(parents=True, exist_ok=True)


def create_sync_engine(database_url: str | None = None) -> Engine:
    settings = get_settings()
    url = database_url or settings.sync_database_url
    _ensure_sqlite_parent_dir(url)

    connect_args: dict[str, Any] = {}
    if _is_sqlite(url):
        connect_args["check_same_thread"] = False
        connect_args["timeout"] = 15

    engine = create_engine(
        url,
        future=True,
        pool_pre_ping=True,
        connect_args=connect_args,
    )

    if _is_sqlite(url):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA busy_timeout=10000;")
            cursor.execute("PRAGMA temp_store=MEMORY;")
            # ~16 MB page cache tuned for 6 GB ARM64 server budget
            cursor.execute("PRAGMA cache_size=-16000;")
            cursor.close()

    return engine


engine = create_sync_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """Transactional context manager for services, bot handlers, and scripts."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def check_database_health(db: Session) -> bool:
    result = db.execute(text("SELECT 1")).scalar()
    return result == 1


def init_db(target_engine: Engine | None = None) -> None:
    """Create tables if not present (production uses Alembic migrations)."""
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=target_engine or engine)
