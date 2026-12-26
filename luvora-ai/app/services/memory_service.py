"""Persistent, strictly isolated user memory extraction, retrieval, and privacy controls."""

from __future__ import annotations

import re

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.models.conversation import ConversationSummary, MemoryRecord, Message
from app.models.user import User
from app.security.sanitize import contains_sensitive_pii, safe_truncate
from app.services.bot_registry import DUAL_BOT_KEYS, memory_namespace, normalize_bot_key

_NICKNAME_RE = re.compile(
    r"\b(?:call me|my name is|mera naam|mujhe\s+bulao)\s+([A-Za-z][A-Za-z0-9 _'-]{1,24})\b",
    re.IGNORECASE,
)
_INTEREST_RE = re.compile(
    r"\b(?:i love|i really like|my hobby is|my favorite (?:\w+ )?is|i enjoy|i'm into|mujhe pasand hai|mera fav(?:ou?rite)? (?:\w+ )?hai)\s+([^.!?\n]{3,60})",
    re.IGNORECASE,
)
_STYLE_RE = re.compile(r"\b(?:keep replies|please reply|talk to me)\s+(short|brief|detailed|calm|funny|casual)\b", re.IGNORECASE)
_CITY_RE = re.compile(
    r"\b(?:i live in|i am from|i'm from|from|main .* se hoon|mein .* se hun|rehta hoon|rehti hoon)\s+([A-Za-z][A-Za-z ]{2,24})\b",
    re.IGNORECASE,
)
_SIMPLE_CITY_RE = re.compile(
    r"\b(?:lahore|karachi|islamabad|rawalpindi|faisalabad|multan|peshawar|quetta|sialkot|gujranwala|hyderabad|abbottabad|bahawalpur|dubai|london|toronto|riyadh|jeddah)\b",
    re.IGNORECASE,
)
_MOOD_RE = re.compile(
    r"\b(?:feeling|i feel|mood is|mood|aaj bohot|bohat)\s+(happy|excited|sad|tired|exhausted|stressed|bored|angry|lonely|great|good|off|down|udaas|pareshan|khush|thak(?:a|i)?)\b",
    re.IGNORECASE,
)


def list_user_memories(
    db: Session,
    *,
    user_id: str,
    character_id: str | None = None,
    bot_key: str = "default",
    limit: int = 20,
) -> list[MemoryRecord]:
    key = normalize_bot_key(bot_key)
    stmt = select(MemoryRecord).where(MemoryRecord.user_id == user_id)
    if key in DUAL_BOT_KEYS:
        ns = memory_namespace(key, user_id)
        stmt = stmt.where(MemoryRecord.namespace == ns)
    elif bot_key:
        stmt = stmt.where(or_(MemoryRecord.bot_key == key, MemoryRecord.bot_key == "", MemoryRecord.bot_key.is_(None)))
    if character_id is not None:
        stmt = stmt.where(or_(MemoryRecord.character_id.is_(None), MemoryRecord.character_id == character_id))
    stmt = stmt.order_by(MemoryRecord.updated_at.desc()).limit(limit)
    return list(db.scalars(stmt).all())


def save_memory(
    db: Session,
    *,
    user_id: str,
    category: str,
    memory_key: str,
    memory_value: str,
    character_id: str | None = None,
    bot_key: str = "default",
    source: str = "user",
    confidence: float = 0.85,
    max_items: int = 40,
) -> MemoryRecord | None:
    cleaned_value = safe_truncate(memory_value, 240)
    cleaned_key = safe_truncate(memory_key.lower().strip(), 64)
    if not cleaned_value or not cleaned_key:
        return None
    if contains_sensitive_pii(cleaned_value):
        # Refuse automatic storage of emails, phone numbers, IDs, addresses, passwords, etc.
        return None

    norm_bot = normalize_bot_key(bot_key)
    ns = memory_namespace(norm_bot, user_id)

    stmt = select(MemoryRecord).where(
        MemoryRecord.user_id == user_id,
        MemoryRecord.namespace == ns,
        MemoryRecord.character_id == character_id,
        MemoryRecord.category == category,
        MemoryRecord.memory_key == cleaned_key,
    )
    existing = db.scalar(stmt)
    if existing:
        existing.memory_value = cleaned_value
        existing.bot_key = norm_bot
        existing.confidence = max(existing.confidence, confidence)
        db.flush()
        return existing

    current_count = len(list_user_memories(db, user_id=user_id, bot_key=norm_bot, limit=max_items + 5))
    if current_count >= max_items:
        # Evict oldest extracted record inside this bot's namespace before refusing
        oldest_stmt = select(MemoryRecord).where(
            MemoryRecord.user_id == user_id,
            MemoryRecord.source == "extracted",
        )
        if norm_bot in DUAL_BOT_KEYS:
            oldest_stmt = oldest_stmt.where(MemoryRecord.namespace == ns)
        oldest = db.scalar(oldest_stmt.order_by(MemoryRecord.updated_at.asc()).limit(1))
        if oldest:
            db.delete(oldest)
            db.flush()
        else:
            return None

    record = MemoryRecord(
        user_id=user_id,
        character_id=character_id,
        bot_key=norm_bot,
        namespace=ns,
        category=category,
        memory_key=cleaned_key,
        memory_value=cleaned_value,
        source=source,
        confidence=confidence,
    )
    db.add(record)
    db.flush()
    return record


