#!/usr/bin/env bash
# Luvora AI — Single-Folder Installer for Ubuntu 24.04 ARM64 (1 OCPU, 6 GB RAM)
# Keeps everything inside this cloned folder (NO /opt/luvora-ai copy, NO extra 'luvora' user).
# After install, run all scripts directly WITHOUT sudo:
#   .venv/bin/python scripts/create_admin.py
#   .venv/bin/python scripts/verify_deploy.py
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${SCRIPT_DIR}"
APP_USER="${SUDO_USER:-$(id -un)}"
APP_GROUP="$(id -gn "${APP_USER}")"

run_as_app_user() {
  if [[ "${EUID}" -eq 0 && "${APP_USER}" != "root" ]]; then
    sudo -u "${APP_USER}" "$@"
  else
    "$@"
  fi
}

echo "=== Luvora AI Single-Folder Installer ==="
echo "Install folder: ${APP_DIR}"
echo "Owner user:     ${APP_USER}:${APP_GROUP}"

# 1. Detect architecture
ARCH="$(uname -m)"
echo "[1/13] Architecture: ${ARCH}"
if [[ "${ARCH}" != "aarch64" && "${ARCH}" != "arm64" ]]; then
  echo "WARNING: Target server is ARM64 (aarch64). Detected ${ARCH}. Continuing anyway."
fi

# 2. Detect RAM
TOTAL_RAM_MB="$(free -m | awk '/^Mem:/{print $2}')"
echo "[2/13] Total RAM: ${TOTAL_RAM_MB} MB"
if (( TOTAL_RAM_MB < 3500 )); then
  PRIMARY_MODEL="qwen2.5:0.5b-instruct-q4_K_M"
  FALLBACK_MODEL="llama3.2:1b-instruct-q4_K_M"
else
  PRIMARY_MODEL="qwen2.5:1.5b-instruct-q4_K_M"
  FALLBACK_MODEL="qwen2.5:0.5b-instruct-q4_K_M"
fi
echo "       Selected primary model: ${PRIMARY_MODEL}"
echo "       Selected fallback model: ${FALLBACK_MODEL}"

# 3. Detect disk space
FREE_DISK_GB="$(df -BG "${APP_DIR}" | awk 'NR==2{gsub("G","",$4); print $4}')"
echo "[3/13] Available disk space: ${FREE_DISK_GB} GB"
if (( FREE_DISK_GB < 10 )); then
  echo "ERROR: At least 10 GB free disk space is recommended for OS, venv, and quantized models."
  exit 1
fi

# 4. Check Ubuntu version
if [[ -f /etc/os-release ]]; then
  . /etc/os-release
  echo "[4/13] OS: ${PRETTY_NAME:-unknown}"
fi

if [[ "${EUID}" -ne 0 ]]; then
  echo "NOTE: Running without sudo — system package, systemd, Ollama, and Nginx steps will be skipped if not already installed."
fi

# 5. Install system dependencies (only when running as root/sudo)
if [[ "${EUID}" -eq 0 ]]; then
  echo "[5/13] Installing required system packages..."
  apt-get update -qq
  apt-get install -y --no-install-recommends \
    python3 python3-venv python3-pip sqlite3 curl ca-certificates openssl \
    nginx certbot python3-certbot-nginx logrotate ufw
else
  echo "[5/13] Skipping apt-get (not running as root)."
fi

# 6. Create local data/log/backup folders right inside this folder
echo "[6/13] Preparing local folders inside ${APP_DIR}..."
mkdir -p "${APP_DIR}/data/uploads" "${APP_DIR}/data/logs" "${APP_DIR}/backups"

# 7. Python virtual environment + pinned dependencies (owned by APP_USER)
echo "[7/13] Setting up Python virtual environment (.venv)..."
if [[ ! -d "${APP_DIR}/.venv" ]]; then
  run_as_app_user python3 -m venv "${APP_DIR}/.venv"
fi
run_as_app_user "${APP_DIR}/.venv/bin/pip" install --upgrade pip -q
run_as_app_user "${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/requirements.txt" -q

# 8. Install & configure Ollama bound strictly to localhost (when root)
if [[ "${EUID}" -eq 0 ]]; then
  echo "[8/13] Installing / verifying Ollama..."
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
  if id ollama >/dev/null 2>&1; then
    mkdir -p /usr/share/ollama/.ollama
    chown -R ollama:ollama /usr/share/ollama
  fi
  systemctl daemon-reload
  systemctl enable ollama
  systemctl restart ollama
  echo "       Waiting for Ollama API on 127.0.0.1:11434..."
  OLLAMA_READY=0
  for _ in $(seq 1 30); do
    if curl -fsS --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
      OLLAMA_READY=1
      break
    fi
    sleep 1
  done
  if [[ "${OLLAMA_READY}" -eq 1 ]]; then
    echo "       Ollama API is ready."
  else
    echo "WARNING: Ollama did not respond within 30s; check 'sudo systemctl status ollama'."
  fi
