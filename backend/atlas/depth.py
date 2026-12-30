"""Read-only depth, trade tape, index and native candles for the contract workspace."""

import asyncio
import logging

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from . import binance
from .capacity import wait_for_space
from .market import MINUTE, SYMBOLS, normalize, now, number
from .store import connect, connection_options
from .worker import rest

FRAMES = {"5m": "5m", "15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d"}


class IndexBatch:
    """All concurrent contracts share one quote-currency lookup per cycle."""

    def __init__(self):
        self.expires = 0
        self.pending = None

    async def get(self, client, symbol):
        clock = asyncio.get_running_loop().time
        if self.pending is None or (self.pending.done() and clock() >= self.expires):
            self.expires = clock() + 4.95
            self.pending = asyncio.create_task(rest(client, "premiumIndex"))
        rows = await asyncio.shield(self.pending)
        key = symbol
        return next(item for item in rows if item["symbol"] == key)


async def snapshot(client, symbol, batch, *, connection=connect):
    books, trades, idx = await asyncio.gather(
        rest(client, "depth", symbol=symbol, limit=20),
        rest(client, "aggTrades", symbol=symbol, limit=32),
        batch.get(client, symbol),
    )
    book = books
    trades = [binance.trade(dict(r, s=symbol)) for r in reversed(trades)]
    depth = {
        side: [[number(r[0]), number(r[1])] for r in book[side][:12]]
        for side in ("asks", "bids")
    }
    depth["ts"] = int(book["T"])
    tape = [
        dict(
            id=r["tradeId"],
            ts=int(r["ts"]),
            px=number(r["px"]),
            sz=number(r["sz"]),
            side=r["side"],
        )
        for r in trades
    ]
    idx_at = int(idx["time"])
    idx_price = number(idx["indexPrice"])
    stamp = now()
    await wait_for_space()
    await asyncio.to_thread(
        save_snapshot, connection, symbol, depth, tape, idx_at, idx_price, stamp
    )


def save_snapshot(connection, symbol, depth, tape, idx_at, idx_price, stamp):
    with connection() as db:
        db.execute(
            """INSERT INTO market_depth VALUES (%s,%s,%s,%s,%s) ON CONFLICT(symbol) DO UPDATE
          SET received=excluded.received, book=excluded.book, trades=excluded.trades,idx=excluded.idx
          WHERE market_depth.received <= excluded.received AND (market_depth.book,market_depth.trades,market_depth.idx)
            IS DISTINCT FROM (excluded.book,excluded.trades,excluded.idx)""",
            (
                symbol,
                stamp,
                Jsonb(depth),
                Jsonb(tape),
                Jsonb(dict(ts=idx_at, price=idx_price)),
            ),
        )

        if idx_price > 0:
            db.execute(
                """INSERT INTO derivative_minutes(symbol,name,bucket,ts,payload)
                SELECT symbol,'basis',%s,%s,jsonb_build_object('bp',10000*((payload->>'markPx')::numeric/%s-1),'mark_ts',ts,'index_ts',%s)
                FROM channels WHERE symbol=%s AND name='mark-price' AND abs(ts-%s)<=5000
                ON CONFLICT(symbol,name,bucket) DO UPDATE SET ts=excluded.ts,payload=excluded.payload WHERE excluded.ts>derivative_minutes.ts""",
                (idx_at // MINUTE * MINUTE, idx_at, idx_price, idx_at, symbol, idx_at),
            )


def prune_seconds(connection, symbol, end):
    with connection() as db:
        db.execute(
            "DELETE FROM interval_bars WHERE symbol=%s AND frame='1s' AND ts < %s",
            (symbol, end - 86_400_000),
        )


async def expire_seconds(client, symbol, *, connection=connect):
    await asyncio.to_thread(prune_seconds, connection, symbol, now())


async def native(client, symbol, frame, exchange_frame, *, connection=connect):
    raw = await rest(
        client, "klines", symbol=symbol, interval=exchange_frame, limit=180
    )
    await wait_for_space()
    await asyncio.to_thread(save_native, connection, symbol, frame, raw)


def save_native(connection, symbol, frame, raw):
    # Preserve upstream corrections while skipping unchanged conflicts before
    # they lock and dirty a page. Never reopen a confirmed bar with a stale snapshot.
    values = {}
    for item in raw:
        ts, payload = normalize("candle1m", item)
        if ts not in values or not values[ts]["closed"]:
            values[ts] = dict(**payload, count=1)
    if not values:
        return
    with connection() as db:
        db.execute(
            """INSERT INTO interval_bars(symbol,frame,ts,payload)
            SELECT %s,%s,u.ts,u.payload FROM unnest(%s::bigint[],%s::jsonb[]) AS u(ts,payload)
            LEFT JOIN interval_bars b ON b.symbol=%s AND b.frame=%s AND b.ts=u.ts
            WHERE b.payload IS DISTINCT FROM u.payload
            ORDER BY u.ts
            ON CONFLICT(symbol,frame,ts) DO UPDATE SET payload=excluded.payload
            WHERE interval_bars.payload IS DISTINCT FROM excluded.payload
              AND ((excluded.payload->>'closed')::boolean OR NOT (interval_bars.payload->>'closed')::boolean)""",
            (
                symbol,
                frame,
                list(values),
                [Jsonb(v) for v in values.values()],
                symbol,
                frame,
            ),
        )


async def poll(fn, seconds, *args, fixed_rate=False, offset=0, connection=connect):
    if offset:
        await asyncio.sleep(offset)
    clock = asyncio.get_running_loop().time
    while True:
        started = clock()
        try:
            await wait_for_space()
            await fn(*args, connection=connection)
        except Exception as exc:
            logging.warning("%s %s: %s", fn.__name__, args[1], type(exc).__name__)
        delay = seconds - ((clock() - started) % seconds) if fixed_rate else seconds
        await asyncio.sleep(delay)


async def run(client):
    batch = IndexBatch()
    pool = ConnectionPool(
        kwargs=connection_options()
        | {
            "application_name": "atlas_public_data",
            "options": "-c lock_timeout=1500 -c statement_timeout=6000",
        },
        min_size=1,
        max_size=3,
        timeout=3,
        open=False,
    )
    pool.open()
    try:
        async with asyncio.TaskGroup() as group:
            for i, symbol in enumerate(SYMBOLS):
                group.create_task(
                    poll(
                        expire_seconds,
                        300,
                        client,
                        symbol,
                        offset=i * 0.55,
                        connection=pool.connection,
                    )
                )
                group.create_task(
                    poll(
                        snapshot,
                        16,
                        client,
                        symbol,
                        batch,
                        fixed_rate=True,
                        offset=16 * i / len(SYMBOLS),
                        connection=pool.connection,
                    )
                )
                for j, (frame, value) in enumerate(FRAMES.items()):
                    group.create_task(
                        poll(
                            native,
                            90,
                            client,
                            symbol,
                            frame,
                            value,
                            offset=(i * len(FRAMES) + j) * 0.16,
                            connection=pool.connection,
                        )
                    )
    finally:
        await asyncio.to_thread(pool.close)
