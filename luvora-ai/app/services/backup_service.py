"""In-app SQLite online backup management with SHA-256 checksums and retention pruning."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.config import get_settings


def _sqlite_path() -> Path | None:
    url = get_settings().sync_database_url
    if not url.startswith("sqlite") or ":memory:" in url:
        return None
    raw = url.split("///", 1)[-1]
    return Path(raw).resolve()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def list_backups() -> list[dict[str, Any]]:
    backup_dir = Path(get_settings().backup_dir).resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []
    for file in sorted(backup_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not file.is_file():
            continue
        if not (file.name.endswith(".db") or file.name.endswith(".tar.gz")):
            continue
        stat = file.stat()
        items.append(
            {
                "name": file.name,
                "size_bytes": stat.st_size,
                "created_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                "sha256": _sha256_file(file),
            }
        )
    return items


def create_sqlite_backup() -> dict[str, Any]:
    """Create an online consistent SQLite snapshot using stdlib sqlite3 backup API."""
    src_path = _sqlite_path()
    if not src_path or not src_path.exists():
        raise FileNotFoundError("SQLite database file not found.")

    settings = get_settings()
    backup_dir = Path(settings.backup_dir).resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = (backup_dir / f"luvora-snapshot-{timestamp}.db").resolve()
    if not str(dest).startswith(str(backup_dir) + "/"):
        raise ValueError("Unsafe backup path.")

    src = sqlite3.connect(str(src_path))
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    # Retention cleanup
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.backup_retention_days)
    for item in backup_dir.glob("luvora-snapshot-*.db"):
        mtime = datetime.fromtimestamp(item.stat().st_mtime, tz=timezone.utc)
        if mtime < cutoff:
            item.unlink(missing_ok=True)

    stat = dest.stat()
    return {
        "name": dest.name,
        "size_bytes": stat.st_size,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "sha256": _sha256_file(dest),
    }
