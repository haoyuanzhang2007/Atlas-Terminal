"""One authenticated-by-TLS public wire per process. REST only repairs gaps."""

import asyncio
import hashlib
import json
import logging
import os
import random
import re
import sys
import time

import httpx
import psycopg
import websockets

from . import equationnews as eq
from . import moves
from .market import MINUTE, now
from .move_events import Event, clean, link, story
from .store import connect

LOG = logging.getLogger("atlas.wire")
SOCKET = {"tree": moves.SOCKET["tree"], "eq": "wss://api.eqn.news/public/ws"}
PROVIDER = {"tree": "Moves/tree", "eq": "EquationNews"}
LIMIT = 15 * MINUTE


def eq_event(item, *, replay=False):
    if replay:
        key, title, ts, url, note = eq.event(item)
    else:
        title = clean(item["news_title"])
        seconds = item["timestamp"]
        if type(seconds) is not int or seconds <= 0 or not title:
            raise ValueError("invalid Equation News frame")
        ts = seconds * 1000
        url = link(item.get("url"))
        source = clean(item.get("source_name"))[:100]
        note = f"原始来源：{source}" if source else ""
        match = re.fullmatch(
            r"https://eqn\.news/(?:main|tradfi|monitor)/([1-9]\d*)", url or ""
        )
        # Public push frames need not have a URL or a REST article number.
        token = hashlib.sha256(f"{seconds}:{title}".encode()).hexdigest()[:32]
        key = "equationnews:" + (match[1] if match else f"ws:{token}")
    return Event("wire", "eq", key, ts, title, note, url, author=eq.AUTHOR)


def parse(feed, item, *, replay=False):
    if not isinstance(item, dict):
        raise TypeError("invalid wire message")
    if feed == "eq":
        return eq_event(item, replay=replay)
    if "_id" not in item:
        return None  # Server replies, heartbeats and score follow-ups are not stories.
    if type(item["_id"]) not in (int, str) or not str(item["_id"]).strip():
        raise ValueError("invalid Tree ID")
    if (item.get("info") or {}).get("early"):
        return None  # A truncated social post precedes the full copy with another ID.
    return story("tree", item)


def save(feed, items, floor, *, replay=False):
    if os.environ.get("ATLAS_EVENT_AI") != "1":
        raise RuntimeError("requires News rating")
    stamp = now()
    count = 0
    with connect() as db:
        db.execute("SET LOCAL statement_timeout='5s'")
        if feed == "eq":
            # The live reader and gap repair can finish concurrently.
            db.execute("SELECT pg_advisory_xact_lock(178220, 47)")
        for item in items:
            try:
                event = parse(feed, item, replay=replay)
            except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
                LOG.warning("%s invalid record", feed)
                continue
            if not event or not max(floor, stamp - LIMIT) <= event.ts <= stamp + 5000:
                continue
            if feed == "eq":
                # The WS title may use either language. Preserve the first arrival
                # when the recovery page carries a different key or URL.
                titles = [event.title]
                if replay:
                    titles.extend(
                        clean(item.get(k)) for k in ("en", "zh") if item.get(k)
                    )
                if db.execute(
                    """SELECT 1 FROM event_items WHERE source='News'
                    AND starts_with(external_id,'equationnews:')
                    AND published BETWEEN %s AND %s AND title=ANY(%s) LIMIT 1""",
                    (event.ts - 2000, event.ts + 2000, titles),
                ).fetchone():
                    continue
            count += int(moves.insert(db, event, stamp, floor))
    if count:
        LOG.info("%s %s inserted=%d", feed, "recovery" if replay else "ws", count)
    return count


def last_ok(feed):
    with connect() as db:
        row = db.execute(
            "SELECT success FROM provider_runs WHERE name=%s", (PROVIDER[feed],)
        ).fetchone()
    return row and row["success"]


def status(feed, error=None):
    at = now()
    health = {PROVIDER[feed]: (at, error)}
    if feed == "tree":
        # In the wire-only profile this is the sole active Moves provider.
        health["Moves"] = (at, error)
    moves.flush([], 0, health)


