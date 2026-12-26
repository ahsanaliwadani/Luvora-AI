# Luvora AI

Self-hosted, multi-character Telegram AI companion platform engineered for low-resource ARM64 Linux servers (**Oracle Cloud Ubuntu 24.04, 1 OCPU, 6 GB RAM**) with **no paid external AI API required**.

## Architecture Highlights

- **Backend**: Python 3.12+, FastAPI, SQLAlchemy 2.0, Alembic migrations, Pydantic v2.
- **Database**: SQLite in WAL mode (PostgreSQL-ready schema with foreign keys, UTC timestamps, and indexes).
- **Local AI Engine**: Ollama multi-model runtime (`qwen2.5:0.5b`, `llama3.2:1b`, `smollm2:1.7b`, `qwen2.5:1.5b`, `gemma2:2b`, `llama3.2:3b`, `qwen2.5:3b`) with an in-dashboard **Self-Hosted Model Deployer**, speed presets, bounded concurrency (`OLLAMA_CONCURRENCY_LIMIT=1`), timeout/retry, CPU/RAM monitoring, and honest error reporting when inference fails.
- **Telegram Bots (Dual Independent Bots — Alina & Ryan)**: Official Telegram Bot API (`python-telegram-bot` v21.9) running **Alina** (female AI companion) and **Ryan** (male AI companion) simultaneously in either **webhook mode** (`/api/telegram/webhook/alina` & `/api/telegram/webhook/ryan`) or **polling mode**, with per-bot isolated memory namespaces (`alina:{user_id}:memory` & `ryan:{user_id}:memory`), cross-bot awareness (without sharing private user chats), duplicate webhook update deduplication, and `/vibe` / `/story` controls.
- **Multi-Character & Relationship Engine**: Isolated prompts, studio portraits, backstories, affection styles, live **Affection Meter (`0–100`)**, dynamic emotional moods, and conversation histories for **Alina**, **Ryan**, and all starter companions — Female (**Alina**, **Mia**, **Sophia**, **Luna**, **Emma**) and Male (**Alex**, **Ryan**, **Ethan**, **Daniel**) — plus unlimited admin-defined characters with custom few-shot examples.
- **Conversation & Anti-Repetition Engine**: Context-aware length adaptation, language-matched 1-shot voice anchors, automatic repetition detection with varied retry, strict assistant-cliché stripping, and honest-AI & PG-13 safety guardrails.
- **Languages**: English, Urdu (Nastaliq script), and Roman Urdu with automatic detection and inline admin preference controls.
- **Admin Console**: Standalone luxury dark HTML/CSS/JS dashboard served directly by FastAPI (zero Node.js overhead) featuring a dedicated **Telegram Bots (Alina & Ryan)** management tab (live Telegram connection checks, per-bot user/message stats, independent bot config & model overrides), **All / Female / Male** filters, one-click Ollama model pulling & activation, **Character Voice Comparison Lab**, **Prompt Preview**, **Bond & Story** editor, and CSV exports.
- **Future-ready**: Schema includes `whatsapp_accounts` for future WhatsApp linking without rebuilding the AI engine.

## Quick Start (Single Folder — No `/opt`, No Extra User)

Everything stays inside the cloned `luvora-ai` folder owned by your normal Linux user, so you do **not** need `sudo` for daily scripts, admin creation, verification, or backups:

```bash
git clone https://github.com/ahsanaliwadani/Luvora-AI.git
cd Luvora-AI/luvora-ai
chmod +x *.sh
sudo ./ONE_CLICK_SETUP.sh
```

*(Note: `sudo` is only needed once if you want `INSTALL.sh` to install apt packages, Ollama, systemd, Nginx, and firewall rules. If those are already installed, run `./ONE_CLICK_SETUP.sh` without `sudo`.)*

After setup (run directly with **no `sudo`**):

```bash
# 1. Create your administrator account securely
.venv/bin/python scripts/create_admin.py

# 2. Verify database, config, and Ollama connectivity
.venv/bin/python scripts/verify_deploy.py

# 3. Sync Telegram commands, descriptions & webhooks for both Alina and Ryan
python3 scripts/bootstrap_bot.py

# 4. Optional: issue HTTPS certificate if you configured a domain
sudo certbot --nginx -d bot.yourdomain.com
```

## Hardware Budget (1 OCPU / 6 GB RAM)

| Component | Expected RAM | Notes |
| :--- | :--- | :--- |
| Ubuntu 24.04 + systemd + Nginx | ~450 MB | Baseline OS overhead |
| Luvora AI FastAPI + SQLite + Bots | ~220–360 MB | Single worker (`--workers 1`), dual bots share one process |
| Ollama (`qwen2.5:1.5b-instruct-q4_K_M`) | ~1.2–1.6 GB | `num_ctx=768`, `OLLAMA_NUM_PARALLEL=1` |
| Fallback (`qwen2.5:0.5b-instruct-q4_K_M`) | ~0.5–0.7 GB | Automatically used on RAM pressure or missing primary |
| Free Headroom | ~3.0+ GB | Prevents OOM kills |

**Honest limitations**: On a 1-OCPU ARM64 CPU without GPU acceleration, quantized small model generation typically runs at ~4–14 tokens/second. Requests queue serially (`queue_max_size=10`). The platform never claims unlimited capacity or simulates replies when Ollama is unreachable.

## Required Environment Variables

See `.env.example` for the complete list. Key values:

- `SECRET_KEY`: Random 64-char hex string (`openssl rand -hex 32`)
- `WEBHOOK_SECRET_TOKEN`: Random secret validated on `X-Telegram-Bot-Api-Secret-Token`
- `ALINA_BOT_TOKEN` / `ALINA_BOT_USERNAME` / `ALINA_WEBHOOK_PATH=/api/telegram/webhook/alina`: Bot 1 (Alina) credentials from `@BotFather`
- `RYAN_BOT_TOKEN` / `RYAN_BOT_USERNAME` / `RYAN_WEBHOOK_PATH=/api/telegram/webhook/ryan`: Bot 2 (Ryan) credentials from `@BotFather`
- `TELEGRAM_MODE`: `polling` (no domain needed) or `webhook` (requires `https://` `PUBLIC_BASE_URL`)
- `OLLAMA_HOST`: `http://127.0.0.1:11434` (never expose publicly)

## Maintenance Scripts

- `./UPDATE.sh` — Creates a backup, pulls updates, installs pinned deps, migrates DB, restarts services, runs health check.
- `./BACKUP.sh` — Online SQLite backup + uploads archive (excludes `.env` secrets), rotates backups older than 14 days.
- `./RESTORE.sh <archive>` — Snapshots current DB, restores archive cleanly, restarts service.
- `./HEALTHCHECK.sh` — Checks architecture, RAM, disk, API health, and Ollama health.

## Documentation

- [DEPLOYMENT.md](DEPLOYMENT.md) — Step-by-step VPS, BotFather, SSL, Docker, and GitHub push instructions.
- [SECURITY.md](SECURITY.md) — Security architecture, threat mitigations, and operator checklist.
