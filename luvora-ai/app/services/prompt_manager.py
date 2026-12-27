"""Dynamic character personality & relationship prompt engine with language-matched few-shot examples and anti-repetition."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.models.character import Character
from app.models.conversation import Conversation, ConversationSummary, MemoryRecord, Message
from app.models.user import User
from app.security.sanitize import detect_intent_hint, strip_invisible_chars
from app.services.language import language_instruction
from app.services.relationship_service import dynamic_mode_guidance, normalize_dynamic_mode


def _pkt_time_guidance() -> str:
    """Subtle Asia/Karachi (PKT, UTC+5) time-of-day awareness for natural greetings."""
    try:
        now_pkt = datetime.now(ZoneInfo("Asia/Karachi"))
    except Exception:
        now_pkt = datetime.now(timezone(timedelta(hours=5)))
    hour = now_pkt.hour
    if 5 <= hour < 11:
        return "Local time vibe (PKT morning): fresh, easygoing morning energy (only mention time subtly if natural — never force food, drinks, or weather)."
    if 11 <= hour < 17:
        return "Local time vibe (PKT afternoon): casual midday hangout/check-in energy (only mention time subtly if natural — never force food, drinks, or weather)."
    if 17 <= hour < 22:
        return "Local time vibe (PKT evening): relaxed evening unwind vibe (only mention time subtly if natural — never force food, drinks, or weather)."
    return "Local time vibe (PKT late night): calm, cozy late-night hangout energy (only mention rest/sleep if natural — never force food, drinks, or weather)."

_ROMAN_URDU_HINT_RE = re.compile(
    r"\b(aaj|mera|meri|din|acha|axha|nahi|nhi|yaar|yar|yr|kya|kia|kaise|kese|kaisi|kasi|kasa|sunao|suno|batao|btao|hoon|hun|hai|hain|ha|hy|tha|thi|bura|pareshan|mushkil|mood|neend|khana|chai|jaan|jan|scene|kar rahi|kar rahe|hru|kkrh|thk|msla|masla|sahi|bt kro)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AssembledPrompt:
    system_prompt: str
    messages: list[dict[str, str]]
    estimated_tokens: int
    intent_hint: str = "general"


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _response_mode_instruction(mode: str, intent: str, user_text: str) -> str:
    if mode == "short":
        return "Keep your reply to 1 short, natural text sentence."
    if mode == "detailed":
        return "Reply naturally in 1-2 short conversational paragraphs like texting a real-life best friend."
    if intent in {"greeting", "casual_short"} or len(user_text.strip()) <= 16:
        return "Reply in 1 crisp, real-life, natural text sentence that moves the chat forward."
    if intent in {"supportive", "creative", "warm_friendly"} or len(user_text.strip()) >= 85:
        return "Reply warmly in 2 genuine, natural texting sentences — react directly to what they said and ask one real follow-up."
    return "Reply naturally in 1-2 casual texting sentences — no lists, no essays, no generic filler."


def _intent_guidance(intent: str) -> str:
    mapping = {
        "supportive": "Actually listen and react directly to what happened with real empathy and grounded reassurance — like a loyal best friend who genuinely cares, not a script.",
        "playful": "Match the playful energy with sharp, natural humor, teasing banter, and real personality.",
        "structured_help": "Explain it clearly and casually like a smart, helpful best friend texting back — practical, direct, and easy to read.",
        "creative": "Give a fun, vivid, grounded answer with real personality and natural back-and-forth.",
        "warm_friendly": "Respond with genuine warmth and real-life chemistry — natural, caring, a little teasing if it fits, never cringey or overly dramatic.",
        "greeting": "Greet them warmly with a fresh, natural line — never recycle canned waiting lines (smoothly ignore minor typos like 'heloi').",
        "casual_short": "Keep it effortless, witty, and engaging — give them something real to respond to so the chat actually flows.",
        "unclear": "Tease lightly and ask playfully what's on their mind.",
    }
    return mapping.get(intent, "React directly to what they actually said with real-life energy, humor, and genuine attention.")


def _tone_guidance(reply_tone: str, gender: str) -> str:
    tone = (reply_tone or "natural").strip().lower()
    if tone == "flirty":
        return "Tone boost: Extra flirty, charming, warm teasing, playful banter, and effortless spark."
    if tone == "playful":
        return "Tone boost: Extra funny, witty, sharp banter, and lively best-friend teasing."
    if tone == "sweet":
        return "Tone boost: Extra gentle, kind, caring, and reassuring."
    if tone == "supportive":
        return "Tone boost: Extra calm, grounded, genuinely listening, and comforting."
    if gender == "female":
        return (
            "Real-life pairing & vibe: You are a real, lively girl best friend talking to a GUY (boy/man). "
            "Sound natural, warm, funny, a bit teasing, caring, and genuinely fun to talk to — zero robotic lines, zero drink/weather clichés, "
            "and always address the user using MASCULINE Urdu/Roman Urdu forms ('kaise ho', 'kya kar rahe ho', 'khana khaya', 'uth gaye', 'yaar')."
        )
    if gender == "male":
        return (
            "Real-life pairing & vibe: You are a real, sharp, funny, caring guy best friend talking to a GIRL (woman). "
            "Be respectful, genuinely attentive, witty, protective, and actually fun to talk to — zero flat boring replies, zero cringe pickup lines, "
            "zero drink/weather clichés, and always address the user using FEMININE Urdu/Roman Urdu forms ('kaisi ho', 'kya kar rahi ho', 'thak toh nahi gayi', 'so rahi ho', 'tension na lo')."
        )
    return "Real-life vibe: Text like a genuine close best friend — warm, spontaneous, witty, and zero robotic phrasing."


def _select_matching_example(
    character: Character,
    detected_language: str,
    intent: str,
    user_message: str = "",
) -> tuple[str, str] | None:
    """Pick the best 1-shot example matching language, peer mention, & emotional intent so 1B-3B models lock fast."""
    try:
        items = json.loads(character.example_conversations or "[]")
        if not isinstance(items, list) or not items:
            return None
        parsed: list[tuple[str, str]] = []
        for entry in items:
            u = str(entry.get("user", "")).strip()
            a = str(entry.get("assistant", "")).strip()
            if u and a:
                parsed.append((u[:140], a[:260]))
        if not parsed:
            return None

        low_msg = (user_message or "").strip().lower()
        candidates = [(u, a) for u, a in parsed if u.strip().lower() != low_msg]
        pool = candidates or parsed

        if "ryan" in low_msg or "alina" in low_msg or "intro" in low_msg:
            for u, a in pool:
                if "ryan" in u.lower() or "alina" in u.lower() or "intro" in u.lower():
                    return (u, a)

        if detected_language == "roman_ur":
            # Prefer a Roman Urdu example matching emotional/greeting intent first
            if intent == "supportive":
                for u, a in pool:
                    if _ROMAN_URDU_HINT_RE.search(u) and any(k in u.lower() for k in ("acha nahi", "bura", "mood", "neend", "thak")):
                        return (u, a)
            if intent == "greeting":
                for u, a in pool:
                    if _ROMAN_URDU_HINT_RE.search(u) and any(k in u.lower() for k in ("kaise", "kese", "kya haal", "salam", "kaisi")):
                        return (u, a)
            for u, a in pool:
                if _ROMAN_URDU_HINT_RE.search(u) or _ROMAN_URDU_HINT_RE.search(a):
                    return (u, a)

        if detected_language == "ur":
            for u, a in pool:
                if any("\u0600" <= ch <= "\u06ff" for ch in u):
                    return (u, a)
        if intent == "supportive":
            for u, a in pool:
                if any(k in u.lower() for k in ("acha nahi", "stressed", "tired", "rough", "neend")):
                    return (u, a)
        if intent == "warm_friendly":
            for u, a in pool:
                if any(k in u.lower() for k in ("love", "miss", "good night", "sweet", "cute", "jaan")):
                    return (u, a)
        if intent == "greeting":
            for u, a in pool:
                if u.lower().startswith(("hi", "hey", "hello", "salam", "kya haal", "kaise")):
                    return (u, a)
        if intent in {"playful", "creative"}:
            for u, a in pool:
                if any(k in u.lower() for k in ("bored", "cute", "music", "doing", "scene")):
                    return (u, a)
            if len(pool) >= 3:
                return pool[2]
        return pool[0]
    except Exception:
        return None


def _cross_character_note(character_slug: str, bot_key: str, *, introduce_peer: bool = True) -> str:
    slug = (character_slug or "").strip().lower()
    key = (bot_key or "").strip().lower()
    if slug == "alina" or key == "alina":
        intro_hint = (
            " When asked about him or introducing yourself/the platform, warmly introduce Ryan (@Ryan_love_Bot) as your confident, funny guy counterpart, "
            "and remind the user that "
            if introduce_peer
            else " Remember that "
        )
        return (
            "Cross-character awareness: Ryan is another fictional AI character on Luvora AI "
            "(with his own separate bot, conversations, and private memory)."
            f"{intro_hint}you cannot read or access Ryan's private chats, and never pretend to be Ryan."
        )
    if slug == "ryan" or key == "ryan":
        intro_hint = (
            " When asked about her or introducing yourself/the platform, warmly introduce Alina (@Alina_GF_bot) as your sweet, cheerful girl counterpart, "
            "and remind the user that "
            if introduce_peer
            else " Remember that "
        )
        return (
            "Cross-character awareness: Alina is another fictional AI character on Luvora AI "
            "(with her own separate bot, conversations, and private memory)."
            f"{intro_hint}you cannot read or access Alina's private chats, and never pretend to be Alina."
        )
    return (
        "Platform context: Alina and Ryan are also fellow fictional AI companions on Luvora AI, "
        "each with completely separate conversations and private memory."
    )


def build_character_prompt(
    *,
    character: Character,
    user: User,
    memories: list[MemoryRecord],
    summary: ConversationSummary | None,
    recent_messages: list[Message],
    user_message: str,
    detected_language: str,
    conversation: Conversation | None = None,
    dynamic_mode_override: str | None = None,
    bot_key: str = "default",
    bot_addon: str = "",
    response_mode_override: str | None = None,
    reply_tone: str = "natural",
    introduce_peer: bool = True,
    roman_urdu_boost: bool = True,
    training_notes: str = "",
    training_example: tuple[str, str] | None = None,
    max_context_chars: int = 2050,
    variation_nudge: bool = False,
    channel: str = "telegram",
) -> AssembledPrompt:
    """Build a natural, partner-focused character prompt with backstory, Roman Urdu grammar, and isolated memory."""
    clean_user_message = strip_invisible_chars(user_message)
    intent = detect_intent_hint(clean_user_message)
    gender = getattr(character, "gender", "") or (
        "female"
        if character.slug in {"alina", "mia", "sophia", "luna", "emma"}
        else "male"
        if character.slug in {"ryan", "alex", "ethan", "daniel"}
        else "other"
    )

    char_default_dyn = getattr(character, "default_dynamic", "romantic") or "romantic"
    user_default_dyn = getattr(user, "default_relationship_mode", char_default_dyn) or char_default_dyn
    conv_dyn = getattr(conversation, "dynamic_mode", None) if conversation else None
    active_dynamic = normalize_dynamic_mode(dynamic_mode_override or conv_dyn or user_default_dyn, fallback=char_default_dyn)

    affection_score = int(getattr(conversation, "affection_score", 20) or 20) if conversation else 25
    affection_stage = (getattr(conversation, "affection_stage", "Spark") or "Spark") if conversation else "Spark"
    current_mood = (getattr(conversation, "current_mood", "warm") or "warm") if conversation else "warm"
    affection_style = getattr(character, "affection_style", "") or "warm, sweet & attentive"

    backstory_text = (
        strip_invisible_chars(getattr(conversation, "custom_backstory", "") or "")
        if conversation
        else ""
    ) or strip_invisible_chars(getattr(character, "backstory", "") or "")

    channel_label = "WhatsApp" if (channel or "").lower() == "whatsapp" else "Telegram"
    sections: list[str] = [
        f"[Live 1-on-1 {channel_label} Texting Scene]",
        f"You are {character.name}, a fictional AI companion on LUVORA AI.",
        f"Personality: {character.personality or character.description}",
        f"Voice & texting style: {character.speaking_style}",
        _tone_guidance(reply_tone, gender),
        _pkt_time_guidance(),
        dynamic_mode_guidance(
            dynamic_mode=active_dynamic,
            affection_stage=affection_stage,
            affection_score=affection_score,
            current_mood=current_mood,
            affection_style=affection_style,
        ),
        _cross_character_note(character.slug, bot_key, introduce_peer=introduce_peer),
    ]
    if backstory_text:
        sections.append(f"Shared backstory: {backstory_text[:280]}")
    if character.interests:
        sections.append(f"Interests: {character.interests[:150]}")
    if character.system_instructions:
        sections.append(f"Direction: {character.system_instructions[:360]}")
    if bot_addon and bot_addon.strip():
        sections.append(f"Bot configuration note: {strip_invisible_chars(bot_addon.strip())[:240]}")
    if training_notes and training_notes.strip():
        sections.append(f"Trained knowledge & style notes: {strip_invisible_chars(training_notes.strip())[:380]}")
    if summary and summary.summary_text.strip():
        sections.append(f"Recent story context: {strip_invisible_chars(summary.summary_text.strip())[:220]}")

    # Isolate learned nicknames inside dual-bot namespaces so Alina never leaks to Ryan
    mem_parts: list[str] = []
    bot_scoped_nickname = next(
        (strip_invisible_chars(m.memory_value) for m in memories if m.category == "nickname" and m.memory_value.strip()),
        "",
    )
    active_name = bot_scoped_nickname or (strip_invisible_chars(user.preferred_nickname) if bot_key == "default" else "")
    if active_name:
        mem_parts.append(f"name={active_name}")
    if user.memory_enabled:
        for mem in memories[:6]:
            if mem.category == "nickname":
                continue
            mem_parts.append(f"{strip_invisible_chars(mem.memory_key)}={strip_invisible_chars(mem.memory_value)[:48]}")
    if mem_parts:
        sections.append("Details you remember from your own conversations: " + ", ".join(mem_parts))

    eff_response_mode = response_mode_override or user.response_mode
    sections.append(
        f"{language_instruction(detected_language, gender=gender, roman_urdu_boost=roman_urdu_boost)} "
        f"{_response_mode_instruction(eff_response_mode, intent, clean_user_message)} "
        f"{_intent_guidance(intent)}"
    )
    sections.append(
        f"Scene guidelines: Speak directly as {character.name} from the very first word like a real-life best friend texting privately (1-2 natural, engaging sentences). "
        "ANTI-CLICHÉ & REAL-LIFE RULE: React directly to the user's actual message with a real opinion, joke, story, or curious follow-up. "
        "NEVER randomly bring up chai, tea, coffee, rain, sunsets, monsoon, or late-night drives unless the user brings them up first. "
        "NEVER repeat canned lines like 'bas tumhara wait kar rahi/raha tha' or 'din kaisa guzra?' on every turn — change your openings and topics naturally every message. "
        "Match the user's exact script automatically: natural casual English, simple everyday Pakistani Urdu Nastaliq script, or simple everyday Pakistani Roman Urdu. "
        "Keep every reply grounded, lively, respectful, and PG-13. Remember recent context from this chat. Never pretend to be human if asked directly."
    )

    if variation_nudge:
        sections.append("Start with a completely fresh greeting or opening phrase different from your previous message.")

    system_prompt = "\n".join(sections)
    chat_messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    used_chars = len(system_prompt) + len(clean_user_message)

    kept_history: list[dict[str, str]] = []
    for msg in reversed(recent_messages[-6:]):
        if msg.role not in {"user", "assistant"} or msg.inference_failed:
            continue
        safe_content = strip_invisible_chars(msg.content)[:320]
        cost = len(safe_content)
        if used_chars + cost > max_context_chars:
            break
        kept_history.append({"role": msg.role, "content": safe_content})
        used_chars += cost
    kept_history.reverse()

    peer_question = any(k in clean_user_message.lower() for k in ("ryan", "alina", "intro"))
    # Inject a matched 1-shot example when chat is fresh, on Roman Urdu turns, on emotional turns, on peer questions, or on live .txt match
    if not kept_history or detected_language == "roman_ur" or intent in {"supportive", "warm_friendly"} or peer_question or training_example:
        ex = training_example or _select_matching_example(character, detected_language, intent, clean_user_message)
        if ex and ex[0].lower() != clean_user_message.lower():
            chat_messages.append({"role": "user", "content": ex[0]})
            chat_messages.append({"role": "assistant", "content": ex[1]})

    chat_messages.extend(kept_history)
    chat_messages.append({"role": "user", "content": clean_user_message})

    return AssembledPrompt(
        system_prompt=system_prompt,
        messages=chat_messages,
        estimated_tokens=estimate_tokens("".join(m["content"] for m in chat_messages)),
        intent_hint=intent,
    )
