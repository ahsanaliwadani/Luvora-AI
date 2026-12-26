"""Idempotently seed default plans and starter characters."""

from app.database import init_db, session_scope
from app.services.character_service import seed_default_characters
from app.services.usage_service import seed_default_plans


def main() -> None:
    init_db()
    with session_scope() as db:
        plans = seed_default_plans(db)
        chars = seed_default_characters(db)
    print(f"Seed complete. Plans added: {plans}, Characters added: {chars}")


if __name__ == "__main__":
    main()
