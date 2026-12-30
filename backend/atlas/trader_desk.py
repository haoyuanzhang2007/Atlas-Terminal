"""On-demand, read-only X timeline. Only the annotated public projection is cached."""

import json
import re
import time
from collections import Counter
from hashlib import sha256
from threading import Lock
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import reader
from .market import MarketSymbol, now
from .reader_pool import read as read_info
from .store import connect
from .trader_evidence import link_evidence, records, text
from .x_attachment import public_attachment
from .x_traders import CATEGORIES, flat

router = APIRouter()
HOUR = 3600000
MAX_POSTS = 1200
MAX_PAGE = 1800000
WINDOW = 30 * 24 * HOUR
RECORDS = "change", "holding", "order", "plan", "view", "unclear"
TYPE = Literal[
    "change",
    "holding",
    "order",
    "plan",
    "view",
    "unclear",
    "position",
    "misc",
    "pending",
]
LINK = re.compile(
    r"https://(?:www\.)?(?:x\.com|twitter\.com)/[A-Za-z0-9_]{1,30}/status/[0-9]{1,26}(?:[/?#].*)?"
)


class QueryOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hours: int = Field(default=168, ge=1, le=720)
    q: str = Field(default="", max_length=80)
    person: str = Field(default="", max_length=64)
    author: str = Field(default="", max_length=32)
    symbol: MarketSymbol | None = None
    group: TYPE | None = None
    limit: int = Field(default=600, ge=1, le=MAX_POSTS)
    asof: int | None = Field(default=None, ge=1, le=4102444800000)
    offset: int = Field(default=0, ge=0, le=MAX_POSTS)
    demo: bool = False

    @field_validator("q", "person", "author")
    @classmethod
    def clean_value(cls, v):
        if "\0" in v:
            raise ValueError("检索条件含无效字符")
        return v.strip()


def project(row):
    """Discard private context and non-display model fields before sharing."""
    title = text(row.get("title"))
    article = row["ai"] if isinstance(row.get("ai"), dict) else {}
    raw = article.get("transcripts")
    photos = [text(v) for v in raw[:4]] if isinstance(raw, list) else []
    quote, photo_count = public_attachment(
        row.get("context"), article.get("quote")
    )
    author = text(row.get("author"), 30).lstrip("@")
    notes = records(title, author, quote, photos, article.get("observations"))
    prior = article.get("links", {})
    proofs = link_evidence(
        title, quote, photos, notes, prior if isinstance(prior, dict) else {}
    )
    category = article.get("category")
    if not isinstance(category, str) or category not in CATEGORIES:
        category = ""
    groups = {n["group"] for n in notes}
    if not notes:
        if row.get("pending"):
            groups.add("pending")
        elif category in ("position", "market_analysis"):
            groups.add("position" if category == "position" else "view")
        else:
            groups.add("misc")
    url = text(row.get("url"), 400)
    score = article.get("score")
    item = {
        "source": "X",
        "id": row["id"],
        "author": author,
        "published": row["published"],
        "received": row.get("received"),
        "url": url if LINK.fullmatch(url) else None,
        "title": title[:660],
        "long": len(title) > 660,
        "summary": text(article.get("summary"), 340),
        "category": category,
        "groups": sorted(groups),
        "pending": bool(row.get("pending")),
        "photo_count": max(photo_count, len(photos)),
        "ocr": len(photos),
        "quoted": bool(quote),
        "links": proofs,
        "notes": notes,
        "score": score if type(score) is int and 1 <= score <= 5 else None,
    }
    searchable = [
        ("正文", title),
        ("发布账号", author),
        ("摘要", item["summary"]),
        ("引用", (quote or {}).get("text", "")),
    ]
    searchable.extend(("图" + str(i), val) for i, val in enumerate(photos, 1))
    index = [(label, flat(value)) for label, value in searchable if value]
    return (
        item,
        index,
        len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode()),
    )


def read_archive(db, stamp, previous):
    """Only load large titles and transcripts for new or changed rows."""
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    db.execute("SET LOCAL statement_timeout='3000ms'")
    rows = db.execute(
        """SELECT e.external_id AS id,e.xmin::text AS post_rev,a.xmin::text AS review_rev,
              coalesce(nullif(e.received,0),e.published) AS stamp
           FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
           WHERE e.source='X' AND coalesce(nullif(e.received,0),e.published) BETWEEN %s AND %s
           ORDER BY stamp DESC,e.external_id DESC LIMIT %s""",
        (stamp - WINDOW, stamp, MAX_POSTS + 1),
    ).fetchall()
    keys = [(r["id"], r["post_rev"], r["review_rev"]) for r in rows[:MAX_POSTS]]
    ids = [k[0] for k in keys if k not in previous]
    fresh = {}
    if ids:
        fresh = {
            r["id"]: r
            for r in db.execute(
                """SELECT e.external_id AS id,e.title,e.author,e.published,e.received,e.url,a.result AS ai,
                      e.tableoid::text AS table_rev,e.xmin::text AS post_rev,a.xmin::text AS review_rev,
                      CASE WHEN a.result IS NULL THEN a.detail END AS context,
                      (a.pipeline IS NOT DISTINCT FROM 'openai' AND a.result IS NULL) AS pending
               FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
               WHERE e.source='X' AND e.external_id=ANY(%s)""",
                (ids,),
            )
        }
    return keys, fresh, len(rows) > MAX_POSTS


