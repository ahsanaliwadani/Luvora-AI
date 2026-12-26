#!/usr/bin/env bash
# ==============================================================================
# Luvora AI — Self-Hosted Free WhatsApp Setup (WAHA + NOWEB Engine, ~120MB RAM)
# Target: Ubuntu aarch64 / x86_64 VPS (1 OCPU, 6GB RAM)
# Binds strictly to 127.0.0.1:3000 with persistent sessions & local webhook.
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SESSION_DIR="${APP_DIR}/waha_sessions"
CONTAINER_NAME="luvora-waha"
WAHA_PORT="3000"
WEBHOOK_URL="${WAHA_WEBHOOK_URL:-http://127.0.0.1:8000/api/webhooks/whatsapp}"
ENV_FILE="${APP_DIR}/.env"

echo "=== [1/4] Checking Docker installation ==="
if ! command -v docker >/dev/null 2>&1; then
  echo "Docker not found — installing docker.io..."
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io curl
fi
systemctl enable --now docker

echo "=== [2/4] Preparing persistent session directory & secrets ==="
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

echo "=== [3/4] Pulling & starting devlikeapro/waha:latest (NOWEB) ==="
docker pull devlikeapro/waha:latest

if docker ps -a --format '{{.Names}}' | grep -qx "${CONTAINER_NAME}"; then
  echo "Recreating existing ${CONTAINER_NAME} container..."
  docker rm -f "${CONTAINER_NAME}" >/dev/null
fi

docker run -d \
  --name "${CONTAINER_NAME}" \
  --restart unless-stopped \
  --network host \
  --memory="512m" \
  -v "${SESSION_DIR}:/app/.sessions" \
  -e "WHATSAPP_DEFAULT_ENGINE=NOWEB" \
  -e "PORT=${WAHA_PORT}" \
  -e "WHATSAPP_API_HOSTNAME=127.0.0.1" \
  -e "WAHA_API_KEY=${WAHA_API_KEY}" \
  -e "WHATSAPP_HOOK_URL=${WEBHOOK_URL}" \
  -e "WHATSAPP_HOOK_EVENTS=message" \
  -e "WHATSAPP_HOOK_CUSTOM_HEADERS=X-WAHA-Secret:${WAHA_WEBHOOK_SECRET}" \
  -e "WHATSAPP_START_SESSION=default" \
  -e "WHATSAPP_PRINT_QR=false" \
  devlikeapro/waha:latest

echo "=== [4/4] Waiting for WAHA health check on 127.0.0.1:${WAHA_PORT} ==="
for i in $(seq 1 20); do
  if curl -fsS -H "X-Api-Key: ${WAHA_API_KEY}" "http://127.0.0.1:${WAHA_PORT}/api/sessions" >/dev/null 2>&1; then
    echo "WAHA is healthy and listening on 127.0.0.1:${WAHA_PORT}!"
    break
  fi
  sleep 2
done

echo ""
echo "WAHA container status:"
docker ps --filter "name=${CONTAINER_NAME}" --format "table {{.Names}}\t{{.Status}}\t{{.Image}}"
echo "Open Admin Panel -> Bots & Broadcast -> WhatsApp Control Card to scan your QR code!"
