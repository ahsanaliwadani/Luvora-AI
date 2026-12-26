#!/usr/bin/env bash
# Luvora AI — Complete 1-OCPU / 6GB RAM Ollama Optimization, Cleanup & 2GB Swap Script
# Safe to re-run (idempotent). Run on your VPS: sudo bash scripts/optimize_ollama.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${APP_DIR}/.env"
DB_FILE="${APP_DIR}/data/luvora.db"
OVERRIDE_DIR="/etc/systemd/system/ollama.service.d"
OVERRIDE_FILE="${OVERRIDE_DIR}/override.conf"

PRIMARY_MODEL="qwen2.5:1.5b-instruct-q4_K_M"
BACKUP_MODEL="qwen2.5:3b-instruct-q4_K_M"
UNUSED_MODELS=(
  "qwen2.5:0.5b-instruct-q4_K_M"
  "gemma2:2b-instruct-q4_K_M"
  "llama3.2:1b-instruct-q4_K_M"
  "smollm2:1.7b"
  "llama3.2:3b-instruct-q4_K_M"
)

SUDO=""
if [[ "${EUID}" -ne 0 ]]; then
  SUDO="sudo"
fi

echo "=== [1/8] Ensuring 2GB swap safety net (vm.swappiness=10) ==="
CURRENT_SWAP_MB="$(free -m | awk '/^Swap:/{print $2}')"
if [[ "${CURRENT_SWAP_MB:-0}" -eq 0 ]]; then
  if [[ ! -f /swapfile ]]; then
    if command -v fallocate >/dev/null 2>&1; then
      ${SUDO} fallocate -l 2G /swapfile
    else
      ${SUDO} dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none
    fi
    ${SUDO} chmod 600 /swapfile
    ${SUDO} mkswap /swapfile >/dev/null
  fi
  ${SUDO} swapon /swapfile || true
  if ! grep -q '^/swapfile ' /etc/fstab 2>/dev/null; then
    echo '/swapfile none swap sw 0 0' | ${SUDO} tee -a /etc/fstab >/dev/null
  fi
  echo "Created and enabled 2GB /swapfile."
else
  echo "Swap already active (${CURRENT_SWAP_MB} MB)."
fi
echo "vm.swappiness=10" | ${SUDO} tee /etc/sysctl.d/99-luvora-swap.conf >/dev/null
${SUDO} sysctl -q -w vm.swappiness=10 || true

echo "=== [2/8] Configuring Ollama systemd optimization for 1 OCPU + 6GB RAM ==="
${SUDO} mkdir -p "${OVERRIDE_DIR}"
${SUDO} tee "${OVERRIDE_FILE}" > /dev/null <<'EOF'
[Service]
Environment="OLLAMA_KEEP_ALIVE=-1"
Environment="OLLAMA_NUM_PARALLEL=1"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
Environment="OLLAMA_FLASH_ATTENTION=1"
Environment="OLLAMA_KV_CACHE_TYPE=q8_0"
Environment="OLLAMA_HOST=127.0.0.1:11434"
EOF
${SUDO} systemctl daemon-reload
${SUDO} systemctl restart ollama

echo "Waiting for Ollama API on http://127.0.0.1:11434..."
for _ in $(seq 1 20); do
  if curl -fsS --max-time 2 "http://127.0.0.1:11434/api/tags" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

echo "=== [3/8] Removing broken/unused models & pulling Qwen 2.5 3B + 1.5B ==="
for m in "${UNUSED_MODELS[@]}"; do
  ollama rm "${m}" >/dev/null 2>&1 || true
done
ollama pull "${PRIMARY_MODEL}"
ollama pull "${BACKUP_MODEL}"

echo "=== [4/8] Rebuilding clean anti-gibberish Modelfiles (alina-model & ryan-model) ==="
ollama create alina-model -f "${APP_DIR}/ollama/Modelfile.alina"
ollama create ryan-model -f "${APP_DIR}/ollama/Modelfile.ryan"

