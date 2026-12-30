"""One outstanding display snapshot and one WebSocket receive per desktop.

An active reader may wake early on a fresh bulletin or trade. These signals do
not contain data or represent an ordered queue. The respective sources still
own the cursors, freshness checks and actual content.
"""

import asyncio
import time
from collections import Counter

BUDGET = 0.012
STALE = 2.5
DUE = object()
WAKE = object()
COUNTERS = ("snapshots", "delayed", "early", "expired", "resets")


class Bell:
    """Share one future per update, with no retained list of past listeners."""

    def __init__(self):
        self._next = None

    def upcoming(self):
        if self._next is None:
            self._next = asyncio.get_running_loop().create_future()
        return self._next

    def ring(self):
        ready, self._next = self._next, None
        if ready is not None and not ready.done():
            ready.set_result(None)


async def release(task):
    if task is not None:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class Desktop:
    def __init__(self, counters=None):
        self.counters = Counter() if counters is None else counters
        self.pending = None
        self.inbox = None
        self.started = 0.0
        self.early = False
        self.deadline = 0.0

    @property
    def expired(self):
        return self.pending is not None and time.monotonic() - self.started >= STALE

    def check_receive(self):
        """Propagate a disconnect received during the asynchronous snapshot.

        A completed subscription stays in the inbox until wait() consumes it.
        Starlette must not send a frame after the receive saw a disconnect.
        """
        if self.inbox is not None and self.inbox.done():
            self.inbox.result()

    async def snapshot(self, build, *args, fallback=None):
        if self.pending is None:
            # A change notification between two regular frames does not
            # justify another history query or indicator calculation.
            if self.early:
                return None
            self.started = time.monotonic()
            self.pending = asyncio.create_task(build(*args))
            self.counters["snapshots"] += 1
        if not self.pending.done() and not self.early:
            budget, changes = fallback if fallback is not None else (BUDGET, ())
            # When PostgreSQL is the only quote source, use the spare part
            # of this frame. An arriving story, trade or command preempts it.
            waiting = (self.pending, *changes)
            if self.inbox is not None:
                waiting += (self.inbox,)
            await asyncio.wait(
                waiting, timeout=budget, return_when=asyncio.FIRST_COMPLETED
            )
        if not self.pending.done():
            self.counters["delayed"] += 1
            if self.expired:
                self.counters["expired"] += 1
            return None
        task, self.pending = self.pending, None
        return task.result()

    async def wait(self, socket, timeout, alarms=()):
        """Read user input immediately, even while coalescing rapid market updates."""
        if self.inbox is None:
            self.inbox = asyncio.create_task(socket.receive_json())
        started = time.monotonic()
        if self.early:
            timeout = max(0.005, self.deadline - started)
        else:
            self.deadline = started + timeout
        # At most one extra delivery between two regular snapshots.
        signals = () if self.early else tuple(a for a in alarms if a is not None)
        await asyncio.wait(
            (self.inbox, *signals), timeout=timeout, return_when=asyncio.FIRST_COMPLETED
        )
        ringing = any(signal.done() for signal in signals)
        if ringing and not self.inbox.done():
            delay = min(0.028, timeout) - (time.monotonic() - started)
            if delay > 0:
                await asyncio.wait((self.inbox,), timeout=delay)
        self.early = False
        if self.inbox.done():
            task, self.inbox = self.inbox, None
            return task.result()
        if ringing and time.monotonic() - started < timeout - 0.008:
            self.early = True
            self.counters["early"] += 1
            return WAKE
        return DUE

    async def reset(self):
        self.early = False
        task, self.pending = self.pending, None
        if task is not None:
            self.counters["resets"] += 1
        await release(task)

    async def close(self):
        task, self.inbox = self.inbox, None
        await release(task)
        await self.reset()
