"""Editorial policy for the curated X subscription."""

import base64
import os
import re
from concurrent.futures import ThreadPoolExecutor

import httpx

from .event_ai import (
    DIRECTIONS,
    catalog,
    validate,
)
from . import x_traders

HANDLE = os.getenv("ATLAS_REVIEW_HANDLE", "").lower()
MAX_REVIEW_PHOTO_BYTES = 8 * 1024 * 1024
SEND = ("position", "market_analysis")
PHOTO = r"https://pbs\.twimg\.com/media/[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp)"

INSTRUCTIONS = x_traders.INSTRUCTIONS


def review_schema(contracts, photo_count):
    """Constrain one turn to its actual contract list and attachments."""

    def obj(**properties):
        return {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        }

    reason = {"type": "string", "description": "一句简短中文依据，不超过 60 字。"}
    link = obj(
        symbol={"type": "string", "enum": list(contracts or catalog())},
        reason=reason,
        direction={"type": "string", "enum": list(DIRECTIONS)},
        impact_reason=reason,
    )
    return obj(
        summary={"type": "string", "description": "不超过160字的中文要点"},
        category={"type": "string", "enum": [*SEND, "promotion", "noise"]},
        transcripts={
            "type": "array",
            "items": {"type": "string"},
            "minItems": photo_count,
            "maxItems": photo_count,
            "description": f"逐图完整转录，共 {photo_count} 张，每张只占一项。",
        },
        score={"type": "integer", "enum": [1, 2, 3, 4, 5]},
        reason=reason,
        confidence={"type": "integer", "description": "0 至 100 的整数"},
        links={
            "type": "array",
            "items": link,
            "description": "每个合约最多一项，没有关联返回空数组。",
        },
    )


def curated(source, author):
    return bool(HANDLE) and source == "X" and (author or "").lower() == HANDLE


def review_context(data, payload):
    includes = payload.get("includes", {})
    keys = data.get("attachments", {}).get("media_keys", [])
    media = {m["media_key"]: m for m in includes.get("media", [])}
    photos = []
    for key in keys:
        item = media.get(key, {})
        url = item.get("url") or ""
        if item.get("type") == "photo" and re.fullmatch(PHOTO, url):
            photos.append(url)
    context = {"photos": photos[:4]}
    quoted_ids = {
        ref["id"]
        for ref in data.get("referenced_tweets", [])
        if ref["type"] == "quoted"
    }
    for quoted in includes.get("tweets", []):
        if quoted["id"] in quoted_ids:
            authors = {u["id"]: u.get("username") for u in includes.get("users", [])}
            context["quote"] = {
                "author": authors.get(quoted.get("author_id")),
                "text": (quoted.get("note_tweet") or {}).get("text")
                or quoted.get("text", ""),
            }
            break
    return context


def photo_client():
    # This client has no API credentials and never follows redirects.
    return httpx.Client(follow_redirects=False, trust_env=False, timeout=12)


def review_images(urls):
    if not urls:
        return []
    if len(urls) > 4 or any(not isinstance(u, str) or not re.fullmatch(PHOTO, u) for u in urls):
        raise ValueError("invalid X image source")

    def fetch(url):
        with client.stream("GET", url) as response:
            response.raise_for_status()
            mime = response.headers.get("content-type", "").partition(";")[0].strip().lower()
            if mime not in {"image/jpeg", "image/png", "image/webp"}:
                raise ValueError("invalid X image format")
            data = bytearray()
            for chunk in response.iter_bytes(65536):
                if len(data) + len(chunk) > MAX_REVIEW_PHOTO_BYTES:
                    raise ValueError("X photo too large")
                data.extend(chunk)
            if not data:
                raise ValueError("empty X photo")
            return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")

    # Validate the entire set before the first GET. Image numbers are proof
    # references and must follow the post even if the last GET finishes first.
    unique = list(dict.fromkeys(urls))
    with photo_client() as client:
        if len(unique) == 1:
            return [fetch(unique[0])] * len(urls)
        with ThreadPoolExecutor(max_workers=len(unique)) as pool:
            pending = {url: pool.submit(fetch, url) for url in unique}
            return [pending[url].result() for url in urls]


def validate_review(raw, instruments, photo_count=None):
    result = validate(raw, instruments)
    category = raw["category"]
    if category not in (*SEND, "promotion", "noise"):
        raise ValueError("invalid editorial decision")
    transcripts = raw["transcripts"]
    if (
        not isinstance(transcripts, list)
        or len(transcripts) > 4
        or (photo_count is not None and len(transcripts) != photo_count)
        or any(not isinstance(page, str) or not page.strip() for page in transcripts)
    ):
        raise ValueError("invalid photo transcripts")
    summary = raw.get("summary")
    # Older saved reviews predate the summary field. New image turns require it.
    if summary is None and photo_count is None:
        return dict(result, category=category, transcripts=transcripts)
    if not isinstance(summary, str) or not 0 < len(summary.strip()) <= 240:
        raise ValueError("invalid X summary")
    return dict(result, category=category, transcripts=transcripts, summary=summary.strip())
