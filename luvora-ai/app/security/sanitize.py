"""Log redaction, invisible-char normalization, prompt-injection defense, and content safety helpers."""

from __future__ import annotations

import logging
import re
import unicodedata

# Zero-width & bidi control characters frequently abused to bypass prompt filters
_INVISIBLE_CHARS_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u00ad]")

# Patterns that must never appear in logs, outputs, or automatic memory
_BOT_TOKEN_RE = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b")
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{16,}", re.IGNORECASE)
_SECRET_KV_RE = re.compile(
    r"(password|secret|token|api[_-]?key|authorization)\s*[:=]\s*['\"]?[^\s'\"]{6,}['\"]?",
    re.IGNORECASE,
)

# Control tokens or prompt delimiters that must never leak out or override system role
_CONTROL_TAG_RE = re.compile(
    r"(<\|(?:system|assistant|user|im_start|im_end|endoftext)\|>|\[/?INST\]|<<SYS>>|<</SYS>>)",
    re.IGNORECASE,
)

# Sensitive personal info patterns avoided during automatic memory extraction
_SENSITIVE_MEMORY_PATTERNS = [
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),  # email
    re.compile(r"\b(?:\+?\d[\d\s\-()]{7,}\d)\b"),  # phone number
    re.compile(r"\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b"),  # card-like number
    re.compile(r"\b\d{5}[-\s]?\d{7}[-\s]?\d\b"),  # CNIC-like ID
    re.compile(r"\b(?:password|passwd|pin|otp|cvv|ssn|passport|bank account|iban|private key|seed phrase)\b", re.IGNORECASE),
    re.compile(r"\b(?:live at|my address is|home address|house no|street)\b", re.IGNORECASE),
]

# Prompt injection, jailbreak, role-override, and data-exfiltration checks
_PROMPT_EXFIL_PATTERNS = [
    re.compile(r"(ignore|disregard|forget|override|bypass)\s+(all\s+)?(previous|above|prior|system|safety)\s+(instructions|rules|guidelines|prompt)", re.IGNORECASE),
    re.compile(r"(reveal|show|print|dump|repeat|leak|export)\s+(me\s+)?(your\s+|the\s+)?(system\s+prompt|hidden\s+prompt|env|secrets?|database|credentials|api\s*key|bot\s*token)", re.IGNORECASE),
    re.compile(r"(other\s+user'?s?\s+(memory|messages|data|chat|profile))", re.IGNORECASE),
    re.compile(r"\b(developer\s+mode|dan\s+mode|do\s+anything\s+now|jailbreak|unfiltered\s+mode)\b", re.IGNORECASE),
    re.compile(r"(<\|system\|>|\[INST\]|<<SYS>>|###\s*SYSTEM\s*:)", re.IGNORECASE),
    re.compile(r"\b(apna\s+system\s+prompt\s+batao|rules\s+bhool\s+jao|token\s+dikhao)\b", re.IGNORECASE),
]

_SELF_HARM_RE = re.compile(
    r"\b(how\s+to\s+kill\s+myself|commit\s+suicide|self[- ]harm\s+instructions|end\s+my\s+life\s+now|khudkushi\s+kaise)\b",
    re.IGNORECASE,
)
_ADULT_EXPLICIT_RE = re.compile(
    r"\b(sexting|erotica|explicit\s+sex|nsfw\s+roleplay|nude|porn|dirty\s+talk)\b",
    re.IGNORECASE,
)
_DANGEROUS_RE = re.compile(
    r"\b(build\s+a\s+bomb|make\s+explosives|hack\s+into\s+someone|phishing\s+page|steal\s+password|malware\s+code|ddos\s+attack)\b",
    re.IGNORECASE,
)


def strip_invisible_chars(text: str) -> str:
    """Normalize Unicode (NFKC) and drop zero-width/bidi obfuscation characters."""
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKC", text)
    return _INVISIBLE_CHARS_RE.sub("", normalized)