def extract_and_store_memories(
    db: Session,
    *,
    user: User,
    character_id: str,
    user_text: str,
    bot_key: str = "default",
    max_items: int = 40,
) -> list[MemoryRecord]:
    """Conservative, regex-based memory extraction isolated per bot namespace."""
    if not user.memory_enabled or contains_sensitive_pii(user_text):
        return []

    norm_bot = normalize_bot_key(bot_key)
    saved: list[MemoryRecord] = []

    match_name = _NICKNAME_RE.search(user_text)
    if match_name:
        nickname = match_name.group(1).strip(" .,'\"")
        if 2 <= len(nickname) <= 24:
            if norm_bot == "default":
                user.preferred_nickname = nickname
            rec = save_memory(
                db,
                user_id=user.id,
                character_id=None,
                bot_key=norm_bot,
                category="nickname",
                memory_key="preferred_name",
                memory_value=nickname,
                source="extracted",
                confidence=0.9,
                max_items=max_items,
            )
            if rec:
                saved.append(rec)

    match_interest = _INTEREST_RE.search(user_text)
    if match_interest:
        topic = match_interest.group(1).strip(" .,")
        if 3 <= len(topic) <= 60:
            rec = save_memory(
                db,
                user_id=user.id,
                character_id=character_id,
                bot_key=norm_bot,
                category="interest",
                memory_key=f"topic_{topic.lower()[:20].replace(' ', '_')}",
                memory_value=topic,
                source="extracted",
                confidence=0.75,
                max_items=max_items,
            )
            if rec:
                saved.append(rec)

    match_city = _SIMPLE_CITY_RE.search(user_text) or _CITY_RE.search(user_text)
    if match_city:
        city_val = match_city.group(0 if match_city.re is _SIMPLE_CITY_RE else 1).strip(" .,'\"").title()
        if 3 <= len(city_val) <= 28 and city_val.lower() not in {"here", "there", "home", "work", "office", "now"}:
            rec = save_memory(
                db,
                user_id=user.id,
                character_id=None,
                bot_key=norm_bot,
                category="profile",
                memory_key="city",
                memory_value=city_val,
                source="extracted",
                confidence=0.8,
                max_items=max_items,
            )
            if rec:
                saved.append(rec)

    match_mood = _MOOD_RE.search(user_text)
    if match_mood:
        mood_val = match_mood.group(1).strip().lower()
        rec = save_memory(
            db,
            user_id=user.id,
            character_id=character_id,
            bot_key=norm_bot,
            category="mood",
            memory_key="recent_mood",
            memory_value=mood_val,
            source="extracted",
            confidence=0.72,
            max_items=max_items,
        )
        if rec:
            saved.append(rec)

    match_style = _STYLE_RE.search(user_text)
    if match_style:
        style = match_style.group(1).lower()
        if norm_bot == "default":
            if style in {"short", "brief"}:
                user.response_mode = "short"
            elif style == "detailed":
                user.response_mode = "detailed"
            else:
                user.communication_style = style
        rec = save_memory(
            db,
            user_id=user.id,
            character_id=None,
            bot_key=norm_bot,
            category="style",
            memory_key="response_style",
            memory_value=style,
            source="extracted",
            confidence=0.85,
            max_items=max_items,
        )
        if rec:
            saved.append(rec)

    return saved


def delete_all_user_memories(db: Session, *, user_id: str, bot_key: str | None = None) -> int:
    stmt = delete(MemoryRecord).where(MemoryRecord.user_id == user_id)
    if bot_key is not None:
        norm_bot = normalize_bot_key(bot_key)
        if norm_bot in DUAL_BOT_KEYS:
            stmt = stmt.where(MemoryRecord.namespace == memory_namespace(norm_bot, user_id))
        else:
            stmt = stmt.where(MemoryRecord.bot_key == norm_bot)
    result = db.execute(stmt)
    db.flush()
    return int(result.rowcount or 0)


def delete_single_memory(db: Session, *, user_id: str, memory_id: str) -> bool:
    record = db.scalar(
        select(MemoryRecord).where(MemoryRecord.id == memory_id, MemoryRecord.user_id == user_id)
    )
    if not record:
        return False
    db.delete(record)
    db.flush()
    return True


def build_compact_summary(messages: list[Message], max_chars: int = 650) -> str:
    """Create a deterministic, CPU-free conversation summary without calling the LLM."""
    snippets: list[str] = []
    for msg in messages:
        if msg.inference_failed or msg.role not in {"user", "assistant"}:
            continue
        speaker = "User" if msg.role == "user" else "AI"
        snippet = re.sub(r"\s+", " ", msg.content).strip()
        if len(snippet) > 90:
            snippet = snippet[:89] + "…"
        snippets.append(f"{speaker}: {snippet}")

    joined = " | ".join(snippets[-8:])
    return safe_truncate(joined, max_chars)


def maybe_create_summary(
    db: Session,
    *,
    conversation_id: str,
    user_id: str,
    character_id: str,
    trigger_count: int = 18,
    keep_recent: int = 8,
) -> ConversationSummary | None:
    msgs = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
        ).all()
    )
    if len(msgs) < trigger_count:
        return None
    effective_keep = min(keep_recent, max(2, len(msgs) // 2))
    older = msgs[:-effective_keep]
    summary_text = build_compact_summary(older)
    if not summary_text:
        return None
    summary = ConversationSummary(
        conversation_id=conversation_id,
        user_id=user_id,
        character_id=character_id,
        summary_text=summary_text,
        covered_messages_count=len(older),
    )
    db.add(summary)
    db.flush()
    return summary
