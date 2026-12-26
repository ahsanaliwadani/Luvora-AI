#!/usr/bin/env bash
# Luvora AI — Safe Single-Folder Update Script (no /opt, no sudo needed for app tasks)
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_USER="${SUDO_USER:-$(id -un)}"

run_as_app_user() {
  if [[ "${EUID}" -eq 0 && "${APP_USER}" != "root" ]]; then
    sudo -u "${APP_USER}" "$@"
  else
    "$@"
  fi
}

echo "=== Luvora AI Update (${APP_DIR}) ==="
if [[ -f "${APP_DIR}/BACKUP.sh" ]]; then
  run_as_app_user bash "${APP_DIR}/BACKUP.sh"
fi

if [[ -d "${APP_DIR}/.git" ]]; then
  run_as_app_user git -C "${APP_DIR}" pull --ff-only origin main
fi

run_as_app_user "${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/requirements.txt" -q
run_as_app_user bash -c "cd '${APP_DIR}' && .venv/bin/alembic upgrade head && .venv/bin/python scripts/seed.py"

if command -v systemctl >/dev/null 2>&1 && (systemctl is-enabled --quiet luvora-ai 2>/dev/null || systemctl is-active --quiet luvora-ai 2>/dev/null); then
  if [[ "${EUID}" -eq 0 ]]; then
    systemctl restart luvora-ai
    if systemctl is-enabled --quiet luvora-bot-polling 2>/dev/null || systemctl is-active --quiet luvora-bot-polling 2>/dev/null; then
      systemctl restart luvora-bot-polling
    fi
  else
    sudo systemctl restart luvora-ai
    if systemctl is-enabled --quiet luvora-bot-polling 2>/dev/null || systemctl is-active --quiet luvora-bot-polling 2>/dev/null; then
      sudo systemctl restart luvora-bot-polling
    fi
  fi
fi

if command -v pm2 >/dev/null 2>&1; then
  if run_as_app_user pm2 list 2>/dev/null | grep -q "luvora-"; then
    run_as_app_user pm2 restart all --update-env || true
  fi
  if [[ "${EUID}" -eq 0 ]]; then
    pm2 restart all --update-env || true
  elif sudo -n pm2 list 2>/dev/null | grep -q "luvora-"; then
    sudo pm2 restart all --update-env || true
  fi
fi

echo "Waiting for API server on http://127.0.0.1:8000..."
READY=0
for i in $(seq 1 20); do
  if curl -fsS --max-time 2 "http://127.0.0.1:8000/api/health" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 1
done

if bash "${APP_DIR}/HEALTHCHECK.sh"; then
  echo "Update complete."
else
  echo "=== Recent luvora-ai logs ==="
  if [[ "${EUID}" -eq 0 ]]; then
    journalctl -u luvora-ai -n 30 --no-pager || true
  else
    sudo journalctl -u luvora-ai -n 30 --no-pager || true
  fi
  echo "Update finished with health check errors (see logs above)."
  exit 1
fi