echo "=== [5/8] Locking .env settings (60s timeout, keep_alive=-1, num_ctx=768, max_tokens=55, temp=0.55) ==="
if [[ -f "${ENV_FILE}" ]]; then
  cp "${ENV_FILE}" "${ENV_FILE}.bak.$(date -u +%Y%m%dT%H%M%SZ)"
fi
python3 - "${ENV_FILE}" <<'PY'
import sys
from pathlib import Path

env_path = Path(sys.argv[1])
updates = {
    "OLLAMA_HOST": '"http://127.0.0.1:11434"',
    "OLLAMA_PRIMARY_MODEL": '"qwen2.5:1.5b-instruct-q4_K_M"',
    "OLLAMA_FALLBACK_MODEL": '"qwen2.5:3b-instruct-q4_K_M"',
    "OLLAMA_TIMEOUT_SECONDS": '"60"',
    "OLLAMA_KEEP_ALIVE": '"-1"',
    "OLLAMA_CONCURRENCY_LIMIT": '"1"',
    "OLLAMA_NUM_CTX": '"768"',
    "OLLAMA_NUM_THREADS": '"1"',
    "OLLAMA_MAX_TOKENS": '"55"',
    "OLLAMA_TEMPERATURE": '"0.55"',
    "OLLAMA_TOP_P": '"0.9"',
    "OLLAMA_RAM_WARN_PERCENT": '"90"',
}

lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
seen = set()
out = []
for line in lines:
    stripped = line.strip()
    if stripped and not stripped.startswith("#") and "=" in stripped:
        key = stripped.split("=", 1)[0].strip()
        if key in updates:
            out.append(f"{key}={updates[key]}")
            seen.add(key)
            continue
    out.append(line)

for key, val in updates.items():
    if key not in seen:
        out.append(f"{key}={val}")

env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
print("Updated .env keys:", ", ".join(sorted(updates.keys())))
PY

echo "=== [6/8] Locking SQLite system_settings('ai_runtime') to fast 1.5B (fallback 3B) ==="
if [[ -f "${DB_FILE}" ]]; then
  python3 - "${DB_FILE}" <<'PY'
import json, sqlite3, sys
from datetime import datetime, timezone

db_path = sys.argv[1]
conn = sqlite3.connect(db_path)
cur = conn.cursor()
cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='system_settings'")
if not cur.fetchone():
    print("system_settings table not found yet (will be seeded on first start).")
    conn.close()
    sys.exit(0)

payload = json.dumps({
    "primary_model": "qwen2.5:1.5b-instruct-q4_K_M",
    "fallback_model": "qwen2.5:3b-instruct-q4_K_M",
    "temperature": 0.55,
    "top_p": 0.9,
    "max_tokens": 55,
    "num_ctx": 768,
    "concurrency_limit": 1,
})
now = datetime.now(timezone.utc).isoformat()
cur.execute(
    """
    INSERT INTO system_settings (key, value_json, category, description, is_secret, updated_at)
    VALUES (?, ?, ?, ?, 0, ?)
    ON CONFLICT(key) DO UPDATE SET
        value_json = excluded.value_json,
        updated_at = excluded.updated_at
    """,
    ("ai_runtime", payload, "ai", "Runtime AI generation parameters (fast Qwen 2.5 1.5B primary, 3B fallback)", now),
)
conn.commit()
conn.close()
print("Locked ai_runtime in SQLite -> qwen2.5:1.5b-instruct-q4_K_M (fallback 3B, temp=0.55, top_p=0.9, max_tokens=55, ctx=768)")
PY
else
  echo "SQLite DB not found at ${DB_FILE} yet — .env defaults will apply automatically on first boot."
fi