else
  echo "[8/13] Skipping Ollama service setup (not running as root)."
fi

# 9. Pull primary & fallback quantized models
echo "[9/13] Pulling quantized models (this may take several minutes)..."
if command -v ollama >/dev/null 2>&1; then
  OLLAMA_HOST="http://127.0.0.1:11434" ollama pull "${PRIMARY_MODEL}" || echo "WARNING: Could not pull ${PRIMARY_MODEL}."
  OLLAMA_HOST="http://127.0.0.1:11434" ollama pull "${FALLBACK_MODEL}" || echo "WARNING: Could not pull ${FALLBACK_MODEL}."
else
  echo "WARNING: Ollama CLI not found yet; install it and run ollama pull manually."
fi

# 10. Configure .env right inside this folder (backup existing first)
echo "[10/13] Configuring ${APP_DIR}/.env..."
ENV_FILE="${APP_DIR}/.env"
if [[ -f "${ENV_FILE}" ]]; then
  cp "${ENV_FILE}" "${APP_DIR}/backups/env.bak.$(date +%Y%m%d%H%M%S)"
  echo "       Existing .env backed up; keeping existing values."
else
  cp "${APP_DIR}/.env.example" "${ENV_FILE}"
  SECRET_KEY="$(openssl rand -hex 32)"
  WEBHOOK_SECRET="$(openssl rand -hex 24)"
  ALINA_TOKEN="${LUVORA_ALINA_BOT_TOKEN:-}"
  RYAN_TOKEN="${LUVORA_RYAN_BOT_TOKEN:-}"
  TG_TOKEN="${LUVORA_TG_TOKEN:-}"
  DOMAIN="${LUVORA_DOMAIN:-}"

  if [[ "${NON_INTERACTIVE:-0}" != "1" ]]; then
    if [[ -z "${ALINA_TOKEN}" ]]; then
      read -r -s -p "Alina Telegram Bot Token (hidden, leave blank to configure later): " ALINA_TOKEN
      echo ""
    fi
    if [[ -z "${RYAN_TOKEN}" ]]; then
      read -r -s -p "Ryan Telegram Bot Token (hidden, leave blank to configure later): " RYAN_TOKEN
      echo ""
    fi
    if [[ -z "${DOMAIN}" ]]; then
      read -e -r -p "Public HTTPS domain (e.g. fx.ahsanali.bond, leave blank for polling mode): " DOMAIN
    fi
  fi

  ALINA_TOKEN="$(printf '%s' "${ALINA_TOKEN}" | tr -d '\r\n"')"
  RYAN_TOKEN="$(printf '%s' "${RYAN_TOKEN}" | tr -d '\r\n"')"
  TG_TOKEN="$(printf '%s' "${TG_TOKEN}" | tr -d '\r\n"')"
  # Strip ANSI escape codes, http(s):// prefix, paths, and whitespace safely
  DOMAIN="$(python3 - "${DOMAIN}" <<'PYEOF'
import re, sys
raw = sys.argv[1] if len(sys.argv) > 1 else ""
raw = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", raw)
raw = re.sub(r"^https?://", "", raw.strip(), flags=re.IGNORECASE)
raw = raw.split("/", 1)[0].split("?", 1)[0].strip()
raw = re.sub(r"[^A-Za-z0-9.\-]", "", raw)
print(raw.lower())
PYEOF
)"

  python3 - "${ENV_FILE}" "${SECRET_KEY}" "${WEBHOOK_SECRET}" "${PRIMARY_MODEL}" "${FALLBACK_MODEL}" "${ALINA_TOKEN}" "${RYAN_TOKEN}" "${TG_TOKEN}" "${DOMAIN}" <<'PYEOF'
import sys, pathlib

env_path = pathlib.Path(sys.argv[1])
secret_key, webhook_secret, primary, fallback, alina_token, ryan_token, tg_token, domain = sys.argv[2:10]

updates = {
    "SECRET_KEY": secret_key,
    "WEBHOOK_SECRET_TOKEN": webhook_secret,
    "OLLAMA_PRIMARY_MODEL": primary,
    "OLLAMA_FALLBACK_MODEL": fallback,
}
if alina_token:
    updates["ALINA_BOT_TOKEN"] = alina_token
if ryan_token:
    updates["RYAN_BOT_TOKEN"] = ryan_token
if tg_token:
    updates["TELEGRAM_BOT_TOKEN"] = tg_token
