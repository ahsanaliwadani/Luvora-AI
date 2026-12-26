#!/usr/bin/env bash
# ==============================================================================
# Luvora AI — ARM64-Native Lightweight WhatsApp Bridge Setup (Baileys + PM2)
# Works natively on linux/arm64 (aarch64 Ubuntu) & x86_64 (~60-80MB RAM).
# Exposes WAHA-compatible API strictly on 127.0.0.1:3000 with persistent auth.
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BRIDGE_DIR="${APP_DIR}/whatsapp-bridge"
SESSION_DIR="${APP_DIR}/waha_sessions/baileys_auth"
PM2_NAME="luvora-whatsapp"
WAHA_PORT="3000"
WEBHOOK_URL="${WAHA_WEBHOOK_URL:-http://127.0.0.1:8000/api/webhooks/whatsapp}"
ENV_FILE="${APP_DIR}/.env"

echo "=== [1/4] Checking Node.js & PM2 on $(uname -m) ==="
if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo "Node.js/npm not found — installing Node.js 20 LTS..."
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl ca-certificates gnupg
  curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq nodejs
fi
echo "Node version: $(node -v) | npm version: $(npm -v)"

if ! command -v pm2 >/dev/null 2>&1; then
  echo "PM2 not found — installing globally..."
  npm install -g pm2 --silent
fi

# Clean up failed Docker container from earlier WAHA attempt if present
if command -v docker >/dev/null 2>&1 && docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx "luvora-waha"; then
  echo "Removing old luvora-waha Docker container..."
  docker rm -f luvora-waha >/dev/null 2>&1 || true
fi

echo "=== [2/4] Preparing persistent auth directory & .env secrets ==="
mkdir -p "${SESSION_DIR}"
touch "${ENV_FILE}"

get_env_val() {
  local key="$1"
  grep -E "^${key}=" "${ENV_FILE}" 2>/dev/null | tail -n1 | cut -d'=' -f2- | tr -d '"' | tr -d "'" || true
}

set_env_val() {
  local key="$1"
  local val="$2"
  if grep -qE "^${key}=" "${ENV_FILE}"; then
    sed -i "s|^${key}=.*|${key}=\"${val}\"|" "${ENV_FILE}"
  else
    printf '\n%s="%s"\n' "${key}" "${val}" >> "${ENV_FILE}"
  fi
}

WAHA_API_KEY="$(get_env_val WAHA_API_KEY)"
if [[ -z "${WAHA_API_KEY}" ]]; then
  WAHA_API_KEY="$(openssl rand -hex 24)"
  set_env_val "WAHA_API_KEY" "${WAHA_API_KEY}"
fi

WAHA_WEBHOOK_SECRET="$(get_env_val WAHA_WEBHOOK_SECRET)"
if [[ -z "${WAHA_WEBHOOK_SECRET}" ]]; then
  WAHA_WEBHOOK_SECRET="$(openssl rand -hex 24)"
  set_env_val "WAHA_WEBHOOK_SECRET" "${WAHA_WEBHOOK_SECRET}"
fi

set_env_val "WHATSAPP_ENABLED" "true"
set_env_val "WAHA_BASE_URL" "http://127.0.0.1:${WAHA_PORT}"
set_env_val "WAHA_SESSION" "default"

echo "=== [3/4] Installing Baileys dependencies & starting ${PM2_NAME} via PM2 ==="
(cd "${BRIDGE_DIR}" && npm install --omit=dev --no-audit --no-fund)

if pm2 describe "${PM2_NAME}" >/dev/null 2>&1; then
  WAHA_HOST="127.0.0.1" \
  WAHA_PORT="${WAHA_PORT}" \
  WAHA_SESSION="default" \
  WAHA_API_KEY="${WAHA_API_KEY}" \
  WAHA_WEBHOOK_SECRET="${WAHA_WEBHOOK_SECRET}" \
  WAHA_WEBHOOK_URL="${WEBHOOK_URL}" \
  AUTH_DIR="${SESSION_DIR}" \
  pm2 restart "${PM2_NAME}" --update-env
else
  WAHA_HOST="127.0.0.1" \
  WAHA_PORT="${WAHA_PORT}" \
  WAHA_SESSION="default" \
  WAHA_API_KEY="${WAHA_API_KEY}" \
  WAHA_WEBHOOK_SECRET="${WAHA_WEBHOOK_SECRET}" \
  WAHA_WEBHOOK_URL="${WEBHOOK_URL}" \
  AUTH_DIR="${SESSION_DIR}" \
  pm2 start "${BRIDGE_DIR}/index.js" --name "${PM2_NAME}" --max-memory-restart 180M --cwd "${BRIDGE_DIR}"
fi
pm2 save >/dev/null 2>&1 || true

echo "=== [4/4] Verifying WhatsApp Bridge on http://127.0.0.1:${WAHA_PORT}/api/sessions/default ==="
BRIDGE_JSON=""
for i in $(seq 1 15); do
  if BRIDGE_JSON="$(curl -fsS -H "X-Api-Key: ${WAHA_API_KEY}" "http://127.0.0.1:${WAHA_PORT}/api/sessions/default" 2>/dev/null)"; then
    echo "WhatsApp Bridge is healthy: ${BRIDGE_JSON}"
    break
  fi
  sleep 2
done

if [[ -z "${BRIDGE_JSON}" ]]; then
  echo "ERROR: WhatsApp Bridge did not respond on 127.0.0.1:${WAHA_PORT}. Check: pm2 logs ${PM2_NAME} --lines 30"
  exit 1
fi

echo ""
echo "Restarting luvora-ai so it picks up WHATSAPP_ENABLED & bridge keys..."
systemctl restart luvora-ai 2>/dev/null || true
echo "Done! Open Admin Panel -> Bots & Broadcast -> Scan QR Code to pair WhatsApp."
