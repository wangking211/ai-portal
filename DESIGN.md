# DESIGN.md — 知习行 Portal

## Theme

Light institutional surfaces for daytime reading of public pages. Workspace and admin stay quieter and denser.

Physical scene: a prospective learner or partner reading the public site on a laptop in an office or classroom, then switching to a phone on the commute.

## Color

Existing portal tokens remain the identity baseline, shifted off warm paper:

- Ink: `#122026`
- Body text: `#24343c`
- Muted: `#3a4b53`
- Surface: `#f5f7f8` (chroma toward brand teal, not cream)
- Panel: `#ffffff`
- Line: `#c5d0d2`
- Brand teal: `#0f5c56`
- Education teal: `#1d4d3a`
- Accent: `#b8612d`
- Danger: `#9b2c2c`

Committed teal is reserved for brand marks, primary navigation emphasis, and education headers. Accent is for primary CTAs only.

## Typography

- Display: `"Source Han Serif SC", "Noto Serif SC", "Songti SC", serif`
- Body / UI: `"Source Han Sans SC", "Noto Sans SC", "PingFang SC", sans-serif`

Public hero max size stays below 3.75rem. Workspace/admin use a fixed rem scale.

## Layout

- Public: top brand + wrap nav, full-width sections, no nested cards.
- Workspace: app list with entitlement state, organization switcher.
- Admin: site list → editor/preview → review/publish/rollback. No raw JSON dumps.

## Motion

Short opacity/transform only. Honor `prefers-reduced-motion`.
