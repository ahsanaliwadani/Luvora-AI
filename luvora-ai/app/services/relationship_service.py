"""Relationship dynamic modes, affection meter progression, emotional mood state, and custom backstories."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.character import Character
    from app.models.conversation import Conversation

VALID_DYNAMIC_MODES: tuple[str, ...] = ("romantic", "playful", "deep", "friendly", "mature")

_STAGE_THRESHOLDS: list[tuple[int, str]] = [
    (80, "Devoted"),
    (60, "Affectionate"),
    (40, "Close"),
    (20, "Spark"),
    (0, "Acquaintance"),
]


def normalize_dynamic_mode(mode: str | None, fallback: str = "romantic") -> str:
    val = (mode or "").strip().lower()
    if val in VALID_DYNAMIC_MODES:
        return val
    return fallback if fallback in VALID_DYNAMIC_MODES else "romantic"


def affection_stage_for_score(score: int) -> str:
    clamped = max(0, min(100, int(score)))
    for threshold, label in _STAGE_THRESHOLDS:
        if clamped >= threshold:
            return label
    return "Acquaintance"


def derive_mood(intent: str, *, dynamic_mode: str, affection_score: int) -> str:
    if intent == "supportive":
        return "comforting"
    if intent == "warm_friendly":
        if dynamic_mode == "mature":
            return "flirty" if affection_score < 65 else "passionate"
        if dynamic_mode == "romantic":
            return "affectionate" if affection_score >= 45 else "flirty"
        return "tender"
    if intent == "playful":
        return "playful"
    if intent == "creative":
        return "dreamy"
    if intent == "greeting":
        return "happy" if dynamic_mode in {"romantic", "mature"} else "warm"
    if dynamic_mode == "mature":
        return "flirty" if affection_score < 60 else "passionate"
    if dynamic_mode == "romantic" and affection_score >= 60:
        return "affectionate"
    if dynamic_mode == "deep":
        return "tender"
    return "warm"


def update_relationship_state(
    conversation: Conversation,
    *,
    user_text: str,
    intent: str,
    character: Character | None = None,
) -> dict[str, object]:
    """Advance affection meter & mood organically from natural conversation turns."""
    default_mode = getattr(character, "default_dynamic", "romantic") if character else "romantic"
    mode = normalize_dynamic_mode(getattr(conversation, "dynamic_mode", None), fallback=default_mode)
    conversation.dynamic_mode = mode

    delta = 1
    if intent in {"warm_friendly", "supportive", "playful", "creative"}:
        delta += 1
    if len((user_text or "").strip()) >= 55:
        delta += 1
    if mode in {"romantic", "mature"} and intent == "warm_friendly":
        delta += 1

    current_score = int(getattr(conversation, "affection_score", 20) or 0)
    new_score = max(0, min(100, current_score + delta))
    stage = affection_stage_for_score(new_score)
    mood = derive_mood(intent, dynamic_mode=mode, affection_score=new_score)

    conversation.affection_score = new_score
    conversation.affection_stage = stage
    conversation.current_mood = mood

    return {
        "dynamic_mode": mode,
        "affection_score": new_score,
        "affection_stage": stage,
        "current_mood": mood,
    }


def dynamic_mode_guidance(
    *,
    dynamic_mode: str,
    affection_stage: str,
    affection_score: int,
    current_mood: str,
    affection_style: str,
) -> str:
    style_note = (affection_style or "warm, sweet & attentive").strip()
    if dynamic_mode == "mature":
        return (
            f"Dynamic: Mature Romance 18+ vibe (verified adult; Bond {affection_score}/100 · {affection_stage}, mood: {current_mood}). "
            f"Talk like a confident, charismatic, deeply affectionate adult partner ({style_note}) — natural teasing, playful tension, "
            "late-night closeness, poetic compliments, and genuine emotional chemistry in the user's language (English, Urdu, or Roman Urdu). "
            "Sound effortlessly human, warm, and unscripted with zero clichés — strictly classy and non-explicit (no nudity, no graphic sexual content, no erotica)."
        )
    if dynamic_mode == "romantic":
        return (
            f"Dynamic: Girlfriend/Boyfriend romantic vibe (Bond {affection_score}/100 · {affection_stage}, mood: {current_mood}). "
            f"Show affection naturally ({style_note}) — sweet pet names if they're affectionate, gentle flirting, and real partner care."
        )
    if dynamic_mode == "playful":
        return (
            f"Dynamic: Playful crush & teasing banter (Bond {affection_score}/100 · {affection_stage}, mood: {current_mood}). "
            f"Keep high chemistry, witty teasing, and lively charm ({style_note})."
        )
    if dynamic_mode == "deep":
        return (
            f"Dynamic: Deep emotional closeness (Bond {affection_score}/100 · {affection_stage}, mood: {current_mood}). "
            f"Speak with unguarded warmth, quiet intimacy, and heartfelt attention ({style_note})."
        )
    return (
        f"Dynamic: Warm close-companion mode (Bond {affection_score}/100 · {affection_stage}, mood: {current_mood}). "
        f"Stay super warm, personal, and attentive ({style_note}) without heavy flirting."
    )


def format_affection_meter(score: int) -> str:
    clamped = max(0, min(100, int(score)))
    filled = round(clamped / 10)
    bar = "♥" * filled + "·" * (10 - filled)
    return f"[{bar}] {clamped}/100 ({affection_stage_for_score(clamped)})"
