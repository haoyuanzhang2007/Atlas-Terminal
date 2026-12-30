"""Opt-in market feed, only public exchange data and Atlas bars."""

import asyncio
import json
import logging
import os
from collections import defaultdict

import httpx
import websockets

from . import equationnews
from .event_ai import enqueue
from .market import MINUTE, SYMBOLS, is_contract_base, now
from .move_events import (
    CRYPTO,
    LABELS,
    WALLET,
    Bursts,
    Event,
    activity,
    liquidations,
    number,
    story,
    whale,
)
from .store import connect

HTTP = {
    "tree": "https://tree.news/api/news?limit=100",
    "binancenews": "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query?type=1&pageNo=1&pageSize=20",
    "bybitnews": "https://api.bybit.com/v5/announcements/index?locale=en-US&limit=50",
}
SOCKET = {
    "tree": "wss://tree.news/ws",
    "binance": "wss://fstream.binance.com/market/ws/!forceOrder@arr",
    "bybit": "wss://stream.bybit.com/v5/public/linear",
    "whale": "wss://api.hyperliquid.xyz/ws",
}
SUBS = {
    "binance": [],
    "bybit": [
        {
            "op": "subscribe",
            "args": ["allLiquidation." + coin + "USDT" for coin in CRYPTO],
        }
    ],
    "whale": [
        {"method": "subscribe", "subscription": {"type": "trades", "coin": coin}}
        for coin in CRYPTO
    ],
}
HEARTBEAT = {
    "whale": '{"method":"ping"}',
    "bybit": '{"op":"ping"}',
}


def scan(stamp):
    cutoff = stamp // MINUTE * MINUTE
    units = {}
    bars = defaultdict(list)
    interest = defaultdict(list)
    with connect() as db:
        db.execute("SET LOCAL statement_timeout='4s'")
        for r in db.execute(
            "SELECT symbol,payload FROM channels WHERE name='instruments'"
        ):
            p = r["payload"]
            if r["symbol"] in SYMBOLS and is_contract_base(
                r["symbol"], p.get("ctValCcy")
            ):
                units[r["symbol"]] = number(p["ctVal"])
        args = (list(SYMBOLS), cutoff - 31 * MINUTE, cutoff)
        for r in db.execute(
            """SELECT symbol,ts,o,c,vol FROM candles
             WHERE symbol=ANY(%s) AND ts>=%s AND ts<%s AND closed ORDER BY ts DESC""",
            args,
        ):
            bars[r["symbol"]].append(r)
        for r in db.execute(
            """SELECT symbol,bucket,(payload->>'oi')::float8 qty,
             (payload->>'oiUsd')::float8 usd FROM derivative_minutes
             WHERE symbol=ANY(%s) AND name='open-interest' AND bucket>=%s AND bucket<%s
             ORDER BY bucket DESC""",
            (args[0], cutoff - 6 * MINUTE, cutoff),
        ):
            interest[r["symbol"]].append(r)
    events = [
        event
        for s, u in units.items()
        if (event := activity(s, stamp, bars[s], interest[s], u))
    ]
    return units, events, window_error(cutoff, units, bars, interest)


def window_error(cutoff, units, bars, interest):
    # A five-minute change only needs its exact endpoints. Missing observations
    # in one contract must not suppress other contracts or volume signals.
    gaps = defaultdict(list)
    for s in SYMBOLS:
        coin = s.removesuffix("USDT")
        if s not in units:
            gaps["面值"].append(coin)
        if len(bars[s]) != 31:
            gaps["K 线"].append(coin)
        oi = interest[s]
        if not (
            len(oi) >= 2
            and oi[0]["bucket"] == cutoff - MINUTE
            and oi[-1]["bucket"] == cutoff - 6 * MINUTE
            and all((row["qty"] or 0) > 0 for row in (oi[0], oi[-1]))
        ):
            gaps["持仓"].append(coin)
    if gaps:
        return "、".join(
            " / ".join(coins[:3]) + (" 等" if len(coins) > 3 else " ") + name + "缺样"
            for name, coins in gaps.items()
        )
    return None


