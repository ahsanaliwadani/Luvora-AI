"""Real-time Date-of-Birth 18+ age verification gate stored in existing UserPreference rows (no schema migration required)."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User, UserPreference

_PREF_VERIFIED = "age_verified"
_PREF_DOB = "age_verified_dob"
_PREF_VERIFIED_AT = "age_verified_at"
_PREF_DENIED = "age_denied_under18"
_PREF_SOURCE = "age_verify_source"

_ISO_RE = re.compile(r"^(\d{4})[-/\.](\d{1,2})[-/\.](\d{1,2})$")
_DMY_RE = re.compile(r"^(\d{1,2})[-/\.](\d{1,2})[-/\.](\d{4})$")


def _get_pref(db: Session, user_id: str, key: str) -> str:
    row = db.scalar(
        select(UserPreference).where(
            UserPreference.user_id == user_id,
            UserPreference.character_id.is_(None),
            UserPreference.pref_key == key,
        )
    )
    return (row.pref_value or "").strip() if row else ""


def _set_pref(db: Session, user_id: str, key: str, value: str) -> None:
    row = db.scalar(
        select(UserPreference).where(
            UserPreference.user_id == user_id,
            UserPreference.character_id.is_(None),
            UserPreference.pref_key == key,
        )
    )
    if row:
        row.pref_value = str(value)
    else:
        db.add(
            UserPreference(
                user_id=user_id,
                character_id=None,
                pref_key=key,
                pref_value=str(value),
            )
        )


def parse_dob(raw_text: str) -> date | None:
    """Parse DD-MM-YYYY, DD/MM/YYYY, YYYY-MM-DD, or YYYY/MM/DD into a valid date."""
    text = (raw_text or "").strip()
    if not text:
        return None
    m_iso = _ISO_RE.match(text)
    if m_iso:
        year, month, day = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
    else:
        m_dmy = _DMY_RE.match(text)
        if not m_dmy:
            return None
        day, month, year = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
    if year < 1900 or year > date.today().year:
        return None
    try:
        dob = date(year, month, day)
    except ValueError:
        return None
    if dob > date.today():
        return None
    return dob


def calculate_age(dob: date, today: date | None = None) -> int:
    ref = today or date.today()
    years = ref.year - dob.year
    if (ref.month, ref.day) < (dob.month, dob.day):
        years -= 1
    return years


def get_age_verification_status(db: Session, user_id: str) -> dict[str, Any]:
    verified = _get_pref(db, user_id, _PREF_VERIFIED).lower() == "true"
    denied = _get_pref(db, user_id, _PREF_DENIED).lower() == "true"
    dob_str = _get_pref(db, user_id, _PREF_DOB)
    verified_at = _get_pref(db, user_id, _PREF_VERIFIED_AT)
    source = _get_pref(db, user_id, _PREF_SOURCE)
    age: int | None = None
    if dob_str:
        parsed = parse_dob(dob_str)
        if parsed:
            age = calculate_age(parsed)
            if age < 18:
                verified = False
    return {
        "verified": bool(verified and not denied),
        "under_18_blocked": denied,
        "age": age,
        "dob": dob_str,
        "verified_at": verified_at,
        "source": source or ("self_dob" if dob_str else "none"),
    }


def is_age_verified(db: Session, user_id: str) -> bool:
    return bool(get_age_verification_status(db, user_id)["verified"])


def verify_user_dob(
    db: Session,
    user_id: str,
    raw_dob: str,
    *,
    source: str = "self_dob",
) -> dict[str, Any]:
    """Verify a user's self-declared Date of Birth against the 18+ threshold."""
    dob = parse_dob(raw_dob)
    if dob is None:
        return {
            "ok": False,
            "error": "invalid_dob",
            "message": "Invalid date format. Please send your birth date as DD-MM-YYYY (e.g., 15-08-2002) or YYYY-MM-DD.",
        }

    current_status = get_age_verification_status(db, user_id)
    if current_status["under_18_blocked"] and source != "admin":
        return {
            "ok": False,
            "verified": False,
            "under_18_blocked": True,
            "message": (
                "18+ Mature Romance mode is restricted because this account is marked under 18. "
                "You can keep chatting safely in Friendly, Playful, or Deep modes."
            ),
        }

    age = calculate_age(dob)
    now_iso = datetime.now(timezone.utc).isoformat()
    _set_pref(db, user_id, _PREF_DOB, dob.isoformat())
    _set_pref(db, user_id, _PREF_SOURCE, source)

    if age >= 18:
        _set_pref(db, user_id, _PREF_VERIFIED, "true")
        _set_pref(db, user_id, _PREF_DENIED, "false")
        _set_pref(db, user_id, _PREF_VERIFIED_AT, now_iso)
        db.flush()
        return {
            "ok": True,
            "verified": True,
            "under_18_blocked": False,
            "age": age,
            "message": (
                f"Age verified ({age}+). Mature Romance (18+) mode is now unlocked! "
                "Switch anytime with /vibe mature (flirty & romantic vibe, strictly non-explicit)."
            ),
        }

    _set_pref(db, user_id, _PREF_VERIFIED, "false")
    _set_pref(db, user_id, _PREF_DENIED, "true")
    _set_pref(db, user_id, _PREF_VERIFIED_AT, now_iso)
    user = db.get(User, user_id)
    if user and getattr(user, "default_relationship_mode", "") == "mature":
        user.default_relationship_mode = "friendly"
    db.flush()
    return {
        "ok": True,
        "verified": False,
        "under_18_blocked": True,
        "age": age,
        "message": (
            "18+ Mature Romance mode requires being 18 or older, so it has been locked on this account. "
            "You can continue enjoying Friendly, Playful, and Deep conversations!"
        ),
    }


def admin_set_age_verification(db: Session, user_id: str, action: str) -> dict[str, Any]:
    """Admin action: 'verify' | 'reset' | 'block'."""
    act = (action or "").strip().lower()
    now_iso = datetime.now(timezone.utc).isoformat()
    user = db.get(User, user_id)
    if not user:
        raise ValueError("User not found.")

    if act == "verify":
        _set_pref(db, user_id, _PREF_VERIFIED, "true")
        _set_pref(db, user_id, _PREF_DENIED, "false")
        _set_pref(db, user_id, _PREF_VERIFIED_AT, now_iso)
        _set_pref(db, user_id, _PREF_SOURCE, "admin")
    elif act == "block":
        _set_pref(db, user_id, _PREF_VERIFIED, "false")
        _set_pref(db, user_id, _PREF_DENIED, "true")
        _set_pref(db, user_id, _PREF_VERIFIED_AT, now_iso)
        _set_pref(db, user_id, _PREF_SOURCE, "admin")
        if getattr(user, "default_relationship_mode", "") == "mature":
            user.default_relationship_mode = "friendly"
    elif act == "reset":
        _set_pref(db, user_id, _PREF_VERIFIED, "false")
        _set_pref(db, user_id, _PREF_DENIED, "false")
        _set_pref(db, user_id, _PREF_DOB, "")
        _set_pref(db, user_id, _PREF_VERIFIED_AT, "")
        _set_pref(db, user_id, _PREF_SOURCE, "admin_reset")
        if getattr(user, "default_relationship_mode", "") == "mature":
            user.default_relationship_mode = "romantic"
    else:
        raise ValueError("Invalid action. Use 'verify', 'reset', or 'block'.")

    db.flush()
    return get_age_verification_status(db, user_id)
