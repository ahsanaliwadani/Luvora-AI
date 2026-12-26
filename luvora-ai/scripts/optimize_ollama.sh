#!/usr/bin/env bash
# Luvora AI — Complete 1-OCPU / 6GB RAM Ollama Optimization & Anti-Gibberish Setup Script
# Safe to re-run (idempotent). Run on your VPS: sudo bash scripts/optimize_ollama.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${APP_DIR}/.env"
DB_FILE="${APP_DIR}/data/luvora.db"
OVERRIDE_DIR="/etc/systemd/system/ollama.service.d"
OVERRIDE_FILE="${OVERRIDE_DIR}/override.conf"

PRIMARY_MODEL="qwen2.5:3b-instruct-q4_K_M"
BACKUP_MODEL="qwen2.5:1.5b-instruct-q4_K_M"
REMOVE_MODEL="qwen2.5:0.5b-instruct-q4_K_M"

SUDO=""
if [[ "${EUID}" -ne 0 ]]; then
  SUDO="sudo"
fi

echo "=== [1/7] Configuring Ollama systemd optimization for 1 OCPU + 6GB RAM ==="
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

echo "=== [2/7] Removing broken 0.5B model & pulling Qwen 2.5 3B + 1.5B ==="
ollama rm "${REMOVE_MODEL}" >/dev/null 2>&1 || true
ollama pull "${PRIMARY_MODEL}"
ollama pull "${BACKUP_MODEL}"

echo "=== [3/7] Building custom anti-gibberish Modelfiles (alina-model & ryan-model) ==="
ollama create alina-model -f "${APP_DIR}/ollama/Modelfile.alina"
ollama create ryan-model -f "${APP_DIR}/ollama/Modelfile.ryan"

echo "=== [4/7] Locking .env settings (60s timeout, keep_alive=-1, 3B/1.5B, temp=0.45) ==="
if [[ -f "${ENV_FILE}" ]]; then
  cp "${ENV_FILE}" "${ENV_FILE}.bak.$(date -u +%Y%m%dT%H%M%SZ)"
fi
python3 - "${ENV_FILE}" <<'PY'
import sys
from pathlib import Path

env_path = Path(sys.argv[1])
updates = {
    "OLLAMA_HOST": '"http://127.0.0.1:11434"',
    "OLLAMA_PRIMARY_MODEL": '"qwen2.5:3b-instruct-q4_K_M"',
    "OLLAMA_FALLBACK_MODEL": '"qwen2.5:1.5b-instruct-q4_K_M"',
    "OLLAMA_TIMEOUT_SECONDS": '"60"',
    "OLLAMA_KEEP_ALIVE": '"-1"',
    "OLLAMA_CONCURRENCY_LIMIT": '"1"',
    "OLLAMA_NUM_CTX": '"2048"',
    "OLLAMA_NUM_THREADS": '"1"',
    "OLLAMA_MAX_TOKENS": '"90"',
    "OLLAMA_TEMPERATURE": '"0.45"',
    "OLLAMA_TOP_P": '"0.85"',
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

echo "=== [5/7] Locking SQLite system_settings('ai_runtime') to 3B/1.5B ==="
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
    "primary_model": "qwen2.5:3b-instruct-q4_K_M",
    "fallback_model": "qwen2.5:1.5b-instruct-q4_K_M",
    "temperature": 0.45,
    "top_p": 0.85,
    "max_tokens": 90,
    "num_ctx": 2048,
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
    ("ai_runtime", payload, "ai", "Runtime AI generation parameters (locked to Qwen 2.5 3B/1.5B)", now),
)
conn.commit()
conn.close()
print("Locked ai_runtime in SQLite -> qwen2.5:3b-instruct-q4_K_M (fallback 1.5B)")
PY
else
  echo "SQLite DB not found at ${DB_FILE} yet — .env defaults will apply automatically on first boot."
fi

echo "=== [6/7] Restarting Luvora AI services ==="
if command -v systemctl >/dev/null 2>&1 && systemctl is-enabled --quiet luvora-ai 2>/dev/null; then
  ${SUDO} systemctl restart luvora-ai
  if systemctl is-enabled --quiet luvora-bot-polling 2>/dev/null; then
    ${SUDO} systemctl restart luvora-bot-polling
  fi
fi

echo "=== [7/7] Pre-warming ${PRIMARY_MODEL} & verifying 3 languages ==="
curl -sS --max-time 120 http://127.0.0.1:11434/api/chat -d '{
  "model": "qwen2.5:3b-instruct-q4_K_M",
  "stream": false,
  "keep_alive": -1,
  "options": {"num_predict": 1, "num_ctx": 2048},
  "messages": [{"role": "user", "content": "hi"}]
}' >/dev/null

echo "--- Test 1: Roman Urdu SMS Slang (Alina) ---"
curl -sS --max-time 60 http://127.0.0.1:11434/api/chat -d '{
  "model": "alina-model:latest",
  "stream": false,
  "messages": [{"role": "user", "content": "hru kasi ho jan, kkrh? thk hun bas bt kro"}]
}' | python3 -c "import sys,json; r=json.load(sys.stdin); print('Alina (RU):', r.get('message',{}).get('content',''), '| eval_sec:', round(r.get('eval_duration',0)/1e9, 2))"

echo "--- Test 2: English (Ryan) ---"
curl -sS --max-time 60 http://127.0.0.1:11434/api/chat -d '{
  "model": "ryan-model:latest",
  "stream": false,
  "messages": [{"role": "user", "content": "Long day at work honestly, super tired rn"}]
}' | python3 -c "import sys,json; r=json.load(sys.stdin); print('Ryan (EN):', r.get('message',{}).get('content',''), '| eval_sec:', round(r.get('eval_duration',0)/1e9, 2))"

echo "--- Test 3: Urdu Nastaliq (Alina) ---"
curl -sS --max-time 60 http://127.0.0.1:11434/api/chat -d '{
  "model": "alina-model:latest",
  "stream": false,
  "messages": [{"role": "user", "content": "السلام علیکم، آج طبیعت کیسی ہے؟ کیا کر رہی ہو؟"}]
}' | python3 -c "import sys,json; r=json.load(sys.stdin); print('Alina (UR):', r.get('message',{}).get('content',''), '| eval_sec:', round(r.get('eval_duration',0)/1e9, 2))"

echo "--- Installed Models & Loaded RAM ---"
ollama list
ollama ps
free -m
echo "=== Optimization Complete ==="
