"""Let a v3 browser see fresh memory-only quotes between regular snapshots.

A second opportunity to read memory must never start history work or consume
the separate wake-up for a trade, command or urgent item. Only the original
frame deadline starts another snapshot. Slow or cold readers keep their
existing code path.
"""

import asyncio
import time

from . import desktop_delivery as delivery
from . import display, screen_cache
from .market import now

BASE_TTL = 0.8
METRICS = ("previews", "warm_candles", "unchanged_series")


def warm_candles(cache, symbol, frame, fanout, last, bucket):
    """Return arguments for a render against the existing base, never a DB load."""
    entry = cache.get(("base", symbol, frame))
    if (
        not entry
        or entry[2] != bucket
        or time.monotonic() - entry[0] >= BASE_TTL
        or not last
        or now() - fanout.latest >= 1200
    ):
        return None
    revision, updates = fanout.sample(symbol, frame)
    if not updates:
        return None
    base = entry[1]
    version = (base[0], revision)
    previous = cache.get((symbol, frame))
    if previous and previous[1] is last and previous[2] == version:
        return None
    return base, updates, version


def changed(fanout, market, window, after):
    """Check actual changes. The global receive time alone includes second bars."""
    if window:
        book, _ = window.snapshot(None, False)
        if book and book["book"]["ts"] > after:
            return True
    return any(
        display.newer(point, row["channels"].get(channel))
        for row in market["instruments"]
        for channel, point in fanout.quotes[row["symbol"]].items()
    )


class Desktop(delivery.Desktop):
    def __init__(self, counters=None):
        super().__init__(counters)
        self.finish = 0.0
        self.priority = False
        self.check_at = 0.0

    @property
    def can_render(self):
        return bool(self.finish and not self.priority and self.pending is None)

    async def snapshot(self, build, *args, fallback=None, warm=None):
        if self.finish:
            if self.pending is None:
                if warm is None or self.priority:
                    return None
                self.counters["warm_candles"] += 1
                # The normal snapshot reuses the same rendered series. If the
                # CPU is busy, don't hold up quotes or launch a second read.
                return await super().snapshot(*warm, fallback=(0.003, ()))
            if not self.pending.done():
                return None
        return await super().snapshot(build, *args, fallback=fallback)

    async def watch(self, socket, until, alarms):
        """Keep the single receive task live even across an empty halfway point."""
        if self.inbox is None:
            self.inbox = asyncio.create_task(socket.receive_json())
        began = time.monotonic()
        await asyncio.wait(
            (self.inbox, *alarms),
            timeout=max(0, until - began),
            return_when=asyncio.FIRST_COMPLETED,
        )
        # Batch bursts no longer than a short display frame. A command or
        # disconnect always takes precedence over sending new data.
        urgent = any(a.done() for a in alarms)
        if urgent and not self.inbox.done():
            gap = min(until, began + 0.010) - time.monotonic()
            if gap > 0:
                await asyncio.wait((self.inbox,), timeout=gap)
        if self.inbox.done():
            task, self.inbox = self.inbox, None
            return task.result()
        return delivery.WAKE if urgent else delivery.DUE

    async def until_update(
        self,
        socket,
        remaining,
        alarms,
        *,
        fanout,
        market,
        chart,
        window,
        after,
        frame="1m",
    ):
        signals = tuple(a for a in alarms if a is not None)
        continuing = self.finish
        if continuing:
            end, checkpoint = self.finish, self.check_at
            self.finish = self.check_at = 0.0
            self.priority = False
            # The subscription can cool down or lose its baseline while
            # sending. Never revive a stale view in the remaining half.
            if (
                not checkpoint
                or not market
                or not isinstance(fanout, display.LiveDisplay)
                or now() - fanout.latest >= 1200
                or (chart and not isinstance(window, screen_cache.Window))
            ):
                return await self.finish_frame(socket, end, signals)
        elif (
            self.early
            or remaining < 0.044
            or not market
            or not isinstance(fanout, display.LiveDisplay)
            or now() - fanout.latest >= 1200
            or (
                chart
                and (
                    not isinstance(window, screen_cache.Window)
                    or not window.ready
                    or time.monotonic() - window.updated > screen_cache.QUIET - 0.12
                )
            )
        ):
            return await self.wait(socket, remaining, alarms)
        else:
            end = time.monotonic() + remaining
            checkpoint = end - remaining / 2
        # Second candles are deliberately not part of the overview quotes.
        second = frame == "1s" and chart
        revision = fanout.sample(window.symbol, frame)[0] if second else None
        msg = await self.watch(socket, checkpoint, signals)
        if msg is not delivery.DUE and msg is not delivery.WAKE:
            return msg
        if end - time.monotonic() <= 0.008:
            return delivery.DUE
        if (
            msg is delivery.WAKE
            or (self.pending is not None and self.pending.done())
            or (second and fanout.sample(window.symbol, frame)[0] != revision)
            or changed(fanout, market, window, after)
        ):
            self.finish = end
            self.priority = msg is delivery.WAKE
            # A print arriving just after a snapshot need not postpone a
            # candle for the full interval. Keep at most one bounded check.
            if (
                self.priority
                and not continuing
                and checkpoint - time.monotonic() > 0.011
            ):
                self.check_at = checkpoint
            self.counters["previews"] += 1
            return delivery.DUE
        return await self.finish_frame(socket, end, signals)

    async def finish_frame(self, socket, end, signals):
        """An interrupt here may still send a trade without starting a new query."""
        msg = await self.watch(socket, end, signals)
        if msg is delivery.WAKE:
            if end - time.monotonic() <= 0.006:
                return delivery.DUE
            self.deadline = end
            self.early = True
            self.counters["early"] += 1
        return msg

    async def reset(self):
        self.finish = 0.0
        self.priority = False
        self.check_at = 0.0
        await super().reset()
