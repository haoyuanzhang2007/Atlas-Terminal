"""Bounded, read-only public feeds. Invalidations follow database commits."""

import json
import time
from hashlib import sha256
from threading import Lock

from fastapi import Response
from fastapi.responses import JSONResponse

from .market import SYMBOLS

MAX_ROWS = 224
MAX_CHANGES = 12
MAX_BYTES = 24 * 1024


def _public_shape(feed):
    if not isinstance(feed, dict) or set(feed) != {"state", "sources", "items"}:
        return False
    if feed["state"] not in ("active", "not_configured"):
        return False
    rows = feed["items"]
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        return False
    seen = set()
    for row in rows:
        if (
            not isinstance(row, dict)
            or row.get("source")
            not in (
                "News",
                "X",
                "Official",
                "Calendar",
            )
            or not isinstance(row.get("id"), str)
            or not row["id"]
        ):
            return False
        key = row["source"], row["id"]
        if key in seen:
            return False
        seen.add(key)
    return True


def changes(previous, tag, body):
    """A complete ordering of the next public list. Never splice by timestamp."""
    _, _, base, before = previous
    if tag == base:
        return {"from": base, "to": tag}
    old, new = json.loads(before), json.loads(body)
    if (
        not _public_shape(old)
        or not _public_shape(new)
        or old["sources"] != new["sources"]
    ):
        return None
    index = {(r["source"], r["id"]): i for i, r in enumerate(old["items"])}
    result = []
    edits = 0
    for row in new["items"]:
        i = index.get((row["source"], row["id"]))
        if i is not None and old["items"][i] == row:
            result.append(i)
        else:
            edits += 1
            if edits > MAX_CHANGES:
                return None
            result.append(row)
    patch = {"from": base, "to": tag, "items": result, "state": new["state"]}
    if len(JSONResponse(patch).body) <= MAX_BYTES:
        return patch
    return None


class _Page:
    def __init__(self):
        self._snapshot = None
        self._building = Lock()
        self.hits = self.reads = self.discarded = 0


class PublicWire(_Page):
    """One public feed and one page per listed market. No search or reader state."""

    def __init__(self, clock=time.monotonic):
        super().__init__()
        self.clock = clock
        self.listening = False
        self.revision = 0
        self.contracts = {s: _Page() for s in SYMBOLS}
        self._lease = 0
        self._change = None
        self.sent = self.builds = self.full = self.warm_errors = 0

    def watch(self, revision):
        """Renew interest without taking the HTTP thread's lock on the event loop."""
        self._lease = self.clock() + 2
        current = self._change
        snapshot = self._snapshot
        if (
            self.listening
            and current
            and current[1]
            and snapshot
            and revision == self.revision == current[0] == snapshot[0]
            and current[1]["to"] == snapshot[2]
        ):
            return current[1]
        return None

    def requested(self):
        return (
            self.listening and self._snapshot is not None and self._lease > self.clock()
        )

    def invalidate(self):
        # Called by the single listener task. Never block the asyncio thread
        # on the synchronous query or serialization performed by the worker.
        self.revision += 1

    def connected(self, value):
        self.listening = value
        self.invalidate()

    def respond(self, load, validator=None, *, symbol=None):
        page = self if symbol is None else self.contracts[symbol]
        public = page is self
        with page._building:
            for attempt in range(2):
                revision = self.revision
                item = page._snapshot
                if (
                    self.listening
                    and item
                    and item[0] == revision
                    and self.clock() < item[1]
                ):
                    _, _, tag, body = item
                    page.hits += 1
                    break
                page.reads += 1
                body = JSONResponse(load()).body
                tag = f'W/"{sha256(body).hexdigest()}"'
                if revision != self.revision:
                    page.discarded += 1
                    if attempt == 0:
                        continue
                elif self.listening and len(body) <= (2_000_000 if public else 512_000):
                    if public and self.requested() and item and item[0] != revision:
                        change = changes(item, tag, body)
                        self._change = revision, change
                        self.builds += 1
                        self.full += int(change is None)
                    # Only the global wire has rolling time windows. Commits,
                    # lost listeners and reconnects expire every page at once.
                    ttl = 10 if public else 45
                    page._snapshot = revision, self.clock() + ttl, tag, body
                break
        headers = {"ETag": tag, "Cache-Control": "private, no-store"}
        if validator == tag:
            return Response(status_code=304, headers=headers)
        return Response(body, media_type="application/json", headers=headers)
