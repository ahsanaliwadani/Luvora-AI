# Luvora AI — Security Documentation

## Implemented Safeguards

1. **Authentication & Password Storage**: Admin passwords are hashed with **Argon2id** (tuned to 32 MiB memory cost for 6 GB ARM64 VPS safety). Failed logins trigger account lockout throttling.
2. **Session & CSRF Protection**: Admin sessions store only SHA-256 hashes of cryptographically random tokens (`HttpOnly`, `SameSite=Lax`, `Secure` when HTTPS is enabled). State-changing cookie-authenticated requests require matching `X-CSRF-Token`.
3. **Telegram Webhook Authentication**: Incoming webhook requests are verified with constant-time comparison against `WEBHOOK_SECRET_TOKEN` via `X-Telegram-Bot-Api-Secret-Token`.
4. **Secret Hygiene**: Logging attaches `SecretRedactingFilter` to strip Telegram bot tokens, Bearer tokens, and secret assignments. `.env` is excluded from Git and portable backups.
5. **Network Isolation**: Ollama is bound strictly to `127.0.0.1:11434` (systemd) or an internal Docker bridge (`internal: true`). `INSTALL.sh` configures UFW to deny port `11434/tcp`.
6. **Database & Input Safety**: SQLAlchemy ORM uses parameterized queries exclusively. Pydantic v2 validates all API inputs. Avatar uploads enforce MIME allowlists, size limits, and resolved-path confinement.
7. **Privacy & Moderation Isolation**: Users' conversations and memory records are strictly isolated by `user_id` and `character_id`. Automatic memory extraction skips emails, phone numbers, IDs, addresses, and credentials. Admin conversation listings show metadata only; exceptional moderation views require a written reason and create immutable `AuditLog` entries.
8. **AI Safety & Anti-Exfiltration**: Every character transparently identifies as an AI character, refuses deceptive romantic simulation or explicit content, and blocks prompt-exfiltration attempts before invoking the local model.

## Operator Checklist

- Set `chmod 600 ./.env` (done automatically by `INSTALL.sh`).
- Run Nginx + Certbot HTTPS before switching `TELEGRAM_MODE="webhook"` and `ADMIN_COOKIE_SECURE="true"`.
- Never commit `.env`, `.db`, `backups/`, SSH keys, or TLS private keys to Git.
- Rotate `SECRET_KEY` and `WEBHOOK_SECRET_TOKEN` if exposure is suspected.
- Schedule `BACKUP.sh` via cron (e.g., daily at 03:00 UTC) and copy encrypted backups off-host.
