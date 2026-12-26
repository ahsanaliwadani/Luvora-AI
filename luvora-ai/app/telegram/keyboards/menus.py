"""Inline and reply keyboard builders for Luvora AI Telegram bot."""

from __future__ import annotations

from math import ceil

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup

from app.models.character import Character

PAGE_SIZE = 4


def main_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            ["Characters", "Settings"],
            ["Profile", "Fresh Chat"],
        ],
        resize_keyboard=True,
        input_field_placeholder="Say hey...",
    )


def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Characters", callback_data="menu:characters:0"),
                InlineKeyboardButton("Settings", callback_data="menu:settings"),
            ],
            [
                InlineKeyboardButton("Profile", callback_data="menu:profile"),
                InlineKeyboardButton("Memory", callback_data="menu:memory"),
            ],
            [
                InlineKeyboardButton("Plans & Subscribe", callback_data="menu:subscribe"),
                InlineKeyboardButton("Support Desk", callback_data="menu:support"),
            ],
            [
                InlineKeyboardButton("Language", callback_data="menu:language"),
                InlineKeyboardButton("Fresh Chat", callback_data="menu:reset_confirm"),
            ],
        ]
    )


def character_list_keyboard(
    characters: list[Character],
    *,
    selected_id: str | None = None,
    page: int = 0,
    allow_premium: bool = False,
    gender: str = "all",
) -> InlineKeyboardMarkup:
    active_gender = gender if gender in {"all", "female", "male"} else "all"
    total_pages = max(1, ceil(len(characters) / PAGE_SIZE))
    page = max(0, min(page, total_pages - 1))
    start = page * PAGE_SIZE
    slice_chars = characters[start : start + PAGE_SIZE]

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                f"{'• ' if active_gender == key else ''}{label}",
                callback_data=f"menu:characters:0:{key}",
            )
            for key, label in (("all", "All"), ("female", "Female"), ("male", "Male"))
        ]
    ]
    for char in slice_chars:
        prefix = "✓ " if char.id == selected_id else ""
        tier_suffix = " [Premium]" if char.tier == "premium" and not allow_premium else ""
        rows.append(
            [
                InlineKeyboardButton(
                    f"{prefix}{char.name} — {char.tagline}{tier_suffix}"[:60],
                    callback_data=f"char:view:{char.slug}:{page}:{active_gender}",
                )
            ]
        )

    nav_row: list[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(InlineKeyboardButton("← Prev", callback_data=f"menu:characters:{page - 1}:{active_gender}"))
    nav_row.append(InlineKeyboardButton(f"Page {page + 1}/{total_pages}", callback_data="noop"))
    if page + 1 < total_pages:
        nav_row.append(InlineKeyboardButton("Next →", callback_data=f"menu:characters:{page + 1}:{active_gender}"))
    rows.append(nav_row)
    rows.append([InlineKeyboardButton("← Back to Menu", callback_data="menu:home")])
    return InlineKeyboardMarkup(rows)


def character_detail_keyboard(
    char: Character,
    *,
    page: int = 0,
    is_selected: bool = False,
    gender: str = "all",
) -> InlineKeyboardMarkup:
    active_gender = gender if gender in {"all", "female", "male"} else "all"
    select_label = "Currently Active" if is_selected else f"Chat with {char.name}"
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(select_label, callback_data=f"char:select:{char.slug}")],
            [
                InlineKeyboardButton("← Characters", callback_data=f"menu:characters:{page}:{active_gender}"),
                InlineKeyboardButton("Main Menu", callback_data="menu:home"),
            ],
        ]
    )


def settings_keyboard(
    *,
    memory_enabled: bool,
    response_mode: str,
    language: str,
    dynamic_mode: str = "romantic",
) -> InlineKeyboardMarkup:
    mem_label = "Memory: ON (Tap to turn off)" if memory_enabled else "Memory: OFF (Tap to turn on)"
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(mem_label, callback_data="settings:toggle_memory")],
            [
                InlineKeyboardButton(f"{'• ' if response_mode == 'short' else ''}Short", callback_data="settings:mode:short"),
                InlineKeyboardButton(f"{'• ' if response_mode == 'normal' else ''}Normal", callback_data="settings:mode:normal"),
                InlineKeyboardButton(f"{'• ' if response_mode == 'detailed' else ''}Detailed", callback_data="settings:mode:detailed"),
            ],
            [
                InlineKeyboardButton(f"{'💕 ' if dynamic_mode == 'romantic' else ''}Romantic", callback_data="settings:dynamic:romantic"),
                InlineKeyboardButton(f"{'😉 ' if dynamic_mode == 'playful' else ''}Playful", callback_data="settings:dynamic:playful"),
            ],
            [
                InlineKeyboardButton(f"{'✨ ' if dynamic_mode == 'deep' else ''}Deep", callback_data="settings:dynamic:deep"),
                InlineKeyboardButton(f"{'☕ ' if dynamic_mode == 'friendly' else ''}Friendly", callback_data="settings:dynamic:friendly"),
            ],
            [InlineKeyboardButton(f"Language: {language}", callback_data="menu:language")],
            [InlineKeyboardButton("← Back to Menu", callback_data="menu:home")],
        ]
    )


def language_keyboard(current: str) -> InlineKeyboardMarkup:
    options = [
        ("auto", "Auto-detect"),
        ("en", "English"),
        ("ur", "Urdu (اردو)"),
        ("roman_ur", "Roman Urdu"),
    ]
    rows = [
        [InlineKeyboardButton(f"{'✓ ' if current == code else ''}{label}", callback_data=f"lang:set:{code}")]
        for code, label in options
    ]
    rows.append([InlineKeyboardButton("← Settings", callback_data="menu:settings")])
    return InlineKeyboardMarkup(rows)


def memory_keyboard(has_memories: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton("Toggle Auto-Memory", callback_data="settings:toggle_memory")]
    ]
    if has_memories:
        rows.append([InlineKeyboardButton("Delete All Saved Memory", callback_data="memory:delete_confirm")])
    rows.append([InlineKeyboardButton("← Back to Menu", callback_data="menu:home")])
    return InlineKeyboardMarkup(rows)


def confirm_keyboard(confirm_cb: str, cancel_cb: str, confirm_label: str = "Confirm") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(confirm_label, callback_data=confirm_cb),
                InlineKeyboardButton("Cancel", callback_data=cancel_cb),
            ]
        ]
    )


def back_to_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("← Back to Menu", callback_data="menu:home")]])
