#!/usr/bin/env bash
# Luvora AI — Safe Restore Script
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 /path/to/luvora-backup-TIMESTAMP.tar.gz"
  exit 1
fi

BACKUP_FILE="$1"
APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

if [[ ! -f "${BACKUP_FILE}" ]]; then
  echo "ERROR: Backup archive not found: ${BACKUP_FILE}"
  exit 1
fi

echo "Extracting ${BACKUP_FILE}..."
tar -xzf "${BACKUP_FILE}" -C "${TMP_DIR}"

if [[ ! -f "${TMP_DIR}/luvora.db" ]]; then
  echo "ERROR: Archive does not contain luvora.db"
  exit 1
fi

# Safety snapshot of current database before replacing
if [[ -f "${APP_DIR}/data/luvora.db" ]]; then
  mkdir -p "${APP_DIR}/backups"
  cp "${APP_DIR}/data/luvora.db" "${APP_DIR}/backups/pre-restore-$(date -u +%Y%m%dT%H%M%SZ).db"
fi

if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet luvora-ai 2>/dev/null; then
  systemctl stop luvora-ai
  RESTART_APP=1
else
  RESTART_APP=0
fi

mkdir -p "${APP_DIR}/data"
cp "${TMP_DIR}/luvora.db" "${APP_DIR}/data/luvora.db"
rm -f "${APP_DIR}/data/luvora.db-wal" "${APP_DIR}/data/luvora.db-shm"

if [[ -d "${TMP_DIR}/uploads" ]]; then
  mkdir -p "${APP_DIR}/data/uploads"
  cp -r "${TMP_DIR}/uploads/." "${APP_DIR}/data/uploads/"
fi

if [[ "${RESTART_APP}" -eq 1 ]]; then
  systemctl start luvora-ai
fi

echo "Restore completed successfully."
