"""Public-only Binance transport and a separate offline source through the same durable consumer."""

import asyncio
import json
import logging
import os
import time
from collections import Counter, deque

import httpx
import nats
import redis.asyncio as redis
from nats.js.api import StorageType, StreamConfig
from nats.js.errors import NotFoundError
from psycopg.errors import DeadlockDetected
from websockets.asyncio.client import connect as ws_connect

from . import automatic_relations, binance, binance_stream, fast_book
from .alerts import Preview, evaluate, flush_one
from .capacity import BACKFILL_BYTES, wait_for_space
from .display import SUBJECT
from .events import SOURCES, FixtureProvider, import_batch
from .frame_batch import FrameBatch
from .market import (
    FIXTURE_PRECISIONS,
    INSTRUMENTS,
    MINUTE,
    SYMBOLS,
    fixture_bar,
    fixture_frames,
    now,
)
from .store import apply, connect, missing

MODE = os.environ.get("MARKET_MODE", "idle")
LOG = logging.getLogger("atlas.worker")
WINDOW = 1440  # Per-recovery request and disk budget, in 1m bars.
STREAM = "ATLAS_RAW"
REST = binance.FUTURES + "/fapi/v1/"
REST_INTERVALS = {
    "exchangeInfo": 0.8,
    "klines": 0.15,
    "depth": 0.15,
    "aggTrades": 0.15,
    "openInterest": 0.15,
}
rest_locks = {path: asyncio.Lock() for path in REST_INTERVALS}
next_rest_request = {}
rest_metrics = Counter(
    binance_rest_requests_total=0,
    binance_rest_errors_total=0,
    binance_rest_rate_limited_total=0,
)
recovery_metrics = {}


async def publish(js, symbol, channel, data, *, remaining=None):
    await wait_for_space()
    frame = dict(
        schema_version=1,
        source=MODE,
        symbol=symbol,
        channel=channel,
        received=now(),
        data=data,
    )
    encoded = json.dumps(frame, separators=(",", ":")).encode()
    if remaining is not None and len(encoded) > remaining:
        return 0
    await js.publish(SUBJECT, encoded, timeout=10)
    return len(encoded)


async def fixture(js):
    end = now() // MINUTE * MINUTE
    with connect() as db:
        for index, source in enumerate(SOURCES, 1):
            provider = FixtureProvider(source, end - index * MINUTE)
            cursor = db.execute(
                "SELECT cursor_value FROM source_cursors WHERE source=%s", (source,)
            ).fetchone()
            batch = await provider.fetch_latest(
                cursor["cursor_value"] if cursor else None
            )
            import_batch(db, source, batch)
    for symbol in SYMBOLS:
        digits = FIXTURE_PRECISIONS.get(symbol, 2)
        meta = dict(
            instId=symbol,
            instType="SWAP",
            state="live",
            ctType="linear",
            settleCcy="USDT",
            lotSz="0.001",
            tickSz=f"{10**-digits:.{digits}f}",
            ctVal="1",
            ctValCcy=symbol.removesuffix("USDT"),
            ts=str(now()),
        )
        await publish(js, symbol, "instruments", [meta])
        for start in range(end - WINDOW * MINUTE, end, 120 * MINUTE):
            await publish(
                js,
                symbol,
                "candle1m",
                [
                    fixture_bar(symbol, t)
                    for t in range(start, min(end, start + 120 * MINUTE), MINUTE)
                ],
            )
    while True:
        for symbol in SYMBOLS:
            for channel, data in fixture_frames(symbol, now()):
                await publish(js, symbol, channel, data)
        await asyncio.sleep(4)


async def rest(client, path, **params):
    if path in REST_INTERVALS:
        async with rest_locks[path]:
            clock = asyncio.get_running_loop().time
            await asyncio.sleep(max(0, next_rest_request.get(path, 0) - clock()))
            next_rest_request[path] = clock() + REST_INTERVALS[path]
    rest_metrics["binance_rest_requests_total"] += 1
    try:
        res = await client.get(REST + path, params=params)
        if res.status_code == 429:
            rest_metrics["binance_rest_rate_limited_total"] += 1
        res.raise_for_status()
        body = res.json()
        if path == "klines":
            clock = now()
            return [binance.kline(r, clock) for r in body]
    except (httpx.HTTPError, ValueError, KeyError):
        rest_metrics["binance_rest_errors_total"] += 1
        raise
    return body


def _missing_snapshot(symbol, end):
    with connect() as db:
        return missing(db, symbol, end - (WINDOW - 1) * MINUTE, end)


