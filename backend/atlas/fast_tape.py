"""Bounded, public trades-all snapshots for display, independent of the alert and order paths."""

import asyncio
import json
import logging
import math
from collections import deque

from redis.exceptions import RedisError
from websockets.asyncio.client import connect

from . import binance
from .market import SYMBOLS, now

CHANNEL = "trades-all"
ENDPOINT = binance.MARKET + "/ws"
PREFIX = "tape:"
LIMIT = 32
TTL = 6
BATCH = 0.04


def trade(data, clock):
    if not isinstance(data, dict) or data.get("side") not in ("buy", "sell"):
        return None
    ident = data.get("tradeId")
    if (
        not isinstance(ident, str)
        or not 1 <= len(ident) <= 40
        or not ident.isascii()
        or not ident.isdecimal()
    ):
        return None
    if type(data.get("ts")) not in (str, int):
        return None
    if any(type(data.get(k)) not in (str, int, float) for k in ("px", "sz")):
        return None
    try:
        ts = int(data["ts"])
        price, size = float(data["px"]), float(data["sz"])
    except (OverflowError, ValueError):
        return None
    if not -1_000 <= clock - ts < 30_000 or not all(
        math.isfinite(n) and n > 0 for n in (price, size)
    ):
        return None
    return {"id": ident, "ts": ts, "px": price, "sz": size, "side": data["side"]}


def ingest(frame, received, tapes, dirty):
    if not isinstance(frame, dict) or not isinstance(frame.get("arg"), dict):
        return
    arg = frame["arg"]
    symbol = arg.get("instId")
    if (
        arg.get("channel") != CHANNEL
        or symbol not in SYMBOLS
        or not isinstance(frame.get("data"), list)
    ):
        return
    for row in frame["data"][:LIMIT]:
        if not isinstance(row, dict) or row.get("instId") != symbol:
            continue
        item = trade(row, received)
        if not item or received - item["ts"] >= 2500:
            continue
        # Separate bounded windows per instrument. Multiple trades can share a
        # millisecond; exchange identifiers must not be coerced to JS numbers.
        ring = tapes[symbol]
        if any(t["id"] == item["id"] for t in ring):
            continue
        ring.append(item)
        dirty.add(symbol)


def key(row):
    return row["ts"], int(row["id"])


async def publish(cache, tapes, dirty, broadcast=None):
    while True:
        await asyncio.sleep(BATCH)
        if not dirty:
            continue
        clock = now()
        pipe = cache.pipeline(transaction=False)
        # No await between copying the dirty set and clearing it.
        for symbol in dirty:
            items = sorted(tapes[symbol], key=key, reverse=True)
            body = {"symbol": symbol, "received": clock, "items": items}
            value = json.dumps(body, separators=(",", ":"))
            pipe.setex(PREFIX + symbol, TTL, value)
            if broadcast:
                broadcast(pipe, PREFIX + symbol, value)
        dirty.clear()
        await asyncio.wait_for(pipe.execute(), 1)


async def receive(ws, tapes, dirty):
    await ws.send(
        json.dumps(
            {
                "method": "SUBSCRIBE",
                "params": [s.lower() + "@aggTrade" for s in SYMBOLS],
                "id": 1,
            }
        )
    )
    while True:
        frame = json.loads(await ws.recv())
        if "code" in frame:
            raise ValueError("trade subscription rejected")
        if frame.get("e") == "aggTrade":
            ingest(
                {
                    "arg": {"instId": frame["s"], "channel": CHANNEL},
                    "data": [binance.trade(frame)],
                },
                now(),
                tapes,
                dirty,
            )


def failure_type(exc):
    """Report the underlying class without logging headers or frame contents."""
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    return type(exc).__name__


async def run(cache, throttle=None, broadcast=None):
    delay = 1
    loop = asyncio.get_running_loop()
    while True:
        started = loop.time()
        tapes = {symbol: deque(maxlen=LIMIT) for symbol in SYMBOLS}
        dirty = set()
        try:
            if throttle is not None:
                await throttle()
            async with (
                connect(ENDPOINT, open_timeout=10, proxy=None) as ws,
                asyncio.TaskGroup() as group,
            ):
                group.create_task(receive(ws, tapes, dirty))
                group.create_task(publish(cache, tapes, dirty, broadcast))
        except Exception as exc:  # noqa: BLE001 - never stop the primary market worker for display data
            logging.getLogger(__name__).warning(
                "Display tape unavailable: %s", failure_type(exc)
            )
            if loop.time() - started >= 60:
                delay = 1
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)


async def latest(cache, symbol, cursor):
    """Current chart only. Redis failure or malformed data must leave the socket open."""
    try:
        async with asyncio.timeout(0.04):
            payload = await cache.get(PREFIX + symbol)
        return from_payload(payload, symbol, cursor)
    except (TimeoutError, OSError, RedisError):
        return None


def from_payload(payload, symbol, cursor):
    try:
        if not payload or len(payload) > 24_000:
            return None
        data = json.loads(payload)
        clock = now()
        if not isinstance(data, dict) or data.get("symbol") != symbol:
            return None
        received = data.get("received")
        if type(received) is not int or not -1000 <= clock - received < TTL * 1000:
            return None
        if not isinstance(data.get("items"), list):
            return None
        result = {}
        for row in data["items"][:LIMIT]:
            if not isinstance(row, dict):
                continue
            item = trade({**row, "tradeId": row.get("id")}, clock)
            if item and (cursor is None or key(item) > cursor):
                result[item["id"]] = item
        if result:
            items = sorted(result.values(), key=key, reverse=True)
            if clock - items[0]["ts"] < TTL * 1000:
                return {"symbol": symbol, "received": received, "items": items}
    except (ValueError, TypeError, RecursionError):
        pass
    return None
