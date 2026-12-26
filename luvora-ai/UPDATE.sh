#!/usr/bin/env bash
# Luvora AI — Safe Update Script (creates backup before pulling & migrating)
set -euo pipefail

APP_DIR="/opt/luvora-ai"
APP_USER="luvora"

echo "=== Luvora AI Update ==="
if [[ -x "${APP_DIR}/BACKUP.sh" ]]; then
  "${APP_DIR}/BACKUP.sh"
fi

if [[ -d "${APP_DIR}/.git" ]]; then
  git -C "${APP_DIR}" pull --ff-only origin main
fi

sudo -u "${APP_USER}" "${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/requirements.txt" -q
sudo -u "${APP_USER}" bash -c "cd ${APP_DIR} && .venv/bin/alembic upgrade head && .venv/bin/python scripts/seed.py"

systemctl restart luvora-ai
if systemctl is-enabled --quiet luvora-bot-polling 2>/dev/null; then
  systemctl restart luvora-bot-polling
fi

sleep 2
"${APP_DIR}/HEALTHCHECK.sh"
echo "Update complete."
