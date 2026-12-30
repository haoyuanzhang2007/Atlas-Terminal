"""Public X attachment projection shared by the chart and event readers."""

import json
import re

from .x_review import PHOTO


def public_attachment(context, quote=None):
    """Use only the display fields, even when an X post arrives before its review."""
    try:
        raw = (
            json.loads(context)
            if isinstance(context, str) and len(context) < 100_000
            else {}
        )
    except (ValueError, RecursionError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    photos = raw.get("photos")
    count = sum(
        isinstance(url, str) and re.fullmatch(PHOTO, url) is not None
        for url in (photos[:4] if isinstance(photos, list) else [])
    )
    quote = quote or raw.get("quote")
    if not isinstance(quote, dict) or not isinstance(quote.get("text"), str):
        return None, count
    text = quote["text"][:26000].strip()
    author = quote.get("author")
    handle = (
        author
        if isinstance(author, str) and re.fullmatch(r"[A-Za-z0-9_]{1,15}", author)
        else None
    )
    return ({"author": handle, "text": text} if text else None), count