async def backfill(client, js, symbol):
    end = now() // MINUTE * MINUTE - MINUTE
    gaps = await asyncio.to_thread(_missing_snapshot, symbol, end)
    count = 0
    remaining = BACKFILL_BYTES
    for start, last in reversed(gaps):
        after = last + MINUTE
        while after > start and remaining:
            await wait_for_space()
            batch = await rest(
                client,
                "klines",
                symbol=symbol,
                interval="1m",
                endTime=after - 1,
                limit="100",
            )
            valid = [r for r in batch if start <= int(r[0]) < after and r[8] == "1"]
            if not valid:
                break
            written = await publish(js, symbol, "candle1m", valid, remaining=remaining)
            if not written:
                break
            remaining -= written
            count += len(valid)
            after = min(int(r[0]) for r in valid)

    prefix = "recovery_" + symbol.removesuffix("USDT").lower()
    recovery_metrics.update(
        {
            prefix + "_checked_seconds": end / 1000 + 60,
            prefix + "_bars_requested": sum((b - a) // MINUTE + 1 for a, b in gaps),
            prefix + "_bars_published": count,
            prefix + "_frame_bytes": BACKFILL_BYTES - remaining,
        }
    )


_connect_lock = asyncio.Lock()
_next_dial = 0.0


async def throttle_dial():
    """Share one Binance handshake budget across books, prints and durable feeds."""
    global _next_dial
    async with _connect_lock:
        clock = asyncio.get_running_loop().time
        await asyncio.sleep(max(0, _next_dial - clock()))
        _next_dial = clock() + 0.4


async def socket(js, symbol):
    await throttle_dial()
    streams = "/".join(
        symbol.lower() + "@" + name
        for name in ("ticker", "markPrice@1s", "kline_1m", "aggTrade")
    )
    seconds = binance_stream.Seconds()
    async with ws_connect(
        binance.MARKET + "/stream?streams=" + streams, open_timeout=10, proxy=None
    ) as ws:
        while True:
            row = json.loads(await asyncio.wait_for(ws.recv(), 20))["data"]
            if row["s"] != symbol:
                raise ValueError("symbol mismatch")
            if row["e"] == "aggTrade":
                bars = seconds.add(row)
                if bars:
                    await publish(js, symbol, "candle1s", bars)
            else:
                for channel, data in binance_stream.frames(symbol, row):
                    await publish(js, symbol, channel, data)


async def interest(js, client, symbol):
    while True:
        row = await rest(client, "openInterest", symbol=symbol)
        mark = await rest(client, "premiumIndex", symbol=symbol)
        if row["symbol"] != symbol or mark["symbol"] != symbol:
            raise ValueError("symbol mismatch")
        qty = row["openInterest"]
        usd = (
            float(qty) * float(mark["markPrice"])
            if abs(int(mark["time"]) - int(row["time"])) < 5000
            else None
        )
        await publish(
            js,
            symbol,
            "open-interest",
            [dict(instId=symbol, ts=row["time"], oi=qty, oiCcy=qty, oiUsd=usd)],
        )
        await asyncio.sleep(30)


async def public_symbol(js, client, symbol, cache):
    failures = 0
    while True:
        try:
            meta = binance.contract(await rest(client, "exchangeInfo"), symbol)
            await publish(js, symbol, "instruments", [meta])
            async with asyncio.TaskGroup() as group:
                group.create_task(socket(js, symbol))
                group.create_task(interest(js, client, symbol))
                # Both streams write to JetStream during REST recovery.
                warming = True
                while True:
                    recent = await rest(
                        client, "klines", symbol=symbol, interval="1m", limit=100
                    )
                    await publish(js, symbol, "candle1m", recent)
                    await backfill(client, js, symbol)
                    failures = 0
                    # The first REST sample can show a forming bar whose close
                    # preceded the WS subscription. Reconcile after the dial
                    # queue drains, then return to the five-minute cadence.
                    await asyncio.sleep(18 if warming else 300)
                    warming = False
        except (
            ValueError,
            KeyError,
            TypeError,
            httpx.HTTPError,
            ExceptionGroup,
        ) as exc:
            await cache.incr("reconnect:" + symbol)
            failures += 1
            LOG.warning("%s recovering %s", symbol, type(exc).__name__)
            await asyncio.sleep(min(60, 2 ** min(failures, 6)))


def persist_frames(db, messages):
    accepted, rejected, changed = [], [], set()
    batch = FrameBatch()
    for message in messages:
        mark = len(batch.writes)
        evt = {}
        try:
            evt = json.loads(message.data)
            if not isinstance(evt, dict):
                raise TypeError("invalid payload")
            apply(batch, evt)
            if evt["channel"] == "candle1m" and any(r[8] == "1" for r in evt["data"]):
                changed.add(evt["symbol"])
        except (ValueError, KeyError, TypeError, IndexError, OverflowError):
            del batch.writes[mark:]
            rejected.append((message, evt if isinstance(evt, dict) else {}))
        else:
            accepted.append(message)
    with db.transaction():
        with db.pipeline():
            batch.flush(db)
        for symbol in changed:
            evaluate(db, symbol)
    return accepted, rejected


async def persist(js, cache):
    sub = await js.pull_subscribe(SUBJECT, durable="atlas_storage_v1", stream=STREAM)
    durations = deque(maxlen=2000)
    last_report = 0
    with connect() as db:
        while True:
            await wait_for_space()
            try:
                # Bound the wait for a partially filled JetStream pull during quiet markets.
                messages = await sub.fetch(96, timeout=0.065)
            except nats.errors.TimeoutError:
                continue
            started = time.perf_counter_ns()
            try:
                # Keep exchange sockets responsive during synchronous PG pipeline flushes.
                accepted, rejected = await asyncio.to_thread(
                    persist_frames, db, messages
                )
            except DeadlockDetected:
                LOG.warning(
                    "market batch deadlocked; retrying %d frames", len(messages)
                )
                for message in messages:
                    await message.nak(delay=1)
                continue
            for message, evt in rejected:
                LOG.warning("invalid %s %s", evt.get("symbol"), evt.get("channel"))
                if evt.get("symbol") in SYMBOLS:
                    await cache.setex(
                        "invalid:" + evt["symbol"],
                        120,
                        str(evt.get("channel", "invalid"))[:32],
                    )
                await message.term()
            if rejected:
                await cache.incrby("frames_invalid", len(rejected))
            if accepted:
                durations.append((time.perf_counter_ns() - started) / 1e6)
                await cache.incrby("frames_written", len(accepted))
                if now() - last_report > 5000:
                    ordered = sorted(durations)
                    await cache.hset(
                        "worker_timings",
                        mapping={
                            str(p): ordered[int((len(ordered) - 1) * p / 100)]
                            for p in (50, 95, 99)
                        },
                    )
                    last_report = now()
                await cache.set("last_write", now(), ex=300)
                for message in accepted:
                    await message.ack()


def _flush_preview(sender):
    with connect() as db:
        flush_one(db, sender)


async def previews():
    sender = Preview()
    while True:
        await asyncio.to_thread(_flush_preview, sender)
        await asyncio.sleep(3)


async def heartbeat(cache):
    while True:
        await cache.mset(
            {"worker": now(), "worker_release": os.getenv("ATLAS_RELEASE", "local")}
        )
        await cache.expire("worker", 20)
        if MODE == "binance":
            await cache.hset(
                "market_observations",
                mapping={**rest_metrics, **recovery_metrics, **fast_book.metrics()},
            )
        await asyncio.sleep(5)


async def main():
    if MODE not in ("idle", "fixture", "binance"):
        raise ValueError("unknown MARKET_MODE")
    with connect() as db:
        # Only manage entries owned by the local catalog. Keep macro entities intact.
        db.execute("DELETE FROM event_entity_registry WHERE id LIKE 'contract:%'")
        for symbol, entry in INSTRUMENTS.items():
            aliases = list(dict.fromkeys([symbol, symbol.removesuffix("USDT"), entry["name"], *entry["aliases"]]))
            db.execute(
                "INSERT INTO event_entity_registry(id,name,aliases,instruments) VALUES (%s,%s,%s,%s)",
                ("contract:" + symbol, entry["name"], aliases, ["binance:" + symbol]),
            )
    nc = await nats.connect("nats://nats:4222")
    js = nc.jetstream()
    try:
        await js.stream_info(STREAM)
    except NotFoundError:
        await js.add_stream(
            config=StreamConfig(
                name=STREAM,
                subjects=[SUBJECT],
                storage=StorageType.FILE,
                max_age=2 * 86400,
                max_bytes=5_000_000_000,
            )
        )
    async with (
        redis.from_url("redis://redis") as cache,
        httpx.AsyncClient(timeout=12) as client,asyncio.TaskGroup() as group
    ):
        group.create_task(persist(js, cache))
        group.create_task(heartbeat(cache))
        group.create_task(previews())
        if MODE != "idle":
            group.create_task(automatic_relations.run())
        if MODE == "fixture":
            group.create_task(fixture(js))
        elif MODE == "binance":
            from . import fast_tape, screen_cache

            group.create_task(
                fast_book.run(cache, throttle_dial, screen_cache.broadcast)
            )
            group.create_task(
                fast_tape.run(cache, throttle_dial, screen_cache.broadcast)
            )
            for symbol in SYMBOLS:
                group.create_task(public_symbol(js, client, symbol, cache))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