async def recover(feed, floor):
    async with httpx.AsyncClient(timeout=6, trust_env=False) as client:
        if feed == "tree":
            response = await client.get(moves.HTTP["tree"])
            rows = response.raise_for_status().json()
            if not isinstance(rows, list):
                raise ValueError("invalid Tree page")
            if len(rows) >= 100 and min(int(row["time"]) for row in rows) > floor:
                LOG.warning("tree recovery window exceeds latest 100")
        else:
            params = {"channel": "main", "limit": 50}
            rows = []
            for _ in range(5):
                response = await client.get(eq.ENDPOINT, params=params)
                page = response.raise_for_status().json()
                items = page["items"]
                if not isinstance(items, list):
                    raise TypeError("invalid Equation News page")
                rows.extend(items)
                if (
                    not items
                    or not page.get("next_cursor")
                    or eq.event(items[-1])[2] <= floor
                ):
                    break
                params["before"] = page["next_cursor"]
            else:
                LOG.warning("eq recovery window exceeds five pages")
    await asyncio.to_thread(save, feed, list(reversed(rows)), floor, replay=True)
    LOG.info("%s gap checked", feed)


async def repair(feed, since, previous):
    # The HTTP route lags Tree push. Never hold up live frames for this check.
    await asyncio.sleep(12 if feed == "tree" else 2)
    try:
        await recover(feed, max(since, previous - 12000, now() - LIMIT))
    except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError) as exc:
        error = "补缺失败 " + type(exc).__name__
        LOG.warning("%s %s", feed, error)
        return error
    return None


async def report(notify, feed, error):
    if notify is None:
        await asyncio.to_thread(status, feed, error)
    else:
        # Full Moves owns the aggregate heartbeat and writes all sources together.
        notify(feed, error)


async def consume(ws, feed, since, previous, notify=None):
    gap = asyncio.create_task(repair(feed, since, previous)) if previous else None
    try:
        await receive(ws, feed, since, gap, notify)
    finally:
        if gap:
            gap.cancel()
            await asyncio.gather(gap, return_exceptions=True)


async def receive(ws, feed, since, gap, notify=None):
    tree = feed == "tree"
    await ws.send("heartbeat on" if tree else "ping")
    loop = asyncio.get_running_loop()
    start = loop.time()
    beat = start + 30
    deadline = start + 15
    report_at = start
    error = None
    while True:
        t = loop.time()
        if t >= deadline:
            raise TimeoutError("wire heartbeat expired")
        if not tree and t >= beat:
            await ws.send("ping")
            beat = t + 30
        if gap and gap.done():
            error = gap.result()
            gap = None
        wake = min(deadline, beat) if not tree else deadline
        try:
            frame = await asyncio.wait_for(ws.recv(), max(0.01, wake - t))
        except TimeoutError:
            continue
        if frame == "pong" and not tree:
            deadline = loop.time() + 45
        else:
            try:
                item = json.loads(frame)
            except ValueError:
                LOG.warning("%s invalid JSON", feed)
                continue
            if not isinstance(item, dict):
                continue
            if tree and item.get("type") == "heartbeat":
                deadline = loop.time() + 15
            elif tree and "_id" not in item:
                continue
            else:
                await asyncio.to_thread(save, feed, [item], since)
        if loop.time() >= report_at and gap is None:
            await report(notify, feed, error)
            report_at = loop.time() + 12
            error = None


async def run(feed, since, *, notify=None):
    if since <= 0 or os.getenv("ATLAS_EVENT_AI") != "1":
        raise ValueError("wire disabled")
    delay = 1
    while True:
        started = time.monotonic()
        try:
            previous = await asyncio.to_thread(last_ok, feed)
            async with websockets.connect(
                SOCKET[feed],
                proxy=None,
                open_timeout=9,
                close_timeout=3,
                ping_interval=20,
                ping_timeout=12,
            ) as ws:
                LOG.info("%s websocket open", feed)
                await consume(ws, feed, since, previous or since, notify)
        except (
            websockets.WebSocketException,
            OSError,
            psycopg.Error,
            ValueError,
        ) as exc:
            LOG.warning("%s reconnect: %s", feed, type(exc).__name__)
            try:
                await report(notify, feed, type(exc).__name__)
            except psycopg.Error:
                LOG.warning("%s status unavailable", feed)
        if time.monotonic() - started > 60:
            delay = 1
        await asyncio.sleep(delay + random.random())
        delay = min(30, delay * 2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    name = sys.argv[1]
    key = {"tree": "ATLAS_TREE_SINCE_MS", "eq": "ATLAS_EQUATIONNEWS_SINCE_MS"}[name]
    asyncio.run(run(name, int(os.environ[key])))
