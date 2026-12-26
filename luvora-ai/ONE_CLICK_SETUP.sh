#!/usr/bin/env bash
# Luvora AI — True One-Click Automated Setup for Ubuntu 24.04 ARM64 (1 OCPU, 6 GB RAM)
# Usage:
#   sudo ./ONE_CLICK_SETUP.sh
#   sudo ./ONE_CLICK_SETUP.sh --token "123456:ABC..." --domain bot.example.com --yes
#   sudo ./ONE_CLICK_SETUP.sh --token "123456:ABC..." --yes   (polling mode, no domain needed)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="/opt/luvora-ai"
TG_TOKEN=""
DOMAIN=""
AUTO_YES=0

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
      echo "Usage: sudo ./ONE_CLICK_SETUP.sh [--token BOT_TOKEN] [--domain bot.example.com] [--yes]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root: sudo ./ONE_CLICK_SETUP.sh" >&2
  exit 1
fi

echo "========================================================"
echo "  Luvora AI — One-Click Secure Server & Bot Bootstrap"
echo "========================================================"

# Export non-interactive flags cleanly for INSTALL.sh (never echoed to stdout)
export NON_INTERACTIVE="${AUTO_YES}"
export LUVORA_TG_TOKEN="${TG_TOKEN}"
export LUVORA_DOMAIN="${DOMAIN}"

chmod +x "${SCRIPT_DIR}/INSTALL.sh" "${SCRIPT_DIR}/HEALTHCHECK.sh" "${SCRIPT_DIR}/BACKUP.sh" "${SCRIPT_DIR}/RESTORE.sh" "${SCRIPT_DIR}/UPDATE.sh"
"${SCRIPT_DIR}/INSTALL.sh"

# Auto-register all 14 Telegram commands, profile description, menu button & webhook/polling
if [[ -f "${APP_DIR}/.env" ]] && grep -qE '^TELEGRAM_BOT_TOKEN=".+"' "${APP_DIR}/.env"; then
  echo ""
  echo "=== Running One-Click Telegram Bot Bootstrapper ==="
  sudo -u luvora bash -c "cd '${APP_DIR}' && python3 scripts/bootstrap_bot.py"
else
  echo ""
  echo "NOTE: Set TELEGRAM_BOT_TOKEN in ${APP_DIR}/.env, then run:"
  echo "  sudo -u luvora python3 ${APP_DIR}/scripts/bootstrap_bot.py"
fi

echo ""
echo "=== Running Final Verification ==="
sudo -u luvora bash -c "cd '${APP_DIR}' && .venv/bin/python scripts/verify_deploy.py" || true

echo ""
echo "=== Luvora AI One-Click Setup Finished ==="
echo "Next step (first time only): create your admin login:"
echo "  sudo -u luvora ${APP_DIR}/.venv/bin/python ${APP_DIR}/scripts/create_admin.py"
