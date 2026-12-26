"""Persistent, strictly isolated user memory extraction, retrieval, and privacy controls."""

from __future__ import annotations

import re

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.models.conversation import ConversationSummary, MemoryRecord, Message
from app.models.user import User
from app.security.sanitize import contains_sensitive_pii, safe_truncate

_NICKNAME_RE = re.compile(r"\b(?:call me|my name is|mera naam|mujhe)\s+([A-Za-z][A-Za-z0-9 _'-]{1,24})\b", re.IGNORECASE)
_INTEREST_RE = re.compile(r"\b(?:i love|i really like|my hobby is|i enjoy|mujhe pasand hai)\s+([^.!?\n]{3,60})", re.IGNORECASE)
_STYLE_RE = re.compile(r"\b(?:keep replies|please reply|talk to me)\s+(short|brief|detailed|calm|funny|casual)\b", re.IGNORECASE)


def list_user_memories(
    db: Session,
    *,
    user_id: str,
    character_id: str | None = None,
    limit: int = 20,
) -> list[MemoryRecord]:
    stmt = select(MemoryRecord).where(MemoryRecord.user_id == user_id)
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

    stmt = select(MemoryRecord).where(
        MemoryRecord.user_id == user_id,
        MemoryRecord.character_id == character_id,
        MemoryRecord.category == category,
        MemoryRecord.memory_key == cleaned_key,
    )
    existing = db.scalar(stmt)
    if existing:
        existing.memory_value = cleaned_value
        existing.confidence = max(existing.confidence, confidence)
        db.flush()
        return existing

    current_count = len(list_user_memories(db, user_id=user_id, limit=max_items + 5))
    if current_count >= max_items:
        # Evict oldest extracted record before refusing
        oldest = db.scalar(
            select(MemoryRecord)
            .where(MemoryRecord.user_id == user_id, MemoryRecord.source == "extracted")
            .order_by(MemoryRecord.updated_at.asc())
            .limit(1)
        )
        if oldest:
            db.delete(oldest)
            db.flush()
        else:
            return None

    record = MemoryRecord(
        user_id=user_id,
        character_id=character_id,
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
    max_items: int = 40,
) -> list[MemoryRecord]:
    """Conservative, regex-based memory extraction skipping all sensitive data."""
    if not user.memory_enabled or contains_sensitive_pii(user_text):
        return []

    saved: list[MemoryRecord] = []

    match_name = _NICKNAME_RE.search(user_text)
    if match_name:
        nickname = match_name.group(1).strip(" .,'\"")
        if 2 <= len(nickname) <= 24:
            user.preferred_nickname = nickname
            rec = save_memory(
                db,
                user_id=user.id,
                character_id=None,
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
                category="interest",
                memory_key=f"topic_{topic.lower()[:20].replace(' ', '_')}",
                memory_value=topic,
                source="extracted",
                confidence=0.75,
                max_items=max_items,
            )
            if rec:
                saved.append(rec)

    match_style = _STYLE_RE.search(user_text)
    if match_style:
        style = match_style.group(1).lower()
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


def delete_all_user_memories(db: Session, *, user_id: str) -> int:
    result = db.execute(delete(MemoryRecord).where(MemoryRecord.user_id == user_id))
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
    older = msgs[:-keep_recent]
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
