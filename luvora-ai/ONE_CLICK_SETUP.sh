#!/usr/bin/env bash
# Luvora AI — True One-Click Automated Setup (Single-Folder, No /opt)
# Usage:
#   ./ONE_CLICK_SETUP.sh                                        (local/no-sudo mode if system deps exist)
#   sudo ./ONE_CLICK_SETUP.sh                                   (full VPS setup in THIS folder)
#   sudo ./ONE_CLICK_SETUP.sh --token "123456:ABC..." --domain bot.example.com --yes
#   sudo ./ONE_CLICK_SETUP.sh --token "123456:ABC..." --yes     (polling mode, no domain needed)
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_USER="${SUDO_USER:-$(id -un)}"
TG_TOKEN=""
DOMAIN=""
AUTO_YES=0

run_as_app_user() {
  if [[ "${EUID}" -eq 0 && "${APP_USER}" != "root" ]]; then
    sudo -u "${APP_USER}" "$@"
  else
    "$@"
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --token)
      TG_TOKEN="${2:-}"
      shift 2
      ;;
    --domain)
      DOMAIN="${2:-}"
      shift 2
      ;;
    --yes|-y)
      AUTO_YES=1
      shift
      ;;
    --help|-h)
      echo "Usage: [sudo] ./ONE_CLICK_SETUP.sh [--token BOT_TOKEN] [--domain bot.example.com] [--yes]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

echo "========================================================"
echo "  Luvora AI — One-Click Setup (Single Folder)"
echo "  Folder: ${APP_DIR}"
echo "  User:   ${APP_USER}"
echo "========================================================"

export NON_INTERACTIVE="${AUTO_YES}"
export LUVORA_TG_TOKEN="${TG_TOKEN}"
export LUVORA_DOMAIN="${DOMAIN}"

chmod +x "${APP_DIR}/"*.sh
"${APP_DIR}/INSTALL.sh"

# Auto-register all 14 Telegram commands, profile description, menu button & webhook/polling
if [[ -f "${APP_DIR}/.env" ]] && grep -qE '^TELEGRAM_BOT_TOKEN=".+"' "${APP_DIR}/.env"; then
  echo ""
  echo "=== Running One-Click Telegram Bot Bootstrapper ==="
  run_as_app_user bash -c "cd '${APP_DIR}' && python3 scripts/bootstrap_bot.py"
else
  echo ""
  echo "NOTE: Set TELEGRAM_BOT_TOKEN in ${APP_DIR}/.env, then run (no sudo needed):"
  echo "  python3 scripts/bootstrap_bot.py"
fi

echo ""
echo "=== Running Final Verification ==="
run_as_app_user bash -c "cd '${APP_DIR}' && .venv/bin/python scripts/verify_deploy.py" || true

echo ""
echo "=== Luvora AI One-Click Setup Finished ==="
echo "No /opt folder and no extra user — run everything right here without sudo:"
echo "  .venv/bin/python scripts/create_admin.py"
echo "  .venv/bin/python scripts/verify_deploy.py"
echo "  ./BACKUP.sh"
echo "  ./HEALTHCHECK.sh"
