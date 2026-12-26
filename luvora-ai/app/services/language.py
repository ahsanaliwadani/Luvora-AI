"""Language detection supporting English, Urdu (Nastaliq/Arabic script), and Roman Urdu."""

from __future__ import annotations

import re

_URDU_SCRIPT_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")

# High-signal everyday Roman Urdu vocabulary
_ROMAN_URDU_MARKERS = {
    "aap", "ap", "tum", "main", "mein", "hum", "kya", "kia", "kyun", "kaisa", "kaisi", "kaise",
    "hain", "hai", "hun", "hoon", "tha", "thi", "the", "nahi", "nahin", "nhi", "haan", "han",
    "acha", "accha", "theek", "thik", "shukriya", "meharbani", "salam", "assalam", "walaikum",
    "bahut", "bohat", "boht", "zyada", "thoda", "thora", "mera", "meri", "mere", "tera", "teri",
    "aapka", "aapki", "apna", "apni", "kuch", "sab", "yeh", "ye", "woh", "wo", "abhi", "phir",
    "kar", "karo", "karta", "karti", "karna", "raha", "rahi", "rahe", "batao", "bataen", "sunao",
    "madad", "dost", "yaar", "bhai", "behen", "waqt", "din", "raat", "zindagi", "dil", "khush",
    "pareshan", "samajh", "baat", "kaam", "ghar", "pani", "khana", "chalo", "zaroor", "bilkul",
}

_WORD_RE = re.compile(r"[a-zA-Z]+")


def detect_language(text: str, preferred: str = "auto") -> str:
    """Return 'en', 'ur', or 'roman_ur'."""
    if preferred in {"en", "ur", "roman_ur"}:
        return preferred

    sample = (text or "").strip()
    if not sample:
        return "en"

    urdu_chars = len(_URDU_SCRIPT_RE.findall(sample))
    if urdu_chars >= 2 or (sample and urdu_chars / max(len(sample), 1) > 0.2):
        return "ur"

    words = [w.lower() for w in _WORD_RE.findall(sample)]
    if not words:
        return "en"

    hits = sum(1 for w in words if w in _ROMAN_URDU_MARKERS)
    if hits >= 2 or (len(words) <= 4 and hits >= 1 and words[0] in {"salam", "assalam", "shukriya", "kya", "kaise", "acha", "theek"}):
        return "roman_ur"
    if len(words) >= 5 and (hits / len(words)) >= 0.22:
        return "roman_ur"

    return "en"


def language_display_name(code: str) -> str:
    return {
        "auto": "Auto-detect",
        "en": "English",
        "ur": "Urdu (اردو)",
        "roman_ur": "Roman Urdu",
    }.get(code, "English")


def language_instruction(code: str) -> str:
    if code == "ur":
        return "Reply naturally in Urdu (Nastaliq script, Arabic alphabet). Keep wording warm, expressive, and clear."
    if code == "roman_ur":
        return "Reply in natural everyday Roman Urdu (Urdu in English letters, like texting a close friend, e.g., 'Hey! Kaise ho? Aaj ka din kaisa raha?')."
    return "Reply naturally in warm, conversational English."
