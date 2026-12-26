"""Real-time .txt training file parser, indexer, and fast relevance retriever for Luvora AI bots."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.training import TrainingChunk, TrainingDocument
from app.security.sanitize import strip_invisible_chars

VALID_TRAINING_BOTS = {"all", "alina", "ryan", "support"}
VALID_TRAINING_CATEGORIES = {"dialogue", "style", "knowledge", "faq"}

_TOKEN_RE = re.compile(r"[a-zA-Z0-9\u0600-\u06FF']{2,}")
_STOPWORDS = {
    "the", "and", "for", "are", "but", "not", "you", "your", "with", "that", "this",
    "have", "from", "they", "will", "what", "when", "where", "can", "all", "one",
    "hai", "hain", "aur", "ka", "ke", "ki", "ko", "se", "me", "mein", "par", "pe",
    "bhi", "toh", "woh", "yeh", "is", "it", "in", "on", "of", "to", "a", "an",
}

_DIALOGUE_USER_RE = re.compile(
    r"^(?:user|you|human|boy|girl|friend|q|question|prompt|input)\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)
_DIALOGUE_BOT_RE = re.compile(
    r"^(?:alina|ryan|bot|assistant|ai|gf|bf|a|answer|reply|response|output)\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)


@dataclass
class ParsedChunk:
    content: str
    user_prompt: str = ""
    assistant_reply: str = ""
    keywords: str = ""


@dataclass
class TrainingMatch:
    chunk_id: str
    document_id: str
    document_title: str
    bot_key: str
    category: str
    score: float
    content: str
    user_prompt: str = ""
    assistant_reply: str = ""
    hit_count: int = 0


@dataclass
class RetrievedTraining:
    notes_text: str = ""
    matched_example: tuple[str, str] | None = None
    matches: list[TrainingMatch] = field(default_factory=list)


_SHORT_GREETING_TOKENS = {
    "hi", "hii", "hiii", "hy", "hey", "heyy", "heyyy", "hello", "helo", "hola", "yo", "sup",
    "salam", "salaam", "slam", "slm", "assalam", "assalamualaikum", "aoa", "aslam", "walikum", "wsalam",
    "hru", "kkrh", "kasi", "kasa", "kaise", "kaisi", "kaisa", "ho", "han", "haan", "hn",
    "kya", "haal", "hal", "ha", "hai", "jan", "jaan", "baby", "babu", "dear", "bro",
    "thk", "thik", "theek", "hun", "hoon", "ok", "okay", "gm", "gn", "morning", "night",
    "sun", "suno", "oye", "oi", "alina", "ryan",
    "سلام", "السلام", "علیکم", "ہیلو", "ہائے", "کیسی", "کیسے", "ہو", "جان",
}
_GREETING_PUNCT_RE = re.compile(r"[^\w\u0600-\u06FF\s]+")


def is_short_greeting(query: str) -> bool:
    """Return True for short casual greetings/check-ins that should skip RAG injection."""
    clean = strip_invisible_chars(query or "").strip().lower()
    if not clean or len(clean) > 28:
        return False
    normalized = _GREETING_PUNCT_RE.sub(" ", clean)
    tokens = [t for t in normalized.split() if t]
    if not tokens or len(tokens) > 4:
        return False
    return all(t in _SHORT_GREETING_TOKENS for t in tokens)


def _extract_keywords(text: str) -> str:
    tokens = [t.lower() for t in _TOKEN_RE.findall(text or "") if t.lower() not in _STOPWORDS]
    deduped = list(dict.fromkeys(tokens))
    return " ".join(deduped[:40])


def parse_training_text(raw_text: str, *, max_chunk_chars: int = 380) -> list[ParsedChunk]:
    """Parse uploaded .txt / .md / FAQ / Q&A / User-Bot dialogue files into crisp searchable chunks."""
    cleaned = strip_invisible_chars(raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        return []

    chunks: list[ParsedChunk] = []
    # Split into blank-line separated blocks first
    blocks = [b.strip() for b in re.split(r"\n\s*\n+", cleaned) if b.strip()]

    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue

        # 1. Detect multi-line User:/Bot: or Q:/A: dialogue block
        pairs: list[tuple[str, str]] = []
        pending_user = ""
        other_lines: list[str] = []
        for ln in lines:
            u_match = _DIALOGUE_USER_RE.match(ln)
            b_match = _DIALOGUE_BOT_RE.match(ln)
            if u_match:
                if pending_user:
                    other_lines.append(pending_user)
                pending_user = u_match.group(1).strip()
            elif b_match and pending_user:
                reply_txt = b_match.group(1).strip()
                pairs.append((pending_user, reply_txt))
                pending_user = ""
            elif " => " in ln or " -> " in ln:
                sep = " => " if " => " in ln else " -> "
                left, right = ln.split(sep, 1)
                if left.strip() and right.strip():
                    pairs.append((left.strip(), right.strip()))
                else:
                    other_lines.append(ln)
            else:
                if pending_user and not b_match:
                    # Append continuation to pending prompt only if short
                    if len(pending_user) < 120:
                        pending_user = f"{pending_user} {ln}".strip()
                        continue
                other_lines.append(ln)
        if pending_user:
            other_lines.append(pending_user)

        for u_txt, a_txt in pairs:
            body = f"User: {u_txt[:150]} | Reply: {a_txt[:220]}"
            chunks.append(
                ParsedChunk(
                    content=body[:max_chunk_chars],
                    user_prompt=u_txt[:200],
                    assistant_reply=a_txt[:280],
                    keywords=_extract_keywords(f"{u_txt} {a_txt}"),
                )
            )

        if not other_lines:
            continue

        # 2. Chunk prose / knowledge lines safely within max_chunk_chars
        joined = " ".join(other_lines)
        joined = re.sub(r"\s+", " ", joined).strip()
        if len(joined) <= max_chunk_chars:
            chunks.append(
                ParsedChunk(
                    content=joined,
                    keywords=_extract_keywords(joined),
                )
            )
        else:
            # Split cleanly along sentence boundaries
            sentences = re.split(r"(?<=[.!?؟])\s+", joined)
            buf = ""
            for sent in sentences:
                sent = sent.strip()
                if not sent:
                    continue
                if len(sent) > max_chunk_chars:
                    # Hard wrap overly long single lines
                    for idx in range(0, len(sent), max_chunk_chars):
                        part = sent[idx : idx + max_chunk_chars].strip()
                        if part:
                            if buf:
                                chunks.append(ParsedChunk(content=buf, keywords=_extract_keywords(buf)))
                                buf = ""
                            chunks.append(ParsedChunk(content=part, keywords=_extract_keywords(part)))
                    continue
                if len(buf) + len(sent) + 1 <= max_chunk_chars:
                    buf = f"{buf} {sent}".strip()
                else:
                    if buf:
                        chunks.append(ParsedChunk(content=buf, keywords=_extract_keywords(buf)))
                    buf = sent
            if buf:
                chunks.append(ParsedChunk(content=buf, keywords=_extract_keywords(buf)))

    # Deduplicate exact identical contents while preserving order
    seen: set[str] = set()
    unique: list[ParsedChunk] = []
    for ch in chunks:
        sig = ch.content.lower()
        if sig in seen:
            continue
        seen.add(sig)
        unique.append(ch)
        if len(unique) >= 400:  # Safety bound per uploaded document
            break
    return unique


def create_training_document(
    db: Session,
    *,
    title: str,
    filename: str,
    raw_text: str,
    bot_key: str = "all",
    category: str = "dialogue",
    priority: int = 5,
    is_enabled: bool = True,
) -> TrainingDocument:
    """Parse, store, and index a .txt training file immediately for real-time retrieval."""
    clean_bot = (bot_key or "all").strip().lower()
    if clean_bot not in VALID_TRAINING_BOTS:
        raise ValueError("bot_key must be all, alina, ryan, or support.")
    clean_cat = (category or "dialogue").strip().lower()
    if clean_cat not in VALID_TRAINING_CATEGORIES:
        clean_cat = "knowledge"
    prio = max(1, min(10, int(priority or 5)))

    parsed = parse_training_text(raw_text)
    if not parsed:
        raise ValueError("Uploaded file has no readable text content to train from.")

    doc = TrainingDocument(
        title=(title or filename or "Training File").strip()[:140],
        filename=(filename or "training.txt").strip()[:180],
        bot_key=clean_bot,
        category=clean_cat,
        file_size_bytes=len((raw_text or "").encode("utf-8", errors="ignore")),
        chunk_count=len(parsed),
        priority=prio,
        is_enabled=bool(is_enabled),
        raw_preview=strip_invisible_chars(raw_text)[:1200],
    )
    db.add(doc)
    db.flush()

    for idx, ch in enumerate(parsed):
        db.add(
            TrainingChunk(
                document_id=doc.id,
                bot_key=clean_bot,
                chunk_index=idx,
                user_prompt=ch.user_prompt,
                assistant_reply=ch.assistant_reply,
                content=ch.content,
                keywords=ch.keywords,
                is_enabled=bool(is_enabled),
            )
        )
    db.flush()
    return doc


def toggle_training_document(db: Session, doc_id: str, *, is_enabled: bool | None = None, bot_key: str | None = None, priority: int | None = None) -> TrainingDocument | None:
    doc = db.get(TrainingDocument, doc_id)
    if not doc:
        return None
    if is_enabled is not None:
        doc.is_enabled = bool(is_enabled)
        for ch in doc.chunks:
            ch.is_enabled = bool(is_enabled)
    if bot_key is not None and bot_key in VALID_TRAINING_BOTS:
        doc.bot_key = bot_key
        for ch in doc.chunks:
            ch.bot_key = bot_key
    if priority is not None:
        doc.priority = max(1, min(10, int(priority)))
    db.flush()
    return doc


def retrieve_training_context(
    db: Session,
    *,
    bot_key: str,
    query: str,
    max_chunks: int = 2,
    max_chars: int = 380,
    record_hits: bool = True,
) -> RetrievedTraining:
    """Fetch top real-time snippets & dialogue matches from uploaded .txt training files."""
    target_bot = (bot_key or "all").strip().lower()
    if target_bot != "support" and is_short_greeting(query):
        return RetrievedTraining()
    if target_bot not in VALID_TRAINING_BOTS:
        allowed_bots = ["all"]
    elif target_bot == "all":
        allowed_bots = ["all"]
    else:
        allowed_bots = [target_bot, "all"]

    rows = db.execute(
        select(TrainingChunk, TrainingDocument)
        .join(TrainingDocument, TrainingChunk.document_id == TrainingDocument.id)
        .where(
            TrainingDocument.is_enabled.is_(True),
            TrainingChunk.is_enabled.is_(True),
            TrainingDocument.bot_key.in_(allowed_bots),
        )
        .order_by(TrainingDocument.priority.desc(), TrainingChunk.chunk_index.asc())
        .limit(800)
    ).all()

    if not rows:
        return RetrievedTraining()

    clean_q = strip_invisible_chars(query or "").strip().lower()
    q_tokens = {t.lower() for t in _TOKEN_RE.findall(clean_q) if t.lower() not in _STOPWORDS}
    raw_q_tokens = {t.lower() for t in _TOKEN_RE.findall(clean_q)}
    effective_tokens = q_tokens or raw_q_tokens

    scored: list[tuple[float, TrainingChunk, TrainingDocument]] = []
    for chunk, doc in rows:
        c_tokens = set((chunk.keywords or "").split())
        if not c_tokens:
            c_tokens = {t.lower() for t in _TOKEN_RE.findall(chunk.content.lower())}

        overlap = len(effective_tokens & c_tokens) if effective_tokens else 0
        score = float(overlap * 3.2)

        low_prompt = (chunk.user_prompt or "").lower()
        low_content = chunk.content.lower()

        # Strong phrase or trigger match
        if clean_q and len(clean_q) >= 3:
            if low_prompt and (clean_q in low_prompt or low_prompt in clean_q):
                score += 6.5
            elif clean_q in low_content:
                score += 4.5

        # Exact bot specificity boost over generic "all" docs
        if doc.bot_key == target_bot and target_bot != "all":
            score += 1.2

        # Style docs apply softly even on short greetings without keyword hits
        if score == 0 and doc.category == "style":
            score += 0.8 + (doc.priority * 0.1)
        elif score > 0:
            score += doc.priority * 0.35
            if doc.category == "dialogue" and chunk.user_prompt and chunk.assistant_reply:
                score += 1.0
            elif target_bot == "support" and doc.category == "faq":
                score += 1.5

        if score > 0:
            scored.append((score, chunk, doc))

    if not scored:
        return RetrievedTraining()

    scored.sort(key=lambda item: item[0], reverse=True)
    chosen = scored[:max_chunks]

    matches: list[TrainingMatch] = []
    notes_parts: list[str] = []
    matched_example: tuple[str, str] | None = None
    total_len = 0

    for sc, chunk, doc in chosen:
        if record_hits:
            chunk.hit_count = int(chunk.hit_count or 0) + 1
        matches.append(
            TrainingMatch(
                chunk_id=chunk.id,
                document_id=doc.id,
                document_title=doc.title,
                bot_key=doc.bot_key,
                category=doc.category,
                score=round(sc, 2),
                content=chunk.content,
                user_prompt=chunk.user_prompt,
                assistant_reply=chunk.assistant_reply,
                hit_count=int(chunk.hit_count or 0),
            )
        )
        if matched_example is None and chunk.user_prompt and chunk.assistant_reply and sc >= 4.0:
            matched_example = (chunk.user_prompt[:140], chunk.assistant_reply[:240])
            continue
        piece = chunk.content.strip()
        if total_len + len(piece) + 3 <= max_chars:
            notes_parts.append(piece)
            total_len += len(piece) + 3

    if record_hits:
        db.flush()

    return RetrievedTraining(
        notes_text=" | ".join(notes_parts),
        matched_example=matched_example,
        matches=matches,
    )


def serialize_training_document(doc: TrainingDocument) -> dict[str, Any]:
    total_hits = sum(int(ch.hit_count or 0) for ch in (doc.chunks or []))
    return {
        "id": doc.id,
        "title": doc.title,
        "filename": doc.filename,
        "bot_key": doc.bot_key,
        "category": doc.category,
        "file_size_bytes": doc.file_size_bytes,
        "chunk_count": doc.chunk_count,
        "priority": doc.priority,
        "is_enabled": bool(doc.is_enabled),
        "total_hits": total_hits,
        "raw_preview": doc.raw_preview,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
    }
