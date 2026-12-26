# Luvora AI — Deployment Guide (Oracle Cloud Ubuntu 24.04 ARM64)

## 1. Create a Telegram Bot via BotFather

1. Open Telegram and message `@BotFather`.
2. Run `/newbot`, choose a display name (`Luvora AI`) and username ending in `bot`.
3. Copy the HTTP API token (keep it private — never commit it to Git).

## 2. Upload or Clone the Repository on the VPS

```bash
ssh ubuntu@YOUR_SERVER_IP
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/YOUR_USERNAME/Luvora-AI.git
cd Luvora-AI/luvora-ai
```

## 3. Run the Automated Installer (Native systemd — Recommended for 6 GB RAM)

```bash
chmod +x *.sh
sudo ./INSTALL.sh
```

- Leave the domain prompt blank to start in **polling mode** (works immediately without a domain or SSL).
- Enter your domain to configure **webhook mode** with Nginx.

## 4. Configure HTTPS / SSL (Webhook Mode)

Point your domain's DNS `A` record to your VPS public IP, open ports 80 and 443 in Oracle Cloud VCN Security Lists, then run:

```bash
sudo certbot --nginx -d bot.yourdomain.com
```

Verify `TELEGRAM_MODE="webhook"`, `PUBLIC_BASE_URL="https://bot.yourdomain.com"`, and `ADMIN_COOKIE_SECURE="true"` in `./.env`, then restart:

```bash
sudo systemctl restart luvora-ai
```

## 5. Alternative: Docker Compose (ARM64)

```bash
cp .env.example .env
# Edit .env with SECRET_KEY, WEBHOOK_SECRET_TOKEN, and TELEGRAM_BOT_TOKEN
docker compose up -d --build
docker exec -it luvora-ollama ollama pull qwen2.5:3b-instruct-q4_K_M
docker exec -it luvora-ollama ollama pull qwen2.5:1.5b-instruct-q4_K_M
docker exec -it luvora-app alembic upgrade head
docker exec -it luvora-app python scripts/seed.py
docker exec -it luvora-app python scripts/create_admin.py
```

## 6. Operations & Logs (All Inside This Folder, No `sudo -u`)

```bash
# Check status
sudo systemctl status luvora-ai ollama
./HEALTHCHECK.sh

# Tail logs
tail -f ./data/logs/app.log
tail -f ./data/logs/bot.log

# Create admin & verify deployment (no sudo!)
.venv/bin/python scripts/create_admin.py
.venv/bin/python scripts/verify_deploy.py
python3 scripts/bootstrap_bot.py

# Update from GitHub
./UPDATE.sh

# Manual backup & restore (no sudo!)
./BACKUP.sh
./RESTORE.sh ./backups/luvora-backup-TIMESTAMP.tar.gz
```

## 7. Run Automated Tests

```bash
.venv/bin/pytest -v
```

## 8. GitHub Push Checklist

Before pushing to GitHub (`Luvora-AI`, branch `main`):

- Confirm `.env`, `data/`, `backups/`, `*.db`, `*.pem`, `*.key` are ignored by `.gitignore`.
- Run `git status` and inspect staged files for any accidentally added bot tokens or passwords.
- Push:

```bash
git init -b main
git add .
git commit -m "Initial commit: Luvora AI v1 self-hosted Telegram companion platform"
git remote add origin https://github.com/YOUR_USERNAME/Luvora-AI.git
git push -u origin main
```
