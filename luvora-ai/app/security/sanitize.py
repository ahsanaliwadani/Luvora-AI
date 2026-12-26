"""Log redaction, invisible-char normalization, prompt-injection defense, and content safety helpers."""

from __future__ import annotations

import logging
import re
import unicodedata

# Zero-width & bidi control characters frequently abused to bypass prompt filters
_INVISIBLE_CHARS_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u00ad]")

# Patterns that must never appear in logs, outputs, or automatic memory
_BOT_TOKEN_RE = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b")
_GROQ_KEY_RE = re.compile(r"\bgsk_[A-Za-z0-9_-]{12,}\b")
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
    """Scrub bot tokens, Groq API keys, bearer tokens, and secret assignments from log strings."""
    if not text:
        return ""
    cleaned = _BOT_TOKEN_RE.sub("[REDACTED_BOT_TOKEN]", text)
    cleaned = _GROQ_KEY_RE.sub("[REDACTED_GROQ_KEY]", cleaned)
    cleaned = _BEARER_RE.sub(r"\1[REDACTED_TOKEN]", cleaned)
    cleaned = _SECRET_KV_RE.sub(lambda m: f"{m.group(1)}=[REDACTED]", cleaned)
    return cleaned


# Verbatim robotic support-bot & assistant clichés stripped cleanly from small local model outputs
_ROBOTIC_PREFIX_RE = re.compile(
    r"^(?:as an ai(?: language model)?[,.!\s]+|certainly[!.,\s]+|of course[!.,\s]+(?=(?:i|here))|sure[,!.\s]+here(?:'s| is)\b[^:\n]*:\s*|(?:oh|hi there)[,!.\s]+it (?:looks|seems) like you might have (?:written|typed|made)[^.?!\n]*[.?!]\s*)",
    re.IGNORECASE | re.MULTILINE,
)
_ASSISTANT_SENTENCE_RE = re.compile(
    r"(?:^|\s+)(?:"
    r"how (?:can|may|could) i (?:help|assist)(?: you)?(?: today| right now)?[?!.]*"
    r"|what can i (?:help|assist)(?: you)? with(?: today)?[?!.]*"
    r"|is there anything else i can (?:help|assist|do)(?: for)?(?: you)?(?: with)?(?: today)?[?!.]*"
    r"|let me know (?:if|how) (?:i can help|you need anything else)[^.?!\n]*[.?!]*"
    r"|i(?:'m| am) here to (?:help|assist)(?: you)?(?: with anything)?[^.?!\n]*[.?!]*"
    r"|i(?:'m| am) always here if you need anything[^.?!\n]*[.?!]*"
    r"|feel free to (?:ask|share|tell me)[^.?!\n]*[.?!]*"
    r"|ready to (?:share something about your day|start a new conversation)[^.?!\n]*[.?!]*"
    r"|how about we start a new conversation[?!.]*"
    r"|how about i say [\"']hello[\"'][^.?!\n]*[.?!]*"
    r"|what would you like to talk about today[?!.]*"
    r"|happy to help[!.]*"
    r")",
    re.IGNORECASE,
)
_MD_HEADING_RE = re.compile(r"^#{1,4}\s+", re.MULTILINE)
_LEAKED_LINE_RE = re.compile(
    r"^\s*(?:RULES|SYSTEM|INSTRUCTIONS|GUIDELINES|NOTE|SMS\s+slang\s+glossary|Local\s+time\s+vibe|Scene\s+guidelines|User|Assistant|Alina|Ryan)\s*:\s*.*$",
    re.IGNORECASE,
)
_LEAKED_SPEAKER_PREFIX_RE = re.compile(r"^\s*(?:Alina|Ryan|Assistant)\s*:\s*", re.IGNORECASE)
_LEAKED_SENTENCE_RE = re.compile(
    r"(?:^|\s+)(?:"
    r"reply\s+(?:in|with)\s+1[\s\-–]+2\s+(?:short\s+)?(?:warm\s+)?(?:text(?:ing)?\s+)?sentences[^.?!\n]*[.?!]*"
    r"|keep\s+(?:it|replies|every\s+reply)\s+(?:short|grounded)[^.?!\n]*[.?!]*"
    r"|match\s+the\s+user'?s\s+exact\s+(?:script|language)[^.?!\n]*[.?!]*"
    r"|warm\s+and\s+human[\-\s]?like[^.?!\n]*[.?!]*"
    r"|never\s+pretend\s+to\s+be\s+human[^.?!\n]*[.?!]*"
    r"|sms\s+slang\s+glossary\s*:[^\n]*"
    r")",
    re.IGNORECASE,
)