if domain:
    updates["PUBLIC_BASE_URL"] = f"https://{domain}"
    updates["TELEGRAM_MODE"] = "webhook"
    updates["ALLOWED_HOSTS"] = f"127.0.0.1,localhost,{domain}"
else:
    updates["TELEGRAM_MODE"] = "polling"
    updates["ADMIN_COOKIE_SECURE"] = "false"

lines = env_path.read_text(encoding="utf-8").splitlines()
seen = set()
out = []
for line in lines:
    if "=" in line and not line.lstrip().startswith("#"):
        k = line.split("=", 1)[0].strip()
        if k in updates:
            out.append(f'{k}="{updates[k]}"')
            seen.add(k)
            continue
    out.append(line)
for k, v in updates.items():
    if k not in seen:
        out.append(f'{k}="{v}"')
env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
PYEOF
fi
chmod 600 "${ENV_FILE}"

# Ensure all files in this folder stay owned by APP_USER (no sudo needed afterwards!)
if [[ "${EUID}" -eq 0 && "${APP_USER}" != "root" ]]; then
  chown -R "${APP_USER}:${APP_GROUP}" "${APP_DIR}"
fi

# 11. Initialize database & run migrations + seed
echo "[11/13] Running database migrations and seeding defaults..."
run_as_app_user bash -c "cd '${APP_DIR}' && PYTHONPATH='${APP_DIR}' .venv/bin/alembic upgrade head && PYTHONPATH='${APP_DIR}' .venv/bin/python scripts/seed.py"

# 12. Install systemd & logrotate units pointing directly to THIS folder
if [[ "${EUID}" -eq 0 ]]; then
  echo "[12/13] Installing systemd services and log rotation for ${APP_DIR}..."
  render_template() {
    python3 - "$1" "$2" "${APP_DIR}" "${APP_USER}" "${APP_GROUP}" <<'PYEOF'
import sys, pathlib
src, dst, app_dir, app_user, app_group = sys.argv[1:6]
text = pathlib.Path(src).read_text(encoding="utf-8")
text = text.replace("__APP_DIR__", app_dir).replace("__APP_USER__", app_user).replace("__APP_GROUP__", app_group)
pathlib.Path(dst).write_text(text, encoding="utf-8")
PYEOF
  }

  render_template "${APP_DIR}/deploy/systemd/luvora-ai.service" /etc/systemd/system/luvora-ai.service
  render_template "${APP_DIR}/deploy/logrotate/luvora-ai" /etc/logrotate.d/luvora-ai
  systemctl daemon-reload
  systemctl enable --now luvora-ai

  if grep -q 'TELEGRAM_MODE="polling"' "${ENV_FILE}"; then
    render_template "${APP_DIR}/deploy/systemd/luvora-bot-polling.service" /etc/systemd/system/luvora-bot-polling.service
    systemctl daemon-reload
    systemctl enable --now luvora-bot-polling || true
  fi

  # Configure Nginx if domain was provided
  DOMAIN_VAL="$(grep '^PUBLIC_BASE_URL=' "${ENV_FILE}" | cut -d'"' -f2 | sed 's|^https://||')"
  if [[ -n "${DOMAIN_VAL}" ]]; then
    sed "s/YOUR_DOMAIN/${DOMAIN_VAL}/g" "${APP_DIR}/deploy/nginx/luvora-ai.conf" > /etc/nginx/sites-available/luvora-ai
    ln -sf /etc/nginx/sites-available/luvora-ai /etc/nginx/sites-enabled/luvora-ai
    nginx -t && systemctl reload nginx || echo "WARNING: Run sudo certbot --nginx -d ${DOMAIN_VAL} to issue TLS certificate."
  fi

  # Firewall safety: never expose Ollama 11434
  ufw allow OpenSSH >/dev/null 2>&1 || true
  ufw allow 'Nginx Full' >/dev/null 2>&1 || true
  ufw deny 11434/tcp >/dev/null 2>&1 || true
else
  echo "[12/13] Skipping systemd/Nginx setup (not running as root). Start manually with: .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1"
fi

# 13. Run health check
echo "[13/13] Running health check..."
sleep 2
chmod +x "${APP_DIR}/"*.sh
run_as_app_user "${APP_DIR}/HEALTHCHECK.sh" || true

echo ""
echo "=== Installation complete inside ${APP_DIR} ==="
echo "Everything lives inside THIS folder — no sudo needed for normal commands!"
echo "Next steps:"
echo "  1. Create your admin user:  .venv/bin/python scripts/create_admin.py"
echo "  2. If using a domain (SSL): sudo certbot --nginx -d <your-domain>"
echo "  3. Verify deployment:       .venv/bin/python scripts/verify_deploy.py"
echo "  4. Sync Telegram commands:  python3 scripts/bootstrap_bot.py"