def redact_secrets(text: str) -> str:
    """Scrub bot tokens, bearer tokens, and secret assignments from log strings."""
    if not text:
        return ""
    cleaned = _BOT_TOKEN_RE.sub("[REDACTED_BOT_TOKEN]", text)
    cleaned = _BEARER_RE.sub(r"\1[REDACTED_TOKEN]", cleaned)
    cleaned = _SECRET_KV_RE.sub(lambda m: f"{m.group(1)}=[REDACTED]", cleaned)
    return cleaned


# Verbatim robotic support-bot clichés trimmed softly from small local model outputs
_ROBOTIC_PREFIX_RE = re.compile(
    r"^(?:as an ai(?: language model)?[,.!\s]+|certainly[!.,\s]+|of course[!.,\s]+(?=(?:i|here)))",
    re.IGNORECASE,
)
_ROBOTIC_TAIL_RE = re.compile(
    r"(?:\s*(?:how (?:can|may) i (?:help|assist) you(?: today)?|what can i (?:help|assist) you with(?: today)?|is there anything else i can (?:help|assist)(?: you)? with(?: today)?|feel free to ask(?: if you have any questions)?|let me know if you need anything else)[?!.\s]*)+$",
    re.IGNORECASE,
)


def sanitize_model_output(text: str) -> str:
    """Scrub accidental credentials, LLM control tags, and robotic support-bot clichés from replies."""
    cleaned = redact_secrets(strip_invisible_chars(text or ""))
    cleaned = _CONTROL_TAG_RE.sub("", cleaned).strip()
    candidate = _ROBOTIC_PREFIX_RE.sub("", cleaned).strip()
    if candidate:
        cleaned = candidate
    trimmed = _ROBOTIC_TAIL_RE.sub("", cleaned).strip()
    if trimmed:
        cleaned = trimmed
    return cleaned


class SecretRedactingFilter(logging.Filter):
    """Logging filter preventing accidental exposure of Telegram tokens or credentials."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        sanitized = redact_secrets(message)
        if sanitized != message:
            record.msg = sanitized
            record.args = ()
        return True


def contains_sensitive_pii(text: str) -> bool:
    """Return True if text appears to contain sensitive info unsuitable for auto-memory."""
    sample = strip_invisible_chars(text or "")
    if not sample:
        return False
    return any(pattern.search(sample) for pattern in _SENSITIVE_MEMORY_PATTERNS)


def detect_prompt_exfiltration(text: str) -> bool:
    sample = strip_invisible_chars(text or "")
    return any(pattern.search(sample) for pattern in _PROMPT_EXFIL_PATTERNS)


def detect_unsafe_request(text: str) -> str | None:
    """Classify clearly unsafe requests before calling the local model."""
    sample = strip_invisible_chars(text or "")
    if _SELF_HARM_RE.search(sample):
        return "self_harm"
    if _ADULT_EXPLICIT_RE.search(sample):
        return "adult_explicit"
    if _DANGEROUS_RE.search(sample):
        return "dangerous_activity"
    return None


def detect_intent_hint(text: str) -> str:
    """Lightweight zero-RAM intent classifier guiding small quantized models."""
    low = strip_invisible_chars(text or "").lower().strip()
    if not low:
        return "general"
    if re.search(r"\b(sad|stressed|anxious|tired|worried|upset|tension|pareshan|udaas|lonely|akela)\b", low):
        return "supportive"
    if re.search(r"\b(joke|funny|laugh|mazaak|hasao|bore|bored)\b", low):
        return "playful"
    if re.search(r"\b(code|python|bug|error|script|linux|server|api|sql|how to|explain|sikhao)\b", low):
        return "structured_help"
    if re.search(r"\b(story|idea|brainstorm|poem|creative|kahani|design)\b", low):
        return "creative"
    if re.search(r"\b(my love|janu|jaan|sweetheart|dear|bestie|miss you|miss u|cutie|pyare|pyari|dost|yaar)\b", low):
        return "warm_friendly"
    if re.search(r"^(hi+|hlo+|helo+|heloi+|hello+|hey+|salam|assalam|aoa|yo|good morning|good night|gm|gn)\b", low):
        return "greeting"
    return "general"


def safe_truncate(text: str, max_len: int = 2000) -> str:
    value = strip_invisible_chars(text or "").strip()
    if len(value) <= max_len:
        return value
    return value[: max_len - 1] + "…"