echo "=== [7/8] Restarting Luvora AI services & WhatsApp bridge ==="
if command -v systemctl >/dev/null 2>&1 && systemctl is-enabled --quiet luvora-ai 2>/dev/null; then
  ${SUDO} systemctl restart luvora-ai
  if systemctl is-enabled --quiet luvora-bot-polling 2>/dev/null; then
    ${SUDO} systemctl restart luvora-bot-polling
  fi
fi
APP_USER="${SUDO_USER:-$(id -un)}"
if command -v pm2 >/dev/null 2>&1; then
  if pm2 describe luvora-whatsapp >/dev/null 2>&1; then
    pm2 restart luvora-whatsapp --update-env || true
  elif [[ "${EUID}" -eq 0 && "${APP_USER}" != "root" ]] && sudo -u "${APP_USER}" pm2 describe luvora-whatsapp >/dev/null 2>&1; then
    sudo -u "${APP_USER}" pm2 restart luvora-whatsapp --update-env || true
  elif [[ "${EUID}" -ne 0 ]] && sudo -n pm2 describe luvora-whatsapp >/dev/null 2>&1; then
    sudo pm2 restart luvora-whatsapp --update-env || true
  fi
fi

echo "=== [8/8] Pre-warming ${PRIMARY_MODEL} & verifying all 3 languages ==="
curl -sS --max-time 120 http://127.0.0.1:11434/api/chat -d '{
  "model": "qwen2.5:1.5b-instruct-q4_K_M",
  "stream": false,
  "keep_alive": -1,
  "options": {"num_predict": 1, "num_ctx": 768},
  "messages": [{"role": "user", "content": "hi"}]
}' >/dev/null

echo "--- Test 1: Roman Urdu SMS Slang (Alina) ---"
curl -sS --max-time 60 http://127.0.0.1:11434/api/chat -d '{
  "model": "alina-model:latest",
  "stream": false,
  "messages": [
    {"role": "system", "content": "Reply 100% in simple everyday Pakistani Roman Urdu (female grammar: kar rahi hoon, theek hoon). No poetry or metaphors. 1-2 short sentences."},
    {"role": "user", "content": "hru kasi ho jan, kkrh? thk hun bas bt kro"}
  ]
}' | python3 -c "import sys,json; r=json.load(sys.stdin); print('Alina (RU):', r.get('message',{}).get('content',''), '| eval_sec:', round(r.get('eval_duration',0)/1e9, 2))"

echo "--- Test 2: English (Ryan) ---"
curl -sS --max-time 60 http://127.0.0.1:11434/api/chat -d '{
  "model": "ryan-model:latest",
  "stream": false,
  "messages": [
    {"role": "system", "content": "Reply 100% in natural casual English. Do NOT use any Urdu or Roman Urdu words. 1-2 short sentences."},
    {"role": "user", "content": "Long day at work honestly, super tired rn"}
  ]
}' | python3 -c "import sys,json; r=json.load(sys.stdin); print('Ryan (EN):', r.get('message',{}).get('content',''), '| eval_sec:', round(r.get('eval_duration',0)/1e9, 2))"

echo "--- Test 3: Urdu Nastaliq (Alina) ---"
curl -sS --max-time 60 http://127.0.0.1:11434/api/chat -d '{
  "model": "alina-model:latest",
  "stream": false,
  "messages": [
    {"role": "system", "content": "Reply 100% in simple everyday Pakistani Urdu script (feminine verbs: کر رہی ہوں). No Hindi words or poetry. 1-2 short sentences."},
    {"role": "user", "content": "السلام علیکم، آج طبیعت کیسی ہے؟ کیا کر رہی ہو؟"}
  ]
}' | python3 -c "import sys,json; r=json.load(sys.stdin); print('Alina (UR):', r.get('message',{}).get('content',''), '| eval_sec:', round(r.get('eval_duration',0)/1e9, 2))"

echo "--- Installed Models, Loaded RAM & Swap ---"
ollama list
ollama ps
free -m
echo "=== Optimization Complete ==="