def insert(db, event, stamp, floor):
    if not max(floor, stamp - 15 * MINUTE) <= event.ts <= stamp + 5000:
        return False
    if (
        event.cooldown
        and db.execute(
            """SELECT 1 FROM event_items WHERE source='News'
        AND starts_with(external_id,'move:activity:') AND symbol=%(symbol)s AND published>%(since)s
        UNION ALL SELECT 1 FROM market_observations WHERE starts_with(id,'move:activity:')
        AND symbol=%(symbol)s AND published>%(since)s LIMIT 1""",
            {"symbol": event.symbol, "since": event.ts - event.cooldown},
        ).fetchone()
    ):
        return False
    if event.kind in {"activity", "liquidation", "whale"}:
        # Preserve pre-cutover history without inserting a replay a second time.
        return bool(
            db.execute(
                """INSERT INTO market_observations(id,symbol,published,received,title,detail,author,url)
            SELECT %s,%s,%s,%s,%s,%s,%s,%s WHERE NOT EXISTS
            (SELECT FROM event_items WHERE source='News' AND external_id=%s)
            ON CONFLICT DO NOTHING RETURNING id""",
                (
                    event.ident,
                    event.symbol,
                    event.ts,
                    stamp,
                    event.title,
                    event.detail,
                    event.author or LABELS[event.feed],
                    event.url,
                    event.ident,
                ),
            ).fetchone()
        )
    if not db.execute(
        """INSERT INTO event_items(source,external_id,title,symbol,published,received,url,author)
        VALUES ('News',%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING external_id""",
        (
            event.ident,
            event.title,
            event.symbol,
            event.ts,
            stamp,
            event.url,
            event.author or LABELS[event.feed],
        ),
    ).fetchone():
        return False
    enqueue(db, "News", event.ident, stamp, event.detail)
    return True


def flush(batch, floor, health):
    if os.getenv("ATLAS_EVENT_AI") != "1":
        raise RuntimeError("requires gated news")
    with connect() as db:
        db.execute("SET LOCAL statement_timeout='5s'")
        stamp = now()
        for event in batch:
            insert(db, event, stamp, floor)
        if health:
            for name, (ts, error) in health.items():
                db.execute(
                    """INSERT INTO provider_runs VALUES (%s,%s,%s,%s,%s)
                    ON CONFLICT(name) DO UPDATE SET attempted=excluded.attempted,
                    success=coalesce(excluded.success,provider_runs.success),error=excluded.error,
                    next_run=excluded.next_run""",
                    (name, ts, None if error else ts, error, ts + 90000),
                )


def public_events(feed, data):
    if feed == "eq":
        for item in data["items"]:
            key, title, ts, url, note = equationnews.event(item, all_channels=True)
            tags = " · ".join(item["channels"])
            yield Event(
                "wire",
                "eq",
                key,
                ts,
                title,
                f"频道 {tags}。{note}",
                url,
                author=equationnews.AUTHOR
                if "main" in item["channels"]
                else f"方程式 · {tags[:64]}",
            )
        return
    if feed == "binancenews":
        if data["code"] != "000000":
            raise ValueError("announcement declined")
        data = [
            dict(
                item,
                url="https://www.binance.com/zh-CN/support/announcement/detail/"
                + item["code"],
                category=cat["catalogName"],
            )
            for cat in data["data"]["catalogs"]
            for item in cat["articles"]
        ]
    if feed == "bybitnews":
        if data["retCode"] != 0:
            raise ValueError("announcement declined")
        data = data["result"]["list"]
    if not isinstance(data, list):
        raise TypeError("expected list")
    for item in data:
        yield story(feed, item)


