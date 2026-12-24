from __future__ import annotations

import html
import re

_TAG_RE = re.compile(r"<[^>]+>")
_PHONE_RE = re.compile(r"^[0-9+\-\s]{6,20}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def sanitize_text(value: str, *, max_length: int) -> str:
    cleaned = _TAG_RE.sub("", value or "")
    cleaned = html.unescape(cleaned).strip()
    return cleaned[:max_length]


def sanitize_contact(value: str) -> str:
    contact = sanitize_text(value, max_length=200)
    if _EMAIL_RE.match(contact) or _PHONE_RE.match(contact):
        return contact
    raise ValueError("contact must be a phone number or email")
