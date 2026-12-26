# Luvora AI — Brand Identity & Visual Design Guidelines

> **Tagline:** *Beyond Conversations. Intelligent Companionship.*
> **Category:** Self-hosted, multi-character AI Companion Platform (Telegram & Web Console)

---

## 1. Brand Concept & Personality

Luvora AI represents intelligent warmth — private, thoughtful, expressive AI characters designed to feel natural and engaging without sacrificing honesty, safety, or technological refinement.

**Core Traits:** Premium · Futuristic · Elegant · Intelligent · Approachable · Trustworthy · Minimal · Distinctive

**Avoid:** Generic robot heads, cartoon faces, dating-site tropes, overused heart clipart, noisy neon cyberpunk clutter, or cluttered layouts.

---

## 2. Logo Rationale & Construction

The **Luvora AI Emblem** unites two symmetrical interlocking neural arcs forming a subtle heart-inspired conversation loop around a luminous central spark node.

- Represents **connection** (dual interlocking ribbons), **intelligence** (clean geometric neural symmetry + core node), and **warmth** (softened inner curve without clipart).
- Built on a `128 × 128` grid for balanced scaling from `16×16` favicons to `1024×1024` circular Telegram avatars.
- **Wordmark:** `LUVORA` set in **Plus Jakarta Sans** Bold (`700`) with generous tracking (`+0.14em`), paired with lighter `AI` (`Manrope` SemiBold `600`, smaller scale, gradient or Royal Violet tint).

### Clearspace & Minimum Sizes
- Maintain clearspace equal to at least **½ the emblem width (`0.5X`)** on all sides.
- Minimum horizontal lockup width: **120px** (digital) / **30mm** (print).
- Minimum standalone icon size: **16px** (favicon) / **32px** (UI chrome).

### Incorrect Usage
- Do **not** stretch, skew, or rotate the emblem.
- Do **not** apply heavy drop shadows, neon outer glows, or unapproved hues.
- Do **not** place the white wordmark on light backgrounds or the dark lockup on low-contrast photography without a scrim.
- Do **not** crowd tiny unreadable text inside circular Telegram avatars.

---

## 3. Official Color System

| Token | Name | Hex | Role |
| --- | --- | --- | --- |
| `--bg` | Midnight Black | `#090811` | Primary canvas & app backdrop |
| `--surface` | Deep Purple | `#17102B` | Structural cards, sidebar, subtle ambient depth |
| `--accent` | Royal Violet | `#7654F6` | Primary CTAs, active tabs, core focus |
| `--accent-2` | Electric Lavender | `#A78BFA` | Secondary accents, gradient midpoint, highlights |
| `--accent-3` | Soft Rose | `#F09BCB` | Warm emotional highlight, gradient endpoint |
| `--text` | Pure White | `#FFFFFF` | Primary headings & high-contrast copy |
| `--muted` | Muted Gray | `#A7A2B5` | Secondary metadata, labels, inactive nav |

**Primary Gradient:** `linear-gradient(135deg, #7654F6 0%, #A78BFA 52%, #F09BCB 100%)`
**Contrast Rule:** Maintain WCAG AA (`≥ 4.5:1`) for all body prose and UI controls. Use pure text labels with semantic colors (`OK`, `Warning`, `Error`) — never color alone.

---

## 4. Typography System

- **Display & Wordmark:** `Plus Jakarta Sans` (`600` / `700`, `text-wrap: balance`)
- **UI & Body Prose:** `Manrope` (`400` / `500` / `600`, `1.5` line height)
- **Data, Metrics & Code:** `JetBrains Mono` (`tabular-nums` on every counter, latency, ID, and table column)

---

## 5. Iconography & UI Tokens

- Single-elevation flat surfaces with `1px solid rgba(167, 162, 181, 0.14)` hairline borders.
- Zero static pill badges on metadata; separate inline info cleanly with `·` or `/`.
- Zero thick left accent borders; use whitespace and surface contrast.
- Radius scale: `6px` controls · `10px` cards · `14px` modals & avatars.
- Transition budget: `150–200ms` easing (`cubic-bezier(0.16, 1, 0.3, 1)`).

---

## 6. Telegram & Social Media Rules

- **Bot Avatar (`1024×1024`):** Centered emblem, generous dark margin for circular mask crop, zero text.
- **Welcome / Character / Help Banners (`16:9`):** Keep primary artwork on the right/center with clean dark negative space for crisp overlaid copy.
- **Social Announcements (`4:3`):** Use `luvora-promo-template.webp` + primary white lockup top-left + concise headline + single CTA.

---

## 7. Exported Assets Inventory

All files live in `luvora-ai/brand/` and are mirrored for live preview at `/static/brand/` in the Admin Console:

- Vector SVGs: `luvora-icon.svg`, `luvora-logo-primary.svg`, `luvora-logo-light.svg`, `luvora-logo-mono-white.svg`, `luvora-logo-mono-black.svg`, `luvora-favicon.svg`, `luvora-telegram-avatar.svg`
- PNG Assets: `luvora-telegram-avatar-1024.png`, `luvora-icon.png`, `luvora-logo-primary.png`, `luvora-logo-light.png`, `luvora-logo-mono-white.png`, `luvora-logo-mono-black.png`, `luvora-favicon-32.png`, `luvora-favicon-192.png`
- Optimized WebP Artwork: `luvora-telegram-avatar.webp`, `luvora-welcome-banner.webp`, `luvora-premium-banner.webp`, `luvora-promo-template.webp`