class Worker:
    def __init__(self, floor, client):
        self.floor = floor
        self.client = client
        self.queue = asyncio.Queue(512)
        self.checks = asyncio.Queue(24)
        self.units = {}
        self.status = {}
        self.bursts = Bursts()
        self.checked = {}
        self.memo = {}
        self.etags = {}

    def mark(self, key, error=None):
        self.status[key] = (now(), error)

    def health(self):
        ts = now()
        rows = {}
        errors = []
        for feed, label in LABELS.items():
            at, error = self.status.get(feed, (self.floor, "等待连接"))
            if feed == "whale" and "verification" in self.status:
                error = self.status["verification"][1]
            if at < ts - 90_000:
                error = "更新超时"
            if error:
                errors.append(label + " " + error)
            rows["Moves/" + feed] = (at, error)
        rows["Moves"] = (ts, " · ".join(errors) or None)
        return rows

    async def emit(self, event):
        if (
            not event
            or not max(self.floor, now() - 15 * MINUTE) <= event.ts <= now() + 5000
            or event.ident in self.memo
        ):
            return
        await self.queue.put(event)
        self.memo[event.ident] = event.ts
        if len(self.memo) > 3000:
            self.memo.pop(next(iter(self.memo)))

    async def write(self):
        due = now() + 8_000
        while True:
            batch = []
            try:
                batch.append(await asyncio.wait_for(self.queue.get(), 1))
            except TimeoutError:
                pass
            while not self.queue.empty() and len(batch) < 50:
                batch.append(self.queue.get_nowait())
            health = self.health() if now() >= due else {}
            if not batch and not health:
                continue
            await asyncio.to_thread(flush, batch, self.floor, health)
            if health:
                due = now() + 15_000

    async def poll(self, feed):
        if feed == "activity":
            units, events, error = await asyncio.to_thread(scan, now())
            self.units = units
            for event in events:
                await self.emit(event)
            self.mark(feed, error)
            # At the minute boundary allow final bars to arrive; retry missing inputs.
            return 12 if error else min(45, ((MINUTE - now() % MINUTE) + 3000) / 1000)
        headers = {"Accept-Language": "zh-CN"} if feed == "binancenews" else {}
        if feed in self.etags:
            headers["If-None-Match"] = self.etags[feed]
        r = await self.client.get(HTTP[feed], headers=headers)
        if r.status_code != 304:
            data = r.raise_for_status().json()
            for event in public_events(feed, data):
                await self.emit(event)
            if "etag" in r.headers:
                self.etags[feed] = r.headers["etag"]
        self.mark(feed)
        return 30

    def candidate(self, trade):
        stamp = now()
        if (
            trade["coin"] not in CRYPTO
            or not max(self.floor, stamp - 15000) <= int(trade["time"]) <= stamp + 5000
        ):
            return
        amount = number(trade["px"]) * number(trade["sz"])
        if amount < 250_000:
            return
        self.checked = {k: t for k, t in self.checked.items() if t > stamp - 120_000}
        for user in trade["users"]:
            key = (trade["coin"], user)
            if (
                WALLET.fullmatch(user)
                and key not in self.checked
                and not self.checks.full()
            ):
                self.checked[key] = stamp
                self.checks.put_nowait((trade, user))

    async def verify(self):
        while True:
            trade, user = await self.checks.get()
            if int(trade["time"]) < now() - MINUTE:
                continue
            await asyncio.sleep(0.75)
            for attempt in range(2):
                r = await self.client.post(
                    "https://api.hyperliquid.xyz/info",
                    json={
                        "type": "userFillsByTime",
                        "user": user,
                        "startTime": int(trade["time"]),
                        "endTime": int(trade["time"]) + 1,
                    },
                )
                event = whale(trade, user, r.raise_for_status().json())
                if event:
                    await self.emit(event)
                    self.status.pop("verification", None)
                    break
                if not attempt:
                    await asyncio.sleep(2)
            await asyncio.sleep(2)

    async def handle(self, feed, msg):
        if (
            msg.get("event") == "error"
            or msg.get("success") is False
            or msg.get("channel") == "error"
        ):
            raise ValueError("subscription rejected")
        if feed == "whale":
            if msg.get("channel") == "trades":
                for trade in msg["data"]:
                    self.candidate(trade)
        elif "data" in msg or (feed == "binance" and msg.get("e") == "forceOrder"):
            for parts in liquidations(feed, msg, self.units):
                await self.emit(self.bursts.add(feed, *parts, now(), self.floor))

    async def stream(self, feed):
        if feed == "tree":
            from .news_stream import run as run_wire

            return await run_wire(feed, self.floor, notify=self.mark)
        async with websockets.connect(
            SOCKET[feed],
            proxy=None,
            open_timeout=9,
            close_timeout=3,
            ping_interval=20,
            ping_timeout=12,
        ) as ws:
            for sub in SUBS[feed]:
                await ws.send(json.dumps(sub))
            beat = now() + 18_000
            pending = len(SUBS[feed])
            received = now()
            while True:
                if now() >= beat:
                    if feed == "binance":
                        await asyncio.wait_for(await ws.ping(), 8)
                        received = now()
                        self.mark(feed)
                    else:
                        await ws.send(HEARTBEAT[feed])
                    beat = now() + 18_000
                if now() - received > 45000:
                    raise TimeoutError("no heartbeat")
                try:
                    frame = await asyncio.wait_for(
                        ws.recv(), max(0.1, (beat - now()) / 1000)
                    )
                except TimeoutError:
                    continue
                received = now()
                if frame != "pong":
                    msg = json.loads(frame)
                    await self.handle(feed, msg)
                    if (
                        msg.get("event") == "subscribe"
                        or msg.get("op") == "subscribe"
                        or msg.get("channel") == "subscriptionResponse"
                    ):
                        pending -= 1
                if pending <= 0:
                    self.mark(feed)

    async def supervise(self, feed):
        delay = 2
        while True:
            try:
                if feed == "verification":
                    await self.verify()
                elif feed in SOCKET:
                    await self.stream(feed)
                else:
                    await asyncio.sleep(await self.poll(feed))
                delay = 2
            except Exception as exc:  # noqa: BLE001 - isolate feed failures at the retry boundary
                error = type(exc).__name__
                if isinstance(exc, httpx.HTTPStatusError):
                    error += f" HTTP {exc.response.status_code}"
                    retry = exc.response.headers.get("retry-after", "")
                    if retry.isdigit():
                        delay = max(delay, min(int(retry), 3600))
                self.mark(feed, error)
                logging.getLogger(__name__).warning("moves %s %s", feed, error)
                await asyncio.sleep(delay)
                delay = min(180, 2 * delay)


async def run():
    floor = int(os.environ["ATLAS_MOVES_SINCE_MS"])
    if floor <= 0 or os.environ["ATLAS_EVENT_AI"] != "1":
        raise ValueError("subscription disabled")
    async with httpx.AsyncClient(timeout=9, trust_env=False) as client:
        worker = Worker(floor, client)
        await asyncio.gather(
            worker.write(),
            *(worker.supervise(feed) for feed in (*LABELS, "verification")),
        )


if __name__ == "__main__":
    asyncio.run(run())
