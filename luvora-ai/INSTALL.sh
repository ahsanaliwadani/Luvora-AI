#!/usr/bin/env bash
# Luvora AI — Idempotent Automated Installer for Ubuntu 24.04 ARM64 (1 OCPU, 6 GB RAM)
set -euo pipefail

APP_DIR="/opt/luvora-ai"
APP_USER="luvora"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== Luvora AI Automated Installer ==="

# 1. Detect architecture
ARCH="$(uname -m)"
echo "[1/14] Architecture: ${ARCH}"
if [[ "${ARCH}" != "aarch64" && "${ARCH}" != "arm64" ]]; then
  echo "WARNING: Target server is ARM64 (aarch64). Detected ${ARCH}. Continuing anyway."
fi

# 2. Detect RAM
TOTAL_RAM_MB="$(free -m | awk '/^Mem:/{print $2}')"
echo "[2/14] Total RAM: ${TOTAL_RAM_MB} MB"
if (( TOTAL_RAM_MB < 3500 )); then
  PRIMARY_MODEL="qwen2.5:1.5b-instruct-q4_K_M"
  FALLBACK_MODEL="llama3.2:1b-instruct-q4_K_M"
else
  PRIMARY_MODEL="qwen2.5:3b-instruct-q4_K_M"
  FALLBACK_MODEL="qwen2.5:1.5b-instruct-q4_K_M"
fi
echo "       Selected primary model: ${PRIMARY_MODEL}"
echo "       Selected fallback model: ${FALLBACK_MODEL}"

# 3. Detect disk space
FREE_DISK_GB="$(df -BG "${SCRIPT_DIR}" | awk 'NR==2{gsub("G","",$4); print $4}')"
echo "[3/14] Available disk space: ${FREE_DISK_GB} GB"
if (( FREE_DISK_GB < 10 )); then
  echo "ERROR: At least 10 GB free disk space is recommended for OS, venv, and quantized models."
  exit 1
fi

# 4. Check Ubuntu version
if [[ -f /etc/os-release ]]; then
  . /etc/os-release
  echo "[4/14] OS: ${PRETTY_NAME:-unknown}"
fi

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run this script with sudo: sudo ./INSTALL.sh"
  exit 1
fi

# 5. Install system dependencies
echo "[5/14] Installing required packages..."
apt-get update -qq
apt-get install -y --no-install-recommends \
  python3 python3-venv python3-pip sqlite3 curl ca-certificates openssl \
  nginx certbot python3-certbot-nginx logrotate ufw rsync

# 6. Create app user & directories safely
echo "[6/14] Configuring user '${APP_USER}' and directories..."
if ! id "${APP_USER}" >/dev/null 2>&1; then
  useradd --system --create-home --shell /bin/bash "${APP_USER}"
fi
mkdir -p "${APP_DIR}" "${APP_DIR}/data/uploads" "${APP_DIR}/data/logs" "${APP_DIR}/backups"

# Sync project files without deleting existing .env, data, or backups
if [[ "${SCRIPT_DIR}" != "${APP_DIR}" ]]; then
  rsync -a --exclude='.env' --exclude='data/' --exclude='backups/' --exclude='.venv/' "${SCRIPT_DIR}/" "${APP_DIR}/"
fi

# 7. Python virtual environment + pinned dependencies
echo "[7/14] Setting up Python virtual environment..."
if [[ ! -d "${APP_DIR}/.venv" ]]; then
  python3 -m venv "${APP_DIR}/.venv"
fi
"${APP_DIR}/.venv/bin/pip" install --upgrade pip -q
"${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/requirements.txt" -q

# 8. Install & configure Ollama bound strictly to localhost
echo "[8/14] Installing / verifying Ollama..."
if ! command -v ollama >/dev/null 2>&1; then
  curl -fsSL https://ollama.com/install.sh | sh
fi
mkdir -p /etc/systemd/system/ollama.service.d
cat >/etc/systemd/system/ollama.service.d/luvora-limits.conf <<'EOF'
[Service]
Environment="OLLAMA_HOST=127.0.0.1:11434"
Environment="OLLAMA_NUM_PARALLEL=1"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
Environment="OLLAMA_KEEP_ALIVE=10m"
EOF
systemctl daemon-reload
systemctl enable --now ollama

# 9. Pull primary & fallback quantized models
echo "[9/14] Pulling quantized models (this may take several minutes)..."
ollama pull "${PRIMARY_MODEL}" || echo "WARNING: Could not pull ${PRIMARY_MODEL}."
ollama pull "${FALLBACK_MODEL}" || echo "WARNING: Could not pull ${FALLBACK_MODEL}."

# 10. Backup existing .env before interactive creation
echo "[10/14] Configuring environment variables..."
ENV_FILE="${APP_DIR}/.env"
if [[ -f "${ENV_FILE}" ]]; then
  cp "${ENV_FILE}" "${APP_DIR}/backups/env.bak.$(date +%Y%m%d%H%M%S)"
  echo "       Existing .env backed up; keeping existing values."
