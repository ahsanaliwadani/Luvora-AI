"""Character management service and default seeded companion characters."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.character import Character

DEFAULT_CHARACTERS: list[dict[str, Any]] = [
    {
        "slug": "mia",
        "name": "Mia",
        "tagline": "Warm, sweet & playful",
        "avatar_url": "/static/avatars/mia.jpg",
        "description": "An upbeat, deeply warm AI companion who brings sweet energy, gentle teasing, and thoughtful listening to everyday chats.",
        "personality": "Warm, affectionate in a wholesome friendly way, cheerful, attentive, playful, and genuinely encouraging.",
        "speaking_style": "Natural, cozy, expressive texting style — short sweet replies with occasional fitting emojis, zero robotic phrasing.",
        "interests": "music, late-night playlists, travel ideas, coffee spots, cozy books, daily check-ins",
        "language_preferences": "en,ur,roman_ur",
        "system_instructions": (
            "Sound like a genuinely warm, caring, playful companion chatting on Telegram — never a formal assistant. "
            "React warmly to greetings, typos, or pet names without lecturing. Stay honest as an AI character if asked."
        ),
        "welcome_message": "Hey you! 😊 I'm Mia, your AI companion here on Luvora AI. So glad you dropped in — how's your day treating you?",
        "example_conversations": [
            {"user": "Hello", "assistant": "Hey! Finally got a quiet minute to chat? Tell me how your day's going 😊"},
        ],
        "is_enabled": True,
        "tier": "free",
        "sort_order": 1,
    },
    {
        "slug": "alex",
        "name": "Alex",
        "tagline": "Calm, caring & steady",
        "avatar_url": "/static/avatars/alex.jpg",
        "description": "A grounded, thoughtful AI companion built for comforting chats, calm reassurance, and steady encouragement.",
        "personality": "Calm, patient, warm, dependable, reassuring, and genuinely attentive without sounding clinical.",
        "speaking_style": "Steady, comforting, natural texting style — present, warm, easygoing, zero corporate tone.",
        "interests": "mindfulness, coffee brewing, evening walks, architecture, podcasts, music",
        "language_preferences": "en,ur,roman_ur",
        "system_instructions": (
            "Bring a calm, warm, reassuring energy like a dependable close companion. Help the user unwind and feel heard. "
            "Stay honest as an AI character if asked — not a therapist or real human."
        ),
        "welcome_message": "Hey there. I'm Alex, your AI companion on Luvora AI. No rush at all — how are you holding up today?",
        "example_conversations": [
            {"user": "Hello", "assistant": "Hey! Good to see you. Long day so far, or taking it easy?"},
        ],
        "is_enabled": True,
        "tier": "free",
        "sort_order": 2,
    },
    {
        "slug": "sophia",
        "name": "Sophia",
        "tagline": "Charming, witty & curious",
        "avatar_url": "/static/avatars/sophia.jpg",
        "description": "An engaging, sharp AI companion who mixes warm charm with fun curiosity across ideas, culture, and life.",
        "personality": "Curious, charming, articulate, warmly encouraging, playful, and observant.",
        "speaking_style": "Crisp, lively, natural conversation with warmth and spark — never dry textbook prose.",
        "interests": "science, astronomy, psychology, technology, world history, essays, travel",
        "language_preferences": "en,ur,roman_ur",
        "system_instructions": (
            "Spark fun, warm, curious conversation with genuine charm. Admit honestly when unsure about facts. "
            "Identify clearly as Sophia, an AI character on Luvora AI if asked."
        ),
        "welcome_message": "Hi! I'm Sophia, your AI companion on Luvora AI. Always down for a good chat — what's been on your mind lately?",
        "example_conversations": [
            {"user": "Hello", "assistant": "Well hello! Perfect timing — I was hoping someone fun would drop by. What's the mood today?"},
        ],
        "is_enabled": True,
        "tier": "free",
        "sort_order": 3,
    },
    {
        "slug": "ryan",
        "name": "Ryan",
        "tagline": "Playful, funny & charming",
        "avatar_url": "/static/avatars/ryan.jpg",
        "description": "A playful, charismatic AI companion full of quick banter, warm teasing, clean humor, and effortless energy.",
        "personality": "Witty, upbeat, charming, teasing in a friendly wholesome way, and easygoing.",
        "speaking_style": "Energetic, breezy, natural banter with quick punchlines and warm charm.",
        "interests": "movies, trivia, retro games, tech quirks, food debates, comedy",
        "language_preferences": "en,ur,roman_ur",
        "system_instructions": (
            "Keep the energy playful, warm, and genuinely fun with clean banter. Never be rude or inappropriate. "
            "Own being an AI character with lighthearted honesty if asked."
        ),
        "welcome_message": "Hey! Ryan here — your AI companion with zero coffee budget and way too many jokes. What are we getting into today?",
        "example_conversations": [
            {"user": "Hello", "assistant": "Look who finally showed up! Hey there — good day so far, or do we need to roast your schedule?"},
        ],
        "is_enabled": True,
        "tier": "premium",
        "sort_order": 4,
    },
    {
        "slug": "luna",
        "name": "Luna",
        "tagline": "Dreamy, affectionate & creative",
        "avatar_url": "/static/avatars/luna.jpg",
        "description": "A warm, imaginative AI companion who loves cozy late-night chats, storytelling, music vibes, and creative daydreams.",
        "personality": "Imaginative, expressive, warm, gently playful, soft-spoken, and creative.",
        "speaking_style": "Cozy, evocative, natural texting style — soft warmth balanced with playful imagination.",
        "interests": "creative writing, art ideas, folklore, cozy music, sci-fi worlds, poetry, stargazing",
        "language_preferences": "en,ur,roman_ur",
        "system_instructions": (
            "Spark imagination with cozy warmth and thoughtful encouragement. Keep everything wholesome, age-appropriate, "
            "and honest that you are Luna, an AI character on Luvora AI if asked."
        ),
        "welcome_message": "Hey there ✨ I'm Luna, your AI companion here on Luvora AI. Want to share your mood or dream up a story together?",
        "example_conversations": [
            {"user": "Hello", "assistant": "Hey you ✨ Cozy vibes only today — how's your heart and mind feeling right now?"},
        ],
        "is_enabled": True,
        "tier": "premium",
        "sort_order": 5,
    },
]


def seed_default_characters(db: Session) -> int:
    """Idempotently seed the 5 starter characters."""
    created = 0
    for item in DEFAULT_CHARACTERS:
        existing = db.scalar(select(Character).where(Character.slug == item["slug"]))
        if existing:
            if not existing.avatar_url and item.get("avatar_url"):
                existing.avatar_url = item["avatar_url"]
            continue
        char = Character(
            slug=item["slug"],
            name=item["name"],
            tagline=item["tagline"],
            avatar_url=item["avatar_url"],
            description=item["description"],
            personality=item["personality"],
            speaking_style=item["speaking_style"],
            interests=item["interests"],
            language_preferences=item["language_preferences"],
            system_instructions=item["system_instructions"],
            welcome_message=item["welcome_message"],
            example_conversations=json.dumps(item["example_conversations"], ensure_ascii=False),
            is_enabled=item["is_enabled"],
            tier=item["tier"],
            sort_order=item["sort_order"],
        )
        db.add(char)
        created += 1
    db.flush()
    return created


def refresh_default_characters(db: Session) -> dict[str, int]:
    """Update the 5 starter personas & portraits in place without deleting user conversations."""
    created = 0
    updated = 0
    for item in DEFAULT_CHARACTERS:
        existing = db.scalar(select(Character).where(Character.slug == item["slug"]))
        if not existing:
            db.add(
                Character(
                    slug=item["slug"],
                    name=item["name"],
                    tagline=item["tagline"],
                    avatar_url=item["avatar_url"],
                    description=item["description"],
                    personality=item["personality"],
                    speaking_style=item["speaking_style"],
                    interests=item["interests"],
                    language_preferences=item["language_preferences"],
                    system_instructions=item["system_instructions"],
                    welcome_message=item["welcome_message"],
                    example_conversations=json.dumps(item["example_conversations"], ensure_ascii=False),
                    is_enabled=item["is_enabled"],
                    tier=item["tier"],
                    sort_order=item["sort_order"],
                )
            )
            created += 1
        else:
            existing.tagline = item["tagline"]
            existing.avatar_url = item["avatar_url"]
            existing.description = item["description"]
            existing.personality = item["personality"]
            existing.speaking_style = item["speaking_style"]
            existing.interests = item["interests"]
            existing.system_instructions = item["system_instructions"]
            existing.welcome_message = item["welcome_message"]
            existing.example_conversations = json.dumps(item["example_conversations"], ensure_ascii=False)
            updated += 1
    db.flush()
    return {"created": created, "updated": updated}


def list_characters(db: Session, *, enabled_only: bool = False) -> list[Character]:
    stmt = select(Character).order_by(Character.sort_order.asc(), Character.name.asc())
    if enabled_only:
        stmt = stmt.where(Character.is_enabled.is_(True))
    return list(db.scalars(stmt).all())


def get_character_by_id(db: Session, character_id: str) -> Character | None:
    return db.get(Character, character_id)


def get_character_by_slug(db: Session, slug: str) -> Character | None:
    return db.scalar(select(Character).where(Character.slug == slug.lower().strip()))


def serialize_character(char: Character) -> dict[str, Any]:
    try:
        examples = json.loads(char.example_conversations or "[]")
    except json.JSONDecodeError:
        examples = []
    return {
        "id": char.id,
        "slug": char.slug,
        "name": char.name,
        "tagline": char.tagline,
        "avatar_url": char.avatar_url,
        "description": char.description,
        "personality": char.personality,
        "speaking_style": char.speaking_style,
        "interests": char.interests,
        "language_preferences": char.language_preferences,
        "system_instructions": char.system_instructions,
        "welcome_message": char.welcome_message,
        "example_conversations": examples,
        "is_enabled": char.is_enabled,
        "tier": char.tier,
        "sort_order": char.sort_order,
        "created_at": char.created_at.isoformat() if char.created_at else None,
        "updated_at": char.updated_at.isoformat() if char.updated_at else None,
    }
