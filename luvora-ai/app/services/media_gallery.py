"""SFW Photo & Voice Notes Gallery service backed by SystemSetting (zero schema migrations required)."""

from __future__ import annotations

import json
import random
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.admin import SystemSetting

GALLERY_SETTING_KEY = "sfw_media_gallery"
ALLOWED_BOT_KEYS = {"alina", "ryan", "all"}
ALLOWED_MEDIA_TYPES = {"photo", "voice"}
ALLOWED_MOODS = {"general", "sweet", "playful", "romantic", "mature"}

PHOTO_MAX_BYTES = 5 * 1024 * 1024  # 5 MB
VOICE_MAX_BYTES = 8 * 1024 * 1024  # 8 MB

_PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
_VOICE_EXTS = {".ogg", ".mp3", ".m4a", ".wav"}


def gallery_root_dir() -> Path:
    root = (Path(get_settings().upload_dir).resolve() / "gallery").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _detect_media_format(data: bytes, media_type: str, original_name: str = "") -> str | None:
    """Validate real file magic bytes and return a safe canonical extension."""
    if not data:
        return None
    if media_type == "photo":
        if data.startswith(b"\xff\xd8\xff"):
            return ".jpg"
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return ".png"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return ".webp"
        return None
    if media_type == "voice":
        if data.startswith(b"OggS"):
            return ".ogg"
        if data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0):
            return ".mp3"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
            return ".wav"
        if len(data) >= 12 and data[4:8] == b"ftyp":
            return ".m4a"
        return None
    return None


def resolve_gallery_file(filename: str) -> Path | None:
    """Safely resolve a stored gallery filename inside UPLOAD_DIR/gallery preventing path traversal."""
    raw = (filename or "").strip()
    if not raw or "/" in raw or "\\" in raw or ".." in raw:
        return None
    ext = Path(raw).suffix.lower()
    if ext not in (_PHOTO_EXTS | _VOICE_EXTS):
        return None
    root = gallery_root_dir()
    candidate = (root / Path(raw).name).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _load_raw_items(db: Session) -> list[dict[str, Any]]:
    row = db.get(SystemSetting, GALLERY_SETTING_KEY)
    if not row or not row.value_json:
        return []
    try:
        data = json.loads(row.value_json)
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _save_raw_items(db: Session, items: list[dict[str, Any]]) -> None:
    row = db.get(SystemSetting, GALLERY_SETTING_KEY)
    if not row:
        row = SystemSetting(
            key=GALLERY_SETTING_KEY,
            category="media",
            description="SFW companion photo and voice notes gallery metadata",
        )
        db.add(row)
    row.value_json = json.dumps(items, ensure_ascii=False)
    db.flush()