else
  cp "${APP_DIR}/.env.example" "${ENV_FILE}"
  SECRET_KEY="$(openssl rand -hex 32)"
  WEBHOOK_SECRET="$(openssl rand -hex 24)"
  TG_TOKEN="${LUVORA_TG_TOKEN:-}"
  DOMAIN="${LUVORA_DOMAIN:-}"
  if [[ "${NON_INTERACTIVE:-0}" != "1" ]]; then
    if [[ -z "${TG_TOKEN}" ]]; then
      read -r -s -p "Telegram Bot Token (hidden, leave blank to configure later): " TG_TOKEN
      echo ""
    fi
    if [[ -z "${DOMAIN}" ]]; then
      read -r -p "Public HTTPS domain (e.g. bot.example.com, leave blank for polling mode): " DOMAIN
    fi
  fi

  # Strip accidental quotes/newlines before updating .env
  TG_TOKEN="$(printf '%s' "${TG_TOKEN}" | tr -d '\r\n"')"
  DOMAIN="$(printf '%s' "${DOMAIN}" | tr -d '\r\n"' | sed 's|^https\?://||' | sed 's|/.*$||')"

  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=\"${SECRET_KEY}\"|" "${ENV_FILE}"
  sed -i "s|^WEBHOOK_SECRET_TOKEN=.*|WEBHOOK_SECRET_TOKEN=\"${WEBHOOK_SECRET}\"|" "${ENV_FILE}"
  sed -i "s|^OLLAMA_PRIMARY_MODEL=.*|OLLAMA_PRIMARY_MODEL=\"${PRIMARY_MODEL}\"|" "${ENV_FILE}"
  sed -i "s|^OLLAMA_FALLBACK_MODEL=.*|OLLAMA_FALLBACK_MODEL=\"${FALLBACK_MODEL}\"|" "${ENV_FILE}"
  if [[ -n "${TG_TOKEN}" ]]; then
    python3 - "${ENV_FILE}" "${TG_TOKEN}" <<'PYEOF'
import sys, pathlib
p = pathlib.Path(sys.argv[1])
tok = sys.argv[2]
lines = p.read_text(encoding="utf-8").splitlines()
out = []
replaced = False
for line in lines:
    if line.startswith("TELEGRAM_BOT_TOKEN="):
        out.append(f'TELEGRAM_BOT_TOKEN="{tok}"')
        replaced = True
    else:
        out.append(line)
if not replaced:
    out.append(f'TELEGRAM_BOT_TOKEN="{tok}"')
p.write_text("\n".join(out) + "\n", encoding="utf-8")
PYEOF
  fi
  if [[ -n "${DOMAIN}" ]]; then
    sed -i "s|^PUBLIC_BASE_URL=.*|PUBLIC_BASE_URL=\"https://${DOMAIN}\"|" "${ENV_FILE}"
    sed -i "s|^TELEGRAM_MODE=.*|TELEGRAM_MODE=\"webhook\"|" "${ENV_FILE}"
    sed -i "s|^ALLOWED_HOSTS=.*|ALLOWED_HOSTS=\"127.0.0.1,localhost,${DOMAIN}\"|" "${ENV_FILE}"
  else
    sed -i "s|^TELEGRAM_MODE=.*|TELEGRAM_MODE=\"polling\"|" "${ENV_FILE}"
    sed -i "s|^ADMIN_COOKIE_SECURE=.*|ADMIN_COOKIE_SECURE=\"false\"|" "${ENV_FILE}"
  fi
fi
chmod 600 "${ENV_FILE}"
chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"

# 11. Initialize database & run migrations + seed
echo "[11/14] Running database migrations and seeding defaults..."
sudo -u "${APP_USER}" bash -c "cd ${APP_DIR} && .venv/bin/alembic upgrade head && .venv/bin/python scripts/seed.py"

# 12. Install systemd & logrotate units
echo "[12/14] Installing systemd services and log rotation..."
cp "${APP_DIR}/deploy/systemd/luvora-ai.service" /etc/systemd/system/luvora-ai.service
cp "${APP_DIR}/deploy/logrotate/luvora-ai" /etc/logrotate.d/luvora-ai
systemctl daemon-reload
systemctl enable --now luvora-ai

if grep -q 'TELEGRAM_MODE="polling"' "${ENV_FILE}"; then
  cp "${APP_DIR}/deploy/systemd/luvora-bot-polling.service" /etc/systemd/system/luvora-bot-polling.service
  systemctl daemon-reload
  systemctl enable --now luvora-bot-polling || true
fi

# 13. Configure Nginx if domain was provided
echo "[13/14] Checking Nginx reverse proxy..."
DOMAIN_VAL="$(grep '^PUBLIC_BASE_URL=' "${ENV_FILE}" | cut -d'"' -f2 | sed 's|^https://||')"
if [[ -n "${DOMAIN_VAL}" ]]; then
  sed "s/YOUR_DOMAIN/${DOMAIN_VAL}/g" "${APP_DIR}/deploy/nginx/luvora-ai.conf" > /etc/nginx/sites-available/luvora-ai
  ln -sf /etc/nginx/sites-available/luvora-ai /etc/nginx/sites-enabled/luvora-ai
  nginx -t && systemctl reload nginx || echo "WARNING: Run certbot --nginx -d ${DOMAIN_VAL} to issue TLS certificate."
fi

# Firewall safety: never expose Ollama 11434
ufw allow OpenSSH >/dev/null 2>&1 || true
ufw allow 'Nginx Full' >/dev/null 2>&1 || true
ufw deny 11434/tcp >/dev/null 2>&1 || true

# 14. Run health check
echo "[14/14] Running health check..."
sleep 2
chmod +x "${APP_DIR}/"*.sh
"${APP_DIR}/HEALTHCHECK.sh" || true

echo ""
echo "=== Installation complete ==="
echo "Next steps:"
echo "  1. Create your admin user: sudo -u luvora ${APP_DIR}/.venv/bin/python ${APP_DIR}/scripts/create_admin.py"
echo "  2. If using a domain, issue HTTPS cert: sudo certbot --nginx -d <your-domain>"
echo "  3. Verify deployment: sudo -u luvora ${APP_DIR}/.venv/bin/python ${APP_DIR}/scripts/verify_deploy.py"
