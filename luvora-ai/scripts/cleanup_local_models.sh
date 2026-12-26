#!/usr/bin/env bash
# Luvora AI — Clean Up Local Ollama Models, Stop Ollama Service & Prune Docker
# Usage: sudo bash scripts/cleanup_local_models.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${APP_DIR}/.env"
DB_FILE="${APP_DIR}/data/luvora.db"

echo "=== [1/5] Before Cleanup: RAM & Disk ==="
free -h || true
df -h / || true

echo "=== [2/5] Removing all local Ollama models ==="
if command -v ollama >/dev/null 2>&1; then
  # Ensure ollama daemon briefly answers if already running so `ollama rm` can unregister manifests
  if systemctl is-active --quiet ollama 2>/dev/null; then
    mapfile -t INSTALLED_MODELS < <(ollama list 2>/dev/null | awk 'NR>1 && $1 != "" {print $1}')
    for m in "${INSTALLED_MODELS[@]}"; do
      echo "  Removing model: ${m}"
      ollama rm "${m}" || true
    done
    # Also explicitly clean common Luvora tags in case of alias remnants
    for tag in qwen2.5:3b-instruct-q4_K_M qwen2.5:1.5b-instruct-q4_K_M qwen2.5:0.5b-instruct-q4_K_M alina-model:latest alina-model ryan-model:latest ryan-model; do
      ollama rm "${tag}" 2>/dev/null || true
    done
  else
    echo "  Ollama service is not running; removing stored model files directly below."
  fi
else
  echo "  Ollama binary not installed — skipping ollama rm."
fi

echo "=== [3/5] Stopping & disabling Ollama systemd service ==="
if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files 2>/dev/null | grep -q '^ollama\.service'; then
  systemctl stop ollama || true
  systemctl disable ollama || true
  systemctl mask ollama >/dev/null 2>&1 || true
  echo "  Ollama service stopped, disabled, and masked."
else
  pkill -f "ollama serve" 2>/dev/null || true
  echo "  No ollama.service unit found (stopped any stray ollama process)."
fi

# Delete residual model blobs/manifests to reclaim full disk space
for model_dir in /usr/share/ollama/.ollama/models /root/.ollama/models /home/*/.ollama/models; do
  if [ -d "${model_dir}" ]; then
    echo "  Clearing ${model_dir}"
    rm -rf "${model_dir}/blobs" "${model_dir}/manifests" || true
  fi
done

echo "=== [4/5] Pruning unused Docker images, containers & build cache ==="
if command -v docker >/dev/null 2>&1; then
  docker system prune -af || true
else
  echo "  Docker not installed — skipping docker prune."
fi

echo "=== [5/5] Locking Luvora AI to Groq Cloud Only mode ==="
if [ -f "${ENV_FILE}" ]; then
  if grep -q '^AI_PROVIDER_MODE=' "${ENV_FILE}"; then
    sed -i 's/^AI_PROVIDER_MODE=.*/AI_PROVIDER_MODE="groq_only"/' "${ENV_FILE}"
  else
    printf '\nAI_PROVIDER_MODE="groq_only"\n' >> "${ENV_FILE}"
  fi
  echo "  Updated ${ENV_FILE}: AI_PROVIDER_MODE=\"groq_only\""
fi

if [ -f "${DB_FILE}" ] && command -v python3 >/dev/null 2>&1; then
  python3 - "${DB_FILE}" <<'PY'
import json, sqlite3, sys
db_path = sys.argv[1]
conn = sqlite3.connect(db_path)
try:
    cur = conn.cursor()
    row = cur.execute("SELECT value_json FROM system_settings WHERE key = 'groq_cloud'").fetchone()
    if row and row[0]:
        data = json.loads(row[0])
        if isinstance(data, dict):
            data["mode"] = "groq_only"
            cur.execute("UPDATE system_settings SET value_json = ? WHERE key = 'groq_cloud'", (json.dumps(data),))
            conn.commit()
            print("  Updated SQLite system_settings('groq_cloud').mode -> groq_only")
    else:
        print("  No existing groq_cloud row in SQLite (will default to groq_only from config/.env).")
except Exception as exc:
    print(f"  Skipped SQLite mode update: {exc}")
finally:
    conn.close()
PY
fi

echo "=== Cleanup Complete! After Cleanup: RAM & Disk ==="
free -h || true
df -h / || true
echo "Next: restart Luvora AI (sudo pm2 restart all --update-env / systemctl restart luvora-ai)."
