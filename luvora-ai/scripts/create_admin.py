"""Interactive CLI helper to create or reset an administrator account securely."""

import getpass
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sqlalchemy import select

from app.database import init_db, session_scope
from app.models.admin import AdminUser
from app.security.hashing import hash_password


def main() -> None:
    init_db()
    username = input("Admin username [admin]: ").strip() or "admin"
    email = input("Admin email (optional): ").strip()
    password = getpass.getpass("Admin password (min 10 chars): ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm or len(password) < 10:
        raise SystemExit("Passwords did not match or were shorter than 10 characters.")

    with session_scope() as db:
        existing = db.scalar(select(AdminUser).where(AdminUser.username == username))
        if existing:
            existing.password_hash = hash_password(password)
            existing.email = email or existing.email
            existing.is_active = True
            existing.failed_login_attempts = 0
            existing.locked_until = None
            print(f"Updated password for existing admin '{username}'.")
        else:
            db.add(
                AdminUser(
                    username=username,
                    email=email,
                    password_hash=hash_password(password),
                    role="admin",
                    is_active=True,
                )
            )
            print(f"Created admin account '{username}'.")


if __name__ == "__main__":
    main()
