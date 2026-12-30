"""An in-memory fanout of the existing exchange subject for display only."""

import asyncio
import json
import logging

import nats

from .market import CHANNELS, MINUTE, SYMBOLS, normalize, now

SUBJECT = "atlas.raw.v1"
LOG = logging.getLogger(__name__)
CANDLES = ("candle1m", "candle1s")


def newer(candidate, previous):
    if not previous:
        return True
    if candidate["ts"] != previous["ts"]:
        return candidate["ts"] > previous["ts"]
    # Confirmation is terminal, including when a delayed snapshot overlaps a live close.
    if previous.get("closed"):
        return False
    return candidate.get("closed") or candidate["received"] > previous.get(
        "received", 0
    )


def merged(rows, incoming):
    """Keep holes, preserve all stored closes and never manufacture an OHLC or volume."""
    if not incoming:
        return rows
    values = {row["ts"]: row for row in rows}
    for candidate in incoming:
        ts = candidate["ts"]
        if newer(candidate, values.get(ts)):
            values[ts] = candidate
    return [values[t] for t in sorted(values)]


class LiveDisplay:
    def __init__(self):
        self.quotes = {s: {} for s in SYMBOLS}
        self.candles = {}
        self.revisions = {}
        self.latest = 0
        self.rejected = 0

    def ingest(self, payload, stamp):
        try:
            event = json.loads(payload)
            symbol, channel, received = (
                event["symbol"],
                event["channel"],
                event["received"],
            )
            data = event["data"]
            if (
                event["source"] != "binance"
                or event["schema_version"] != 1
                or symbol not in SYMBOLS
                or (channel not in CHANNELS and channel != "candle1s")
                or type(received) is not int
                or not -1000 <= stamp - received <= 5000
                or not isinstance(data, list)
                or not 1 <= len(data) <= 3
            ):
                # Never put a historical recovery batch on the display shortcut.
                return
            points = []
            for raw in data:
                if channel not in CANDLES and (
                    not isinstance(raw, dict) or raw.get("instId") != symbol
                ):
                    raise ValueError("wrong symbol")
                ts, row = normalize(channel, raw)
                if not 0 < ts <= received + 1000:
                    raise ValueError("wrong source clock")
                point = {"ts": ts, "received": received, **row}
                if channel in CANDLES:
                    if received - ts > (
                        3 * MINUTE if channel == "candle1m" else 10_000
                    ):
                        continue
                    if channel == "candle1s":
                        point["count"] = 1
                points.append(point)
        except (ValueError, KeyError, TypeError, IndexError, OverflowError):
            self.rejected += 1
            return
        for point in points:
            key = (symbol, channel)
            if channel in CANDLES:
                previous = self.candles.get(key, ())
                by_time = {p["ts"]: p for p in previous}
                if newer(point, by_time.get(point["ts"])):
                    by_time[point["ts"]] = point
                    keep = 80 if channel == "candle1s" else 8
                    self.candles[key] = tuple(
                        by_time[t] for t in sorted(by_time)[-keep:]
                    )
                    self.revisions[key] = self.revisions.get(key, 0) + 1
            if channel != "candle1s" and newer(point, self.quotes[symbol].get(channel)):
                self.quotes[symbol][channel] = point
            self.latest = max(received, self.latest)

    def market(self, original):
        if not original:
            return original
        items = []
        for row in original["instruments"]:
            channels = row["channels"]
            fresh = {
                k: v
                for k, v in self.quotes[row["symbol"]].items()
                if newer(v, channels.get(k))
            }
            items.append({**row, "channels": {**channels, **fresh}} if fresh else row)
        return {**original, "instruments": items}

    def sample(self, symbol, frame):
        # The worker publishes replacement snapshots; each captured tuple is
        # immutable for the duration of the reader thread's query.
        key = (symbol, "candle1s" if frame == "1s" else "candle1m")
        return self.revisions.get(key, 0), self.candles.get(key, ())

    async def run(self):
        async def receive(message):
            self.ingest(message.data, now())

        async def error(exc):
            LOG.warning("Display channel recovering: %s", type(exc).__name__)

        while True:
            nc = None
            try:
                nc = await nats.connect(
                    "nats://nats:4222",
                    name="atlas-display",
                    connect_timeout=2,
                    max_reconnect_attempts=3,
                    error_cb=error,
                )
                # Core NATS fanout only. No durable consumer, replay, publish or ACK.
                await nc.subscribe(
                    SUBJECT,
                    cb=receive,
                    pending_msgs_limit=1500,
                    pending_bytes_limit=1_000_000,
                )
                while not nc.is_closed:
                    await asyncio.sleep(2)
            except (OSError, TimeoutError, nats.errors.Error) as exc:
                await error(exc)
            finally:
                if nc is not None:
                    await nc.close()
            await asyncio.sleep(2)