class Archive:
    """One bounded snapshot per API worker. Invalidations follow commit notifications."""

    def __init__(self, project_row=None):
        self.project_row = project_row or project
        self.lock = Lock()
        self.rows = {}
        self.stamp = 0
        self.truncated = False
        self.version = None
        self.until = 0

    def load(self, wire):
        with self.lock:
            revision = wire.revision if wire and wire.listening else None
            if (
                revision is None
                or self.version != revision
                or time.monotonic() >= self.until
            ):
                stamp = now()
                with read_info(connect) as db:
                    keys, fresh, truncated = read_archive(db, stamp, self.rows)
                rows = {
                    k: self.rows[k] if k in self.rows else self.project_row(fresh[k[0]])
                    for k in keys
                }
                self.rows = rows
                self.truncated = truncated
                self.stamp = stamp
                self.version = revision
                self.until = time.monotonic() + 12
            return self.stamp, self.rows, self.truncated


def matches(item, opts):
    if opts.author and opts.author.lstrip("@").casefold() != item["author"].casefold():
        return False
    if opts.symbol and opts.symbol not in item["links"]:
        return False
    if opts.group and opts.group not in item["groups"]:
        return False
    if opts.person or (opts.symbol and opts.group in RECORDS and item["notes"]):
        return any(
            (
                not opts.person
                or flat(n["person"]).casefold() == flat(opts.person).casefold()
            )
            and (not opts.symbol or n["symbol"] == opts.symbol)
            and (not opts.group or opts.group == n["group"])
            for n in item["notes"]
        )
    return True


def page(archive, opts):
    stamp, rows, truncated = archive
    end = min(stamp, opts.asof or stamp)
    start = end - opts.hours * HOUR
    words = flat(opts.q).casefold().split()
    items = []
    groups = Counter()
    n = 0
    budget = 0
    stopped = False
    for item, index, size in rows.values():
        if not start <= (item["received"] or item["published"]) <= end or not matches(
            item, opts
        ):
            continue
        if words:
            folded = [doc.casefold() for _, doc in index]
            if not all(any(word in doc for doc in folded) for word in words):
                continue
        n += 1
        groups.update(item["groups"])
        if n <= opts.offset or stopped:
            continue
        if len(items) >= opts.limit or budget + size + (850 if words else 0) > MAX_PAGE:
            stopped = True
            continue
        if words:
            i = next(i for i, doc in enumerate(folded) if words[0] in doc)
            label, doc = index[i]
            pos = folded[i].index(words[0])
            item = {
                **item,
                "match": {
                    "field": label,
                    "text": doc[max(0, pos - 33) : pos + len(words[0]) + 56],
                },
            }
        items.append(item)
        budget += size + (850 if words else 0)
    offset = opts.offset + len(items)
    return {
        "asof": end,
        "hours": opts.hours,
        "items": items,
        "count": n,
        "groups": dict(groups),
        "next": offset if items and offset < n else None,
        "truncated": truncated or start < stamp - WINDOW - 1000,
    }


@router.get("/traders")
def traders(request: Request, options: Annotated[QueryOptions, Query()]):
    reader.owner(request)
    reader.available(options.demo)
    state = request.app.state
    if not getattr(state, "trader_archive", None):
        state.trader_archive = Archive()
    wire = getattr(getattr(state, "bulletins", None), "wire", None)
    body = page(state.trader_archive.load(wire), options)
    # A repeat read of identical content should not retransmit the X archive
    # solely because the wall clock advanced. A cursor binds its exact cutoff.
    cutoff = body.pop("asof")
    contents = json.dumps(
        body, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    data = b'{"asof":' + str(cutoff).encode() + b"," + contents[1:]
    tag = (
        'W/"'
        + sha256(
            data if body["next"] is not None or options.asof else contents
        ).hexdigest()
        + '"'
    )
    headers = {"Cache-Control": "private, no-store", "ETag": tag}
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers=headers)
    return Response(data, media_type="application/json", headers=headers)
