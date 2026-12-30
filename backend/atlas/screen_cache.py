"""Ephemeral copies of validated display snapshots for active desktop charts.

Only the existing Redis keys are authoritative. Subscription messages are
optional replacements, never persisted, acknowledged, or used for orders.
"""

import asyncio
import logging
import time
from collections import Counter

from redis.exceptions import RedisError

from . import fast_book, fast_tape
from .desktop_delivery import Bell
from .market import SYMBOLS, now

TOPIC = "atlas.view.v1:"
QUIET = 0.6
IDLE = 4
LOG = logging.getLogger(__name__)


def broadcast(pipe, key, body):
    """Add an ephemeral update to the same pipeline as the original SETEX."""
    pipe.publish(TOPIC + key, body)


class Window:
    """One latest snapshot per kind, independent price/time cursor per reader."""

    def __init__(self, symbol):
        self.symbol = symbol
        self.keys = (fast_book.PREFIX + symbol, fast_tape.PREFIX + symbol)
        self.topics = tuple((TOPIC + key).encode() for key in self.keys)
        self.book = None
        self.tape = None
        self.trades = Bell()
        self.requested = time.monotonic()
        self.ready = False
        self.updated = 0.0

    def accept(self, topic, body):
        if not isinstance(body, (bytes, str)):
            return False
        if topic == self.topics[0]:
            value = fast_book.from_payload(body, self.symbol)
            if (
                not value
                or self.book
                and value["book"]["ts"] <= self.book["book"]["ts"]
            ):
                return False
            self.book = value
        elif topic == self.topics[1]:
            value = fast_tape.from_payload(body, self.symbol, None)
            if (
                not value
                or self.tape
                and fast_tape.key(value["items"][0])
                <= fast_tape.key(self.tape["items"][0])
            ):
                return False
            self.tape = value
            self.trades.ring()
        else:
            return False
        self.updated = time.monotonic()
        return True

    def snapshot(self, cursor, with_tape):
        stamp = now()
        book = self.book
        if book and (
            not -1000 <= stamp - book["book"]["ts"] < 2500
            or not -1000 <= stamp - book["received"] < fast_book.BOOK_TTL * 1000
        ):
            book = None
        out = None
        if (
            with_tape
            and self.tape
            and -1000 <= stamp - self.tape["received"] < fast_tape.TTL * 1000
        ):
            rows = self.tape["items"]
            if -1000 <= stamp - rows[0]["ts"] < fast_tape.TTL * 1000 and (
                cursor is None or fast_tape.key(rows[0]) > cursor
            ):
                newer = [
                    r
                    for r in rows
                    if -1000 <= stamp - r["ts"] < 30000
                    and (cursor is None or fast_tape.key(r) > cursor)
                ]
                if newer:
                    out = {**self.tape, "items": newer}
        return book, out


class ScreenCache:
    def __init__(self, cache):
        self.cache = cache
        self.windows = {}
        self.tasks = {}
        self.closed = False
        self.counters = Counter()

    def read(self, symbol, cursor, with_tape):
        """Return None for the original Redis read path until the mirror is ready."""
        if self.closed or symbol not in SYMBOLS:
            return None
        window = self.windows.get(symbol)
        if window is None:
            window = self.windows[symbol] = Window(symbol)
            self.tasks[symbol] = asyncio.create_task(self._watch(window))
        window.requested = time.monotonic()
        if not window.ready or window.requested - window.updated > QUIET:
            self.counters["fallback"] += 1
            return None
        self.counters["hits"] += 1
        return window.snapshot(cursor, with_tape)

    async def _seed(self, window):
        # Redis confirms both subscriptions first. Any older broadcasts queued
        # while the seed was in flight are rejected by the same exchange clock.
        async with asyncio.timeout(0.40):
            data = await self.cache.mget(list(window.keys))
        for topic, body in zip(window.topics, data, strict=True):
            window.accept(topic, body)
        window.ready = True
        self.counters["seeds"] += 1

    async def _watch(self, window):
        try:
            while time.monotonic() - window.requested < IDLE:
                try:
                    async with self.cache.pubsub() as sub:
                        async with asyncio.timeout(2):
                            await sub.subscribe(*window.topics)
                        while time.monotonic() - window.requested < IDLE:
                            async with asyncio.timeout(2):
                                msg = await sub.get_message(timeout=0.7)
                            if not msg:
                                continue
                            if msg["type"] == "subscribe":
                                window.ready = False
                                if msg["data"] == 2:
                                    await self._seed(window)
                            elif msg["type"] == "message" and window.accept(
                                msg["channel"], msg["data"]
                            ):
                                self.counters["updates"] += 1
                except (
                    RedisError,
                    OSError,
                    TimeoutError,
                    ValueError,
                    TypeError,
                    KeyError,
                ) as exc:
                    window.ready = False
                    self.counters["reconnects"] += 1
                    LOG.debug("Display cache reconnecting: %s", type(exc).__name__)
                    await asyncio.sleep(0.7)
        finally:
            self.windows.pop(window.symbol, None)
            self.tasks.pop(window.symbol, None)

    async def close(self):
        self.closed = True
        active = list(self.tasks.values())
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
        self.tasks.clear()
        self.windows.clear()
