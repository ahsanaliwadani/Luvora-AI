# Luvora AI

Self-hosted, multi-character Telegram AI companion platform engineered for low-resource ARM64 Linux servers (**Oracle Cloud Ubuntu 24.04, 1 OCPU, 6 GB RAM**) with **no paid external AI API required**.

## Architecture Highlights

- **Backend**: Python 3.12+, FastAPI, SQLAlchemy 2.0, Alembic migrations, Pydantic v2.
- **Database**: SQLite in WAL mode (PostgreSQL-ready schema with foreign keys, UTC timestamps, and indexes).
- **Local AI Engine**: Ollama (`qwen2.5:3b-instruct-q4_K_M` primary, `qwen2.5:1.5b-instruct-q4_K_M` fallback), bounded concurrency queue (`OLLAMA_CONCURRENCY_LIMIT=1`), timeout/retry, CPU/RAM monitoring, and honest error reporting when inference fails.
- **Telegram Bot**: Official Telegram Bot API (`python-telegram-bot` v21.9) supporting **webhook mode** (HTTPS) and **polling mode** (local / no domain) with all 14 required commands.
- **Multi-Character System**: Isolated prompts and conversation histories for **Mia**, **Alex**, **Sophia**, **Ryan**, and **Luna** — plus unlimited admin-defined characters.
- **Languages**: English, Urdu (Nastaliq script), and Roman Urdu with automatic detection.
- **Admin Console**: Standalone dark purple/blue HTML/CSS/JS dashboard served directly by FastAPI (zero Node.js overhead on the VPS).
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

# 3. Optional: re-sync all 14 Telegram commands & menu button anytime
python3 scripts/bootstrap_bot.py

# 4. Optional: issue HTTPS certificate if you configured a domain
sudo certbot --nginx -d bot.yourdomain.com
```

## Hardware Budget (1 OCPU / 6 GB RAM)

| Component | Expected RAM | Notes |
| :--- | :--- | :--- |
| Ubuntu 24.04 + systemd + Nginx | ~450 MB | Baseline OS overhead |
| Luvora AI FastAPI + SQLite + Bot | ~200–350 MB | Single worker (`--workers 1`) |
| Ollama (`qwen2.5:3b-instruct-q4_K_M`) | ~2.5–2.9 GB | `num_ctx=2048`, `OLLAMA_NUM_PARALLEL=1` |
| Fallback (`qwen2.5:1.5b-instruct-q4_K_M`) | ~1.4–1.8 GB | Automatically used on RAM pressure or missing primary |
| Free Headroom | ~1.5–2.3 GB | Prevents OOM kills |

**Honest limitations**: On a 1-OCPU ARM64 CPU without GPU acceleration, quantized 3B model generation typically runs at ~4–12 tokens/second (~10–35 seconds per reply). Requests queue serially (`queue_max_size=10`). The platform never claims unlimited capacity or simulates replies when Ollama is unreachable.

## Required Environment Variables

See `.env.example` for the complete list. Key values:

- `SECRET_KEY`: Random 64-char hex string (`openssl rand -hex 32`)
- `WEBHOOK_SECRET_TOKEN`: Random secret validated on `X-Telegram-Bot-Api-Secret-Token`
- `TELEGRAM_BOT_TOKEN`: Token from `@BotFather`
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
