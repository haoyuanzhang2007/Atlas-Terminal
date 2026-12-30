"""Loss-tolerant display-only snapshots. No exchange credentials or durable writes."""

import asyncio
import itertools
import json
import logging
import math
from collections import Counter, deque

from redis.exceptions import RedisError
from websockets.asyncio.client import connect

from .binance import PUBLIC
from .market import SYMBOLS, now

PREFIX = "display:"
LOG = logging.getLogger(__name__)
BOOK_TTL = 3
LATENCIES = deque(maxlen=2000)
COUNTERS = Counter(
    books_received_total=0,
    books_superseded_total=0,
    books_batched_total=0,
    books_written_total=0,
    books_cache_error_total=0,
    books_skipped_total=0,
)


def metrics():
    result = dict(COUNTERS)
    ordered = sorted(LATENCIES)
    if ordered:
        for p in (50, 95, 99):
            result[f"books_source_age_ms_p{p}"] = ordered[
                math.ceil(len(ordered) * p / 100) - 1
            ]
    return result


class LatestBooks:
    """Single-loop mailbox for complete books5 snapshots, never incremental data."""

    def __init__(self):
        self.pending = {}
        self.ready = asyncio.Event()

    async def setex(self, key, ttl, value):
        # Only validated keys from subscribe() reach here. At most one pending
        # snapshot per instrument, even while an earlier pipeline is stalled.
        if key in self.pending:
            COUNTERS["books_superseded_total"] += 1
        self.pending[key] = ttl, value
        self.ready.set()

    async def publish(self, cache, broadcast=None):
        while True:
            await self.ready.wait()
            # A short window combines neighboring books into one round trip.
            await asyncio.sleep(0.004)
            batch, self.pending = self.pending, {}
            self.ready.clear()
            try:
                pipe = cache.pipeline(transaction=False)
                for key, (ttl, value) in batch.items():
                    pipe.setex(key, ttl, value)
                    if broadcast:
                        broadcast(pipe, key, value)
                async with asyncio.timeout(0.75):
                    await pipe.execute()
                COUNTERS["books_batched_total"] += 1
                COUNTERS["books_written_total"] += len(batch)
            except (RedisError, OSError, TimeoutError):
                # Never replay old snapshots on recovery. The desktop already
                # falls back to the slower depth view when a quote expires.
                COUNTERS["books_cache_error_total"] += 1
                COUNTERS["books_skipped_total"] += len(batch)
                await asyncio.sleep(0.05)


def snapshot(frame, received):
    """Bad levels or an error for one listing must not invalidate other books."""
    try:
        return _snapshot(frame, received)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, OverflowError):
        return None


def _snapshot(frame, received):
    arg = frame.get("arg", {})
    symbol = arg.get("instId")
    if arg.get("channel") != "books5" or symbol not in SYMBOLS or not frame.get("data"):
        return None
    row = frame["data"][0]
    if type(row["ts"]) not in (int, str):
        return None
    ts = int(row["ts"])
    if not -1000 <= received - ts < 2500:
        return None
    book = {"ts": ts}
    for side in ("asks", "bids"):
        if not isinstance(row[side], list) or not all(
            isinstance(level, list)
            and len(level) >= 2
            and all(type(n) in (int, float, str) for n in level[:2])
            for level in row[side][:5]
        ):
            return None
        levels = [[float(p), float(q)] for p, q, *_ in row[side][:5]]
        if not levels or not all(
            math.isfinite(n) and n > 0 for pair in levels for n in pair
        ):
            return None
        if any(
            (a[0] >= b[0] if side == "asks" else a[0] <= b[0])
            for a, b in itertools.pairwise(levels)
        ):
            return None
        book[side] = levels
    if book["asks"][0][0] <= book["bids"][0][0]:
        return None
    return {"symbol": symbol, "book": book, "received": received}


async def subscribe(ws, cache):
    await ws.send(
        json.dumps(
            {
                "method": "SUBSCRIBE",
                "params": [s.lower() + "@depth5@100ms" for s in SYMBOLS],
                "id": 1,
            }
        )
    )
    seen = {}
    while True:
        async with asyncio.timeout(20):
            payload = await ws.recv()
        try:
            frame = json.loads(payload)
        except ValueError:
            continue
        if not isinstance(frame, dict):
            continue
        if "code" in frame:
            LOG.warning("depth subscription rejected")
            continue
        if frame.get("e") != "depthUpdate":
            continue
        frame = {
            "arg": {"instId": frame.get("s"), "channel": "books5"},
            "data": [
                {"ts": frame.get("T"), "bids": frame.get("b"), "asks": frame.get("a")}
            ],
        }
        item = snapshot(frame, now())
        if item and item["book"]["ts"] > seen.get(item["symbol"], 0):
            COUNTERS["books_received_total"] += 1
            LATENCIES.append(item["received"] - item["book"]["ts"])
            await cache.setex(
                PREFIX + item["symbol"],
                BOOK_TTL,
                json.dumps(item, separators=(",", ":")),
            )
            seen[item["symbol"]] = item["book"]["ts"]


async def run(cache, throttle=None, broadcast=None):
    delay = 1
    loop = asyncio.get_running_loop()
    while True:
        started = loop.time()
        try:
            if throttle is not None:
                await throttle()
            mailbox = LatestBooks()
            async with (
                connect(PUBLIC + "/ws", open_timeout=10, proxy=None) as ws,
                asyncio.TaskGroup() as group,
            ):
                group.create_task(mailbox.publish(cache, broadcast))
                group.create_task(subscribe(ws, mailbox))
        except Exception as exc:  # noqa: BLE001 - reconnect this display feed independently
            cause = exc
            while isinstance(cause, BaseExceptionGroup):
                cause = cause.exceptions[0]
            LOG.warning("book feed unavailable: %s", type(cause).__name__)
            if loop.time() - started >= 60:
                delay = 1
            await asyncio.sleep(delay)
            delay = min(30, delay * 2)


async def latest(cache, symbol):
    try:
        async with asyncio.timeout(0.04):
            payload = await cache.get(PREFIX + symbol)
        return from_payload(payload, symbol)
    except (TimeoutError, OSError, RedisError):
        return None


def from_payload(payload, symbol):
    try:
        if payload and len(payload) <= 4096:
            item = json.loads(payload)
            current = now()
            if (
                item["symbol"] == symbol
                and type(item["received"]) is int
                and -1000 <= current - item["received"] < BOOK_TTL * 1000
            ):
                clean = snapshot(
                    {
                        "arg": {"instId": symbol, "channel": "books5"},
                        "data": [item["book"]],
                    },
                    current,
                )
                if clean and -1000 <= item["received"] - clean["book"]["ts"] < 2500:
                    clean["received"] = item["received"]
                    return clean
    except (KeyError, ValueError, TypeError, RecursionError):
        pass
    return None