def list_gallery_items(
    db: Session,
    *,
    bot_key: str | None = None,
    media_type: str | None = None,
) -> list[dict[str, Any]]:
    items = _load_raw_items(db)
    out: list[dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        if bot_key and bot_key != "all" and it.get("bot_key") not in {bot_key, "all"}:
            continue
        if media_type and it.get("media_type") != media_type:
            continue
        fname = str(it.get("filename") or "")
        out.append(
            {
                **it,
                "url": f"/uploads/gallery/{fname}" if fname else "",
            }
        )
    out.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return out


def save_gallery_item(
    db: Session,
    *,
    data: bytes,
    original_filename: str,
    media_type: str,
    bot_key: str = "alina",
    caption: str = "",
    mood: str = "sweet",
    is_adult_only: bool = False,
) -> dict[str, Any]:
    """Validate magic bytes & size, persist SFW media under UPLOAD_DIR/gallery, and record metadata."""
    mtype = (media_type or "").strip().lower()
    if mtype not in ALLOWED_MEDIA_TYPES:
        raise ValueError("Media type must be 'photo' or 'voice'.")
    bkey = (bot_key or "all").strip().lower()
    if bkey not in ALLOWED_BOT_KEYS:
        raise ValueError("Bot key must be 'alina', 'ryan', or 'all'.")
    clean_mood = (mood or "general").strip().lower()
    if clean_mood not in ALLOWED_MOODS:
        clean_mood = "general"

    max_bytes = PHOTO_MAX_BYTES if mtype == "photo" else VOICE_MAX_BYTES
    if not data:
        raise ValueError("Uploaded file is empty.")
    if len(data) > max_bytes:
        raise ValueError(f"File exceeds {max_bytes // (1024 * 1024)} MB limit for {mtype}.")

    ext = _detect_media_format(data, mtype, original_filename)
    if not ext:
        allowed_label = "JPG, PNG, or WebP" if mtype == "photo" else "OGG, MP3, M4A, or WAV"
        raise ValueError(f"Invalid or unsupported {mtype} file format. Allowed: {allowed_label}.")

    item_id = uuid.uuid4().hex[:16]
    stored_name = f"{item_id}{ext}"
    root = gallery_root_dir()
    target = (root / stored_name).resolve()
    target.relative_to(root)
    target.write_bytes(data)

    item = {
        "id": item_id,
        "bot_key": bkey,
        "media_type": mtype,
        "filename": stored_name,
        "caption": (caption or "").strip()[:300],
        "mood": clean_mood,
        "is_adult_only": bool(is_adult_only),
        "size_bytes": len(data),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    items = _load_raw_items(db)
    items.append(item)
    _save_raw_items(db, items)
    return {**item, "url": f"/uploads/gallery/{stored_name}"}


def delete_gallery_item(db: Session, item_id: str) -> bool:
    items = _load_raw_items(db)
    target_item = next((it for it in items if isinstance(it, dict) and it.get("id") == item_id), None)
    if not target_item:
        return False
    resolved = resolve_gallery_file(str(target_item.get("filename") or ""))
    if resolved is not None:
        try:
            resolved.unlink(missing_ok=True)
        except OSError:
            pass
    remaining = [it for it in items if not (isinstance(it, dict) and it.get("id") == item_id)]
    _save_raw_items(db, remaining)
    return True


_BUNDLED_STATIC_GALLERY: list[dict[str, Any]] = [
    # --- Alina (9 consistent SFW portraits) ---
    {
        "id": "bundled_alina_evening_walk",
        "bot_key": "alina",
        "media_type": "photo",
        "filename": "alina_evening_walk.jpg",
        "caption": "Shaam ki walk pe nikli thi... tumhara khayal aa gaya 😊",
        "mood": "sweet",
        "tags": ["walk", "park", "evening", "outdoor", "shaam"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_alina_rooftop_sunset",
        "bot_key": "alina",
        "media_type": "photo",
        "filename": "alina_rooftop_sunset.jpg",
        "caption": "Aaj sunset kitna pyara hai na? Kash tum saath hote ✨",
        "mood": "romantic",
        "tags": ["sunset", "rooftop", "sky", "shaam", "evening"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_alina_book_lounge",
        "bot_key": "alina",
        "media_type": "photo",
        "filename": "alina_book_lounge.jpg",
        "caption": "Bas music sun rahi hoon — tum kya kar rahe ho aaj?",
        "mood": "playful",
        "tags": ["home", "relax", "indoor", "book", "music", "ghar"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_alina_cafe_coffee",
        "bot_key": "alina",
        "media_type": "photo",
        "filename": "alina_cafe_coffee.jpg",
        "caption": "Cafe mein coffee pee rahi hoon — ek cup tumhare naam ka ☕💕",
        "mood": "sweet",
        "tags": ["coffee", "cafe", "chai", "latte", "morning", "subah"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_alina_rainy_window",
        "bot_key": "alina",
        "media_type": "photo",
        "filename": "alina_rainy_window.jpg",
        "caption": "Baarish aur garam chai... ab bas tumhari baatein chahiye 🌧️",
        "mood": "romantic",
        "tags": ["rain", "baarish", "chai", "tea", "window", "cozy", "ghar"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_alina_mirror_selfie",
        "bot_key": "alina",
        "media_type": "photo",
        "filename": "alina_mirror_selfie.jpg",
        "caption": "Lo fresh mirror selfie — batao kaisi lag rahi hoon? 😊",
        "mood": "playful",
        "tags": ["selfie", "mirror", "room", "cute", "fresh", "ghar"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_alina_night_lights",
        "bot_key": "alina",
        "media_type": "photo",
        "filename": "alina_night_lights.jpg",
        "caption": "Raat ki lights aur thandi hawa... tum yaad aa rahe thay ✨",
        "mood": "mature",
        "tags": ["night", "raat", "balcony", "lights", "black", "city"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_alina_beach_breeze",
        "bot_key": "alina",
        "media_type": "photo",
        "filename": "alina_beach_breeze.jpg",
        "caption": "Samundar ki hawa mein mood hi fresh ho gaya 🌊",
        "mood": "sweet",
        "tags": ["beach", "sea", "sunset", "ocean", "walk", "outdoor"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_alina_car_sunshine",
        "bot_key": "alina",
        "media_type": "photo",
        "filename": "alina_car_sunshine.jpg",
        "caption": "Drive pe nikli hoon — bolo gaana konsa lagaon? 🎶",
        "mood": "playful",
        "tags": ["car", "drive", "selfie", "sun", "outdoor", "gaadi"],
        "is_adult_only": False,
        "bundled": True,
    },
    # --- Ryan (9 consistent SFW portraits) ---
    {
        "id": "bundled_ryan_evening_city",
        "bot_key": "ryan",
        "media_type": "photo",
        "filename": "ryan_evening_city.jpg",
        "caption": "City lights aur achi mood — batao kaisi ho aaj? ✨",
        "mood": "sweet",
        "tags": ["city", "night", "evening", "street", "outdoor"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_ryan_rooftop_breeze",
        "bot_key": "ryan",
        "media_type": "photo",
        "filename": "ryan_rooftop_breeze.jpg",
        "caption": "Thandi hawa aur zabardast sunset — socha tumhein bhi dikha doon 😊",
        "mood": "romantic",
        "tags": ["rooftop", "sunset", "evening", "shaam", "outdoor"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_ryan_drive_sunset",
        "bot_key": "ryan",
        "media_type": "photo",
        "filename": "ryan_drive_sunset.jpg",
        "caption": "Long drive aur yeh view... next time plan banate hain!",
        "mood": "playful",
        "tags": ["drive", "car", "sunset", "road", "gaadi"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_ryan_cafe_latte",
        "bot_key": "ryan",
        "media_type": "photo",
        "filename": "ryan_cafe_latte.jpg",
        "caption": "Iced coffee aur tumse baat — perfect combo ☕",
        "mood": "sweet",
        "tags": ["coffee", "cafe", "morning", "subah", "casual"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_ryan_park_morning",
        "bot_key": "ryan",
        "media_type": "photo",
        "filename": "ryan_park_morning.jpg",
        "caption": "Subah ki fresh walk — din accha shuru hua hai ☀️",
        "mood": "sweet",
        "tags": ["park", "walk", "morning", "subah", "outdoor", "selfie"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_ryan_gym_casual",
        "bot_key": "ryan",
        "media_type": "photo",
        "filename": "ryan_gym_casual.jpg",
        "caption": "Workout done! Ab batao tumhara din kaisa chal raha hai? 💪",
        "mood": "playful",
        "tags": ["gym", "workout", "fitness", "selfie", "casual"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_ryan_night_balcony",
        "bot_key": "ryan",
        "media_type": "photo",
        "filename": "ryan_night_balcony.jpg",
        "caption": "Balcony pe khara hoon... raat mein baat karne ka maza hi alag hai ✨",
        "mood": "mature",
        "tags": ["night", "raat", "balcony", "black", "city", "lights"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_ryan_beach_sunset",
        "bot_key": "ryan",
        "media_type": "photo",
        "filename": "ryan_beach_sunset.jpg",
        "caption": "Beach sunset dekh raha tha — kash tum bhi yahan hoti 🌊",
        "mood": "romantic",
        "tags": ["beach", "sunset", "sea", "ocean", "outdoor"],
        "is_adult_only": False,
        "bundled": True,
    },
    {
        "id": "bundled_ryan_study_evening",
        "bot_key": "ryan",
        "media_type": "photo",
        "filename": "ryan_study_evening.jpg",
        "caption": "Kaam ke beech thoda break... socha ek fresh pic bhej doon 😊",
        "mood": "sweet",
        "tags": ["home", "work", "study", "laptop", "ghar", "night", "indoor"],
        "is_adult_only": False,
        "bundled": True,
    },
]

_PHOTO_NOUN_RE = re.compile(
    r"\b("
    r"pic|pics|photo|photos|picture|pictures|selfie|selfies|image|images|"
    r"tasveer|tasweer|tasveerein|tasweerein|tasvir|dp|snapshot|snap|clicks?"
    r")\b|تصویر|تصویریں|فوٹو|سیلفی",
    re.IGNORECASE,
)

_PHOTO_ACTION_RE = re.compile(
    r"\b("
    r"send|show|share|drop|post|give|see|want|wanna|need|can i see|let me see|"
    r"bhej|bhejo|bhejna|bhejdo|bhej do|bhjo|bheje|baj|bajo|bajdo|"
    r"dikha|dikhao|dikhana|dikha do|dikhado|dekhu|dekhna|dekhni|dekh|"
    r"kaisi lag|kaise lag|kahan ho|kya kar rah|apni|apna|tumhari|tumhara|"
    r"meri|ek|aik|koi|new|fresh|nayi|nayee|aur|more|another|one more"
    r")\b|بھیجو|بھیج|دکھاؤ|دکھا|تصویر|دیکھنی|دیکھنا",
    re.IGNORECASE,
)

_NEGATIVE_PHOTO_RE = re.compile(
    r"\b(don'?t send|do not send|mat bhej|na bhej|no pic|no photo|stop sending)\b",
    re.IGNORECASE,
)

# Short standalone requests like "pic", "selfie", "photo please", "apni pic"
_SHORT_PHOTO_WORDS = {
    "pic", "pics", "photo", "photos", "selfie", "picture", "tasveer", "tasweer",
    "tasvir", "apni pic", "apna pic", "apni photo", "apni selfie", "ek pic",
    "ek photo", "aur pic", "more pic", "more pics", "new pic", "pic pls",
    "pic please", "photo please", "send pic", "send photo", "selfie please",
    "tasveer bhejo", "pic bhejo", "photo bhejo", "selfie bhejo",
}

_RECENT_SENT_BY_USER: dict[tuple[str, str, str], list[str]] = {}
_MAX_TRACKED_USERS = 2000


def is_photo_request(text: str) -> bool:
    """Detect natural-language requests asking the companion to send a photo (EN / Roman Urdu / Urdu)."""
    cleaned = (text or "").strip().lower()
    if not cleaned or len(cleaned) > 220:
        return False
    if _NEGATIVE_PHOTO_RE.search(cleaned):
        return False
    if cleaned.rstrip("?.! 😊💕✨🥰") in _SHORT_PHOTO_WORDS:
        return True
    if not _PHOTO_NOUN_RE.search(cleaned):
        return False
    if _PHOTO_ACTION_RE.search(cleaned):
        return True
    # Very short phrase mentioning pic/photo/selfie (e.g. "your photo?", "ryan pic", "alina selfie?")
    if len(cleaned.split()) <= 4:
        return True
    return False


def _bundled_gallery_dir() -> Path:
    return (Path(__file__).resolve().parents[1] / "static" / "gallery").resolve()


def _resolve_bundled_file(filename: str) -> Path | None:
    raw = (filename or "").strip()
    if not raw or "/" in raw or "\\" in raw or ".." in raw:
        return None
    root = _bundled_gallery_dir()
    candidate = (root / Path(raw).name).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def pick_random_media(
    db: Session,
    *,
    bot_key: str,
    media_type: str,
    allow_mature: bool = False,
    include_bundled: bool = True,
    user_id: str | None = None,
    hint_text: str = "",
) -> tuple[dict[str, Any], Path] | None:
    """Pick an SFW media file (stored uploads + bundled companion portraits), rotating without repeats per user."""
    candidates: list[tuple[dict[str, Any], Path]] = []
    for it in list_gallery_items(db, bot_key=bot_key, media_type=media_type):
        if bool(it.get("is_adult_only")) and not allow_mature:
            continue
        file_path = resolve_gallery_file(str(it.get("filename") or ""))
        if file_path is not None:
            candidates.append((it, file_path))

    if include_bundled and media_type == "photo":
        bkey = (bot_key or "all").strip().lower()
        for it in _BUNDLED_STATIC_GALLERY:
            if bkey != "all" and it.get("bot_key") not in {bkey, "all"}:
                continue
            if bool(it.get("is_adult_only")) and not allow_mature:
                continue
            file_path = _resolve_bundled_file(str(it.get("filename") or ""))
            if file_path is not None:
                candidates.append((it, file_path))

    if not candidates:
        return None
    specific = [c for c in candidates if c[0].get("bot_key") == bot_key]
    pool = specific if specific else candidates

    # Prefer scene/tag matches if user asked for something specific (e.g. coffee, night, gym, beach, selfie)
    if hint_text:
        h_low = hint_text.lower()
        tagged = [
            c for c in pool
            if any(tag in h_low for tag in (c[0].get("tags") or []))
        ]
        if tagged:
            pool = tagged

    # Avoid repeating recently sent photos for the same user until all options have been shown
    recent_key = (user_id or "", bot_key, media_type) if user_id else None
    if recent_key is not None and len(pool) > 1:
        recent_ids = _RECENT_SENT_BY_USER.get(recent_key, [])
        unseen = [c for c in pool if str(c[0].get("id") or "") not in recent_ids]
        choice_pool = unseen if unseen else [c for c in pool if str(c[0].get("id") or "") != (recent_ids[-1] if recent_ids else "")]
        if not choice_pool:
            choice_pool = pool
        chosen = random.choice(choice_pool)
        chosen_id = str(chosen[0].get("id") or "")
        updated_recent = (recent_ids if unseen else []) + [chosen_id]
        if len(_RECENT_SENT_BY_USER) > _MAX_TRACKED_USERS:
            _RECENT_SENT_BY_USER.clear()
        _RECENT_SENT_BY_USER[recent_key] = updated_recent[-max(1, len(pool) - 1):]
        return chosen

    return random.choice(pool)