def sanitize_model_output(text: str) -> str:
    """Scrub accidental credentials, LLM control tags, leaked prompt instructions, headings, and assistant clichés."""
    cleaned = redact_secrets(strip_invisible_chars(text or ""))
    cleaned = _CONTROL_TAG_RE.sub("", cleaned).strip()
    cleaned = _MD_HEADING_RE.sub("", cleaned).strip()

    # Drop any full line that echoes system rules or speaker transcript markers
    kept_lines: list[str] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _LEAKED_SPEAKER_PREFIX_RE.match(line):
            line = _LEAKED_SPEAKER_PREFIX_RE.sub("", line).strip()
            if not line:
                continue
        elif _LEAKED_LINE_RE.match(line):
            continue
        stripped_line = _ROBOTIC_PREFIX_RE.sub("", line).strip()
        if stripped_line:
            line = stripped_line
        kept_lines.append(line)
    if kept_lines:
        cleaned = " ".join(kept_lines).strip()

    candidate = _ROBOTIC_PREFIX_RE.sub("", cleaned).strip()
    if candidate:
        cleaned = candidate
    cleaned = re.sub(r"(?:^|\s+)as an ai(?: language model)?[,.!\s]+", " ", cleaned, flags=re.IGNORECASE).strip()
    no_leak = _LEAKED_SENTENCE_RE.sub("", cleaned).strip()
    if no_leak:
        cleaned = no_leak
    stripped = _ASSISTANT_SENTENCE_RE.sub("", cleaned).strip()
    if stripped:
        cleaned = stripped
    # Remove any dangling double spaces or stray trailing punctuation
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    return cleaned


def is_repetitive_reply(candidate: str, previous_replies: list[str], *, threshold: float = 0.68) -> bool:
    """Detect verbatim repeated replies or high token overlap against recent assistant turns."""
    norm = lambda s: re.findall(r"[a-z0-9\u0600-\u06ff]+", strip_invisible_chars(s or "").lower())
    cand_tokens = norm(candidate)
    if len(cand_tokens) < 3:
        return False
    cand_set = set(cand_tokens)
    cand_flat = " ".join(cand_tokens)
    for prev in previous_replies[-3:]:
        prev_tokens = norm(prev)
        if not prev_tokens:
            continue
        prev_flat = " ".join(prev_tokens)
        if cand_flat == prev_flat:
            return True
        prev_set = set(prev_tokens)
        jaccard = len(cand_set & prev_set) / max(len(cand_set | prev_set), 1)
        if jaccard >= threshold:
            return True
        if len(cand_tokens) >= 5 and len(prev_tokens) >= 5 and cand_tokens[:5] == prev_tokens[:5]:
            return True
    return False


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
    """Lightweight zero-RAM intent classifier guiding small quantized models across EN/UR/Roman Urdu."""
    low = strip_invisible_chars(text or "").lower().strip()
    if not low:
        return "general"
    if re.search(
        r"\b(sad|stressed|anxious|tired|exhausted|worried|upset|tension|pareshan|udaas|udas|lonely|akela|rough day|bad day|mood off|mood kharab|acha nahi|bura din|thak|bura laga|mushkil|neend nahi|dil bhari|sar dard)\b",
        low,
    ):
        return "supportive"
    if re.search(r"\b(joke|funny|laugh|mazaak|mazak|hasao|bore|bored|bor ho|entertain|kya scene|kya chal raha)\b", low):
        return "playful"
    if re.search(r"\b(code|python|bug|error|script|linux|server|api|sql|how to|explain|sikhao)\b", low):
        return "structured_help"
    if re.search(r"\b(story|idea|brainstorm|poem|creative|kahani|design|dream|imagine)\b", low):
        return "creative"
    if re.search(r"\b(my love|love you|luv u|i love u|janu|jaan|jaaneman|shona|babu|baby|babe|sweetheart|dear|miss you|miss u|yaad aa|bohat yaad|cutie|pyare|pyari|dost|yaar|good night|gn|sweet dreams|hug|kiss)\b", low):
        return "warm_friendly"
    if re.search(r"^(hi+|hlo+|helo+|heloi+|hello+|hey+|heyy+|salam|assalam|aoa|yo|good morning|gm|good evening|kya haal|kiya haal|kaise ho|kese ho|kaisi ho)\b", low):
        return "greeting"
    if re.search(r"^(ok+|okay|hmm+|hm+|acha|accha|haan|han|hanji|yes|yep|nope|nah|k|lol|haha+)\W*$", low):
        return "casual_short"
    if re.search(r"^[?\.!,\s]{1,12}$", low):
        return "unclear"
    return "general"


def safe_truncate(text: str, max_len: int = 2000) -> str:
    value = strip_invisible_chars(text or "").strip()
    if len(value) <= max_len:
        return value
    return value[: max_len - 1] + "…"
