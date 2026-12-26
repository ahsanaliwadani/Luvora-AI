"""Zero-dependency SVG companion avatar generator for low-resource ARM64 deployments."""

from __future__ import annotations

import hashlib
import html
import re
from pathlib import Path

PALETTES: dict[str, tuple[str, str, str, str]] = {
    "violet": ("#151029", "#4C35B5", "#8B6BFF", "#EDE9FE"),
    "blue": ("#0D162B", "#1D4ED8", "#60A5FA", "#DBEAFE"),
    "plum": ("#1E1026", "#7E22CE", "#C084FC", "#F3E8FF"),
    "teal": ("#0C1F26", "#0F766E", "#2DD4BF", "#CCFBF1"),
    "amber": ("#24170C", "#B45309", "#FBBF24", "#FEF3C7"),
    "slate": ("#111827", "#334155", "#94A3B8", "#F1F5F9"),
}

_SAFE_SLUG_RE = re.compile(r"^[a-z0-9_-]{2,48}$")


def _seed_int(slug: str, salt: str = "") -> int:
    digest = hashlib.sha256(f"{slug}:{salt}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def _initials(name: str) -> str:
    parts = [p for p in re.split(r"\s+", (name or "AI").strip()) if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return (parts[0][:2] if parts else "AI").upper()


def generate_svg_avatar(
    *,
    name: str,
    slug: str,
    palette: str | None = None,
    motif: str = "orbital",
    salt: str = "",
) -> str:
    """Build a crisp, deterministic, distinct 256x256 SVG icon with no external assets."""
    seed = _seed_int(slug, salt)
    palette_names = list(PALETTES.keys())
    chosen_palette = palette if palette in PALETTES else palette_names[seed % len(palette_names)]
    bg, primary, accent, text_color = PALETTES[chosen_palette]

    label = html.escape(_initials(name))
    cx = 128 + ((seed % 31) - 15)
    cy = 112 + (((seed >> 5) % 25) - 12)
    r1 = 56 + (seed % 18)
    r2 = 88 + ((seed >> 3) % 16)
    angle = (seed % 360)

    if motif == "prism":
        shapes = (
            f'<polygon points="128,34 214,84 214,172 128,222 42,172 42,84" fill="none" stroke="{accent}" stroke-opacity="0.35" stroke-width="2" />'
            f'<polygon points="128,58 190,94 190,162 128,198 66,162 66,94" fill="{primary}" fill-opacity="0.38" />'
        )
    elif motif == "monogram":
        shapes = (
            f'<rect x="34" y="34" width="188" height="188" rx="44" fill="none" stroke="{accent}" stroke-opacity="0.32" stroke-width="2" />'
            f'<circle cx="{cx}" cy="{cy}" r="{r1}" fill="{primary}" fill-opacity="0.32" />'
        )
    elif motif == "waves":
        shapes = (
            f'<path d="M0,180 Q64,{130 + (seed % 30)} 128,176 T256,168 L256,256 L0,256 Z" fill="{primary}" fill-opacity="0.35" />'
            f'<path d="M0,204 Q80,{168 - (seed % 20)} 160,202 T256,192 L256,256 L0,256 Z" fill="{accent}" fill-opacity="0.24" />'
            f'<circle cx="{cx}" cy="96" r="40" fill="{accent}" fill-opacity="0.2" />'
        )
    else:  # orbital
        shapes = (
            f'<circle cx="{cx}" cy="{cy}" r="{r2}" fill="none" stroke="{accent}" stroke-opacity="0.25" stroke-width="1.5" stroke-dasharray="10 8" transform="rotate({angle} 128 128)" />'
            f'<circle cx="{cx}" cy="{cy}" r="{r1}" fill="{primary}" fill-opacity="0.42" />'
            f'<circle cx="{256 - cx}" cy="{256 - cy}" r="22" fill="{accent}" fill-opacity="0.32" />'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256" role="img" aria-label="{html.escape(name)} avatar">'
        f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0%" stop-color="{bg}" />'
        f'<stop offset="100%" stop-color="{primary}" stop-opacity="0.85" />'
        f'</linearGradient></defs>'
        f'<rect width="256" height="256" rx="40" fill="url(#g)" />'
        f'{shapes}'
        f'<text x="128" y="148" text-anchor="middle" fill="{text_color}" '
        f'font-family="system-ui, -apple-system, sans-serif" font-size="82" font-weight="700" letter-spacing="-2">{label}</text>'
        f'</svg>'
    )


def save_generated_svg_avatar(
    *,
    name: str,
    slug: str,
    palette: str | None = None,
    motif: str = "orbital",
    salt: str = "",
) -> str:
    """Persist generated SVG strictly inside UPLOAD_DIR and return public relative URL."""
    if not _SAFE_SLUG_RE.match(slug):
        raise ValueError("Invalid character slug.")

    from app.config import get_settings

    settings = get_settings()
    upload_root = Path(settings.upload_dir).resolve()
    upload_root.mkdir(parents=True, exist_ok=True)
    target = (upload_root / f"{slug}.svg").resolve()
    if not str(target).startswith(str(upload_root) + "/"):
        raise ValueError("Unsafe avatar destination.")

    svg = generate_svg_avatar(name=name, slug=slug, palette=palette, motif=motif, salt=salt)
    target.write_text(svg, encoding="utf-8")
    return f"/uploads/{slug}.svg"
