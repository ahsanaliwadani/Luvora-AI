#!/usr/bin/env bash
# Luvora AI — Safe SQLite Online Backup (secrets excluded by default)
set -euo pipefail

APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
DB_PATH="${APP_DIR}/data/luvora.db"
BACKUP_DIR="${APP_DIR}/backups"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
ARCHIVE="${BACKUP_DIR}/luvora-backup-${TIMESTAMP}.tar.gz"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

mkdir -p "${BACKUP_DIR}"

if [[ -f "${DB_PATH}" ]]; then
  if command -v sqlite3 >/dev/null 2>&1; then
    sqlite3 "${DB_PATH}" ".backup '${TMP_DIR}/luvora.db'"
  else
    python3 -c "import sqlite3; src=sqlite3.connect('${DB_PATH}'); dst=sqlite3.connect('${TMP_DIR}/luvora.db'); src.backup(dst); dst.close(); src.close()"
  fi
else
  echo "WARNING: Database ${DB_PATH} not found; backing up metadata only."
fi

if [[ -d "${APP_DIR}/data/uploads" ]]; then
  cp -r "${APP_DIR}/data/uploads" "${TMP_DIR}/uploads"
fi

# Note: .env secrets are intentionally EXCLUDED from portable backups.
# Record only non-secret example/schema metadata.
cp "${APP_DIR}/.env.example" "${TMP_DIR}/env.example"

tar -czf "${ARCHIVE}" -C "${TMP_DIR}" .
chmod 600 "${ARCHIVE}"

# Prune expired backups and old temp files
find "${BACKUP_DIR}" -name 'luvora-backup-*.tar.gz' -type f -mtime "+${RETENTION_DAYS}" -delete
find "${APP_DIR}/data/logs" -name '*.tmp' -type f -mtime +3 -delete 2>/dev/null || true

echo "Backup created: ${ARCHIVE}"
