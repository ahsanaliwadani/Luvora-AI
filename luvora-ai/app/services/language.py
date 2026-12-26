"""Language detection supporting English, Urdu (Nastaliq/Arabic script), and Roman Urdu."""

from __future__ import annotations

import re

_URDU_SCRIPT_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")

# High-signal everyday Roman Urdu vocabulary (Pakistan / Urdu-in-Latin texting)
_ROMAN_URDU_MARKERS = {
    "aap", "ap", "apko", "aapko", "apka", "aapka", "aapki", "apna", "apni", "apne",
    "tum", "tumhe", "tumhain", "tumhara", "tumhari", "tumhare", "tumse", "tu", "tera", "teri", "tere",
    "main", "mein", "mujhe", "mujhko", "mujhse", "mera", "meri", "mere", "hum", "hm", "hamara", "humara",
    "kya", "kia", "kiya", "kyun", "q", "kaisa", "kaisi", "kaise", "kese", "kesy", "kaun", "kon", "kab", "kb",
    "kahan", "kidhar", "haal", "hal", "scene", "hain", "hein", "hai", "hy", "hun", "hoon", "hu", "ho",
    "tha", "thi", "the", "thy", "nahi", "nahin", "nhi", "nai", "na", "mat", "haan", "han", "hanji", "ji",
    "acha", "accha", "theek", "thik", "shukriya", "meharbani", "salam", "assalam", "walaikum", "aoa",
    "bahut", "bohat", "boht", "bht", "zyada", "zada", "thoda", "thora", "kuch", "sab", "koi",
    "yeh", "ye", "woh", "wo", "abhi", "abi", "phir", "phr", "wese", "waise", "waqai", "sachi", "sach",
    "kar", "karo", "kro", "karta", "karti", "karna", "krna", "kr", "ki", "raha", "rha", "rahi", "rhi", "rahe", "rhe",
    "batao", "btao", "btana", "bata", "bataen", "sunao", "suno", "sun", "aao", "jao", "chalo", "choro", "chhor",
    "dost", "yaar", "yar", "bhai", "behen", "jaan", "janu", "jaaneman", "shona", "pyar", "pyaar", "pyari", "pyara",
    "waqt", "din", "raat", "subah", "sham", "zindagi", "dil", "khush", "pareshan", "udaas", "udas", "akela", "akele",
    "samajh", "baat", "baatein", "kaam", "ghar", "pani", "khana", "chai", "neend", "thak", "thaka", "thaki",
    "mazak", "mazaak", "maza", "pagal", "yaad", "soch", "dua", "allah", "inshallah", "mashaallah", "shukar",
    "zaroor", "bilkul", "lekin", "magar", "toh", "bhi", "bi", "hogaya", "hogya", "gaya", "gayi", "gyi", "rehta", "rehti",
    # Pakistani SMS slang & shorthand
    "hru", "kkrh", "kkry", "thk", "bt", "msla", "masla", "sahi", "ha", "kasi", "kasa", "jan", "slm", "hlw",
    "kdr", "khy", "wth", "krty", "krti", "krte", "hr", "bht", "axha", "acha", "okh", "yr", "bby", "nh", "hn", "g",
}

_SMS_SLANG_TRIGGERS = {
    "salam", "assalam", "aoa", "slm", "shukriya", "kya", "kia", "kiya", "kaise", "kese",
    "kaisi", "kasi", "kasa", "acha", "accha", "axha", "theek", "thik", "thk", "haan",
    "hanji", "suno", "batao", "btao", "yaar", "yar", "yr", "jaan", "jan", "janu", "neend",
    "khana", "kkrh", "hru", "msla", "masla", "kdr",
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
    if hits >= 2 or (
        len(words) <= 4
        and hits >= 1
        and any(w in _SMS_SLANG_TRIGGERS for w in words)
    ):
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


def language_instruction(code: str, *, gender: str = "other", roman_urdu_boost: bool = True) -> str:
    if code == "ur":
        gender_ur = (
            "Use feminine Urdu verbs ('کر رہی ہوں', 'سوچ رہی تھی', 'ٹھیک ہوں'). "
            if gender == "female"
            else "Use masculine Urdu verbs ('کر رہا ہوں', 'سوچ رہا تھا', 'ٹھیک ہوں'). "
            if gender == "male"
            else ""
        )
        return (
            "Reply naturally in simple, everyday Pakistani Urdu Nastaliq script (اردو نستعلیق). "
            f"{gender_ur}"
            "Do NOT use formal Hindi/Sanskrit words (jeevan, samay, dhyan, dukh, watan, nihal) or poetic filler. "
            "Keep your tone warm, friendly, and conversational in 1-2 short sentences."
        )
    if code == "roman_ur":
        if gender == "female":
            grammar = "Use natural female Urdu grammar ('kar rahi hoon', 'sun rahi hoon', 'soch rahi thi', 'theek hoon'). "
            sample = "e.g., 'Main bilkul theek hoon, bas tumhara wait kar rahi thi — tum sunao?'"
        elif gender == "male":
            grammar = "Use natural male Urdu grammar ('kar raha hoon', 'sun raha hoon', 'soch raha tha', 'theek hoon'). "
            sample = "e.g., 'Main bilkul theek hoon, bas abhi tumhe hi yaad kar raha tha — tum sunao?'"
        else:
            grammar = ""
            sample = "e.g., 'Main theek hoon, tum sunao kaise ho?'"
        boost = (
            "Reply in simple, natural everyday Pakistani Roman Urdu using English letters. "
            "SMS slang glossary: hru = how are you, kkrh = kya kar rahi/rahe ho, thk = theek, bt kro = baat karo, msla = masla, jan = jaan, sahi ha = sahi hai. "
            if roman_urdu_boost
            else "Reply in simple everyday Pakistani Roman Urdu. "
        )
        return (
            f"{boost}{grammar}"
            "Strictly avoid formal Hindi/Sanskrit words (jeevan, samay, dhyan, dukh, watan, nihal) or robotic AI disclaimers. "
            f"Keep replies short (1-2 warm texting sentences, {sample})."
        )
    return (
        "Reply in natural, casual conversational English. "
        "Keep it short (1-2 sentences max), warm, expressive, and human."
    )
