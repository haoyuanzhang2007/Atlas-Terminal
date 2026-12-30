"""Evaluate active contract watches against the already ingested Binance market."""

import logging
import os
import time
from pathlib import Path
from threading import Thread

import httpx
import psycopg
from psycopg.types.json import Jsonb

from . import entry_timing
from .integrations import TelegramSender
from .market import MINUTE, now
from .price_alerts import deliver_price_alert
from .store import connect
from .telegram import deliver
from .telegram_topics import configured_topics
from .watch_signals import FRESH_MS, advance, context, detect, message

LOG = logging.getLogger(__name__)


def observe(db, watch, ts, cache):
    symbol = watch["symbol"]
    minutes, seconds, quote = entry_timing.read_inputs(db, symbol, ts, cache)
    if not seconds or not quote or ts - seconds[-1]["ts"] > FRESH_MS:
        return
    if any(r["received"] - r["ts"] > 2700 for r in seconds[-5:]):
        return
    at = seconds[-1]["ts"]
    if len(seconds) >= 10:
        cutoff = seconds[-10]["ts"] // MINUTE * MINUTE
        completed = [r for r in minutes if r["ts"] < cutoff][-120:]
        key = (symbol, "context")
        stamp = (cutoff, completed[-1]["received"]) if completed else (cutoff, None)
        if key not in cache or cache[key][0] != stamp:
            cache[key] = stamp, context(symbol, completed, cutoff)
        signal = detect(
            watch,
            cache[key][1],
            seconds,
            quote[2],
            quote[1] - quote[0],
        )
    else:
        signal = None
    plans = entry_timing.assess(
        symbol,
        minutes,
        seconds,
        quote,
        ts,
        level=watch["level"],
        started=watch["started"],
    )
    entries = [
        p
        for side, p in plans.items()
        if watch["intent"] in ("either", side) and p["status"] == "入场候选"
    ]
    if not signal and not entries:
        return
    row = db.execute(
        """SELECT episodes FROM monitored_markets WHERE symbol=%s AND revision=%s
        AND (until_ms IS NULL OR until_ms>%s) FOR UPDATE""",
        (symbol, watch["revision"], now()),
    ).fetchone()
    if not row:
        return
    episodes = row["episodes"]
    changed = False
    for plan in entries:
        if episodes.get("entry_" + plan["direction"], 0) >= plan["trigger_at"]:
            continue
        episodes["entry_" + plan["direction"]] = plan["trigger_at"]
        changed = True
        event = dict(
            plan,
            stage="entry",
            version=2,
            watch_revision=watch["revision"],
            intent=watch["intent"],
        )
        save(
            db,
            watch,
            plan["trigger_at"],
            event,
            entry_timing.notification(symbol, plan),
        )
    if not changed and (
        not signal or episodes.get(signal["direction"], {}).get("last", -1) >= at
    ):
        return
    send = bool(signal and advance(episodes, signal, at))
    db.execute(
        "UPDATE monitored_markets SET episodes=%s WHERE symbol=%s",
        (Jsonb(episodes), symbol),
    )
    if not send:
        return
    oi = db.execute(
        """SELECT ts,(payload->>'oi')::float AS oi FROM derivative_minutes
        WHERE symbol=%s AND name='open-interest' AND ts BETWEEN %s AND %s ORDER BY ts""",
        (symbol, at - 6 * MINUTE, at + 1000),
    ).fetchall()
    change = None
    if (
        len(oi) >= 2
        and oi[-1]["ts"] >= at - MINUTE
        and oi[-1]["ts"] - oi[0]["ts"] >= 4 * MINUTE
        and oi[0]["oi"]
    ):
        change = 100 * (oi[-1]["oi"] / oi[0]["oi"] - 1)
    signal.update(watch_revision=watch["revision"], intent=watch["intent"], version=1)
    detail = message(symbol, watch["intent"], signal, at + 1000, change)
    save(db, watch, at + 1000, signal, detail)


def save(db, watch, at, signal, detail):
    symbol = watch["symbol"]
    rule = "watch:" + signal["stage"] + ":" + signal["direction"]
    id_time = at if signal["stage"] == "entry" else at - 1000
    ident = f"{rule}:{symbol}:{watch['revision']}:{id_time}"
    db.execute(
        """INSERT INTO previews(id,symbol,at,detail,reference_price,rule,features,invalidation_price,cooldown_seconds)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,0) ON CONFLICT DO NOTHING""",
        (
            ident,
            symbol,
            at,
            detail,
            signal["level"],
            rule,
            Jsonb(signal),
            signal.get("invalidation"),
        ),
    )
    db.execute(
        "INSERT INTO signal_history VALUES(%s,'watching',%s,%s) ON CONFLICT DO NOTHING",
        (ident, at, detail),
    )
    db.execute(
        "INSERT INTO telegram_queue(event_id,available_at) VALUES(%s,%s) ON CONFLICT DO NOTHING",
        (ident, now()),
    )


def pulse(name):
    path = Path("/tmp/watch-" + name)
    if not path.exists() or time.time() - path.stat().st_mtime > 5:
        path.touch()


def detection_loop():
    cache = {}
    with connect() as db:
        while True:
            start = time.monotonic()
            ts = now()
            with db.transaction():
                watches = db.execute(
                    "SELECT * FROM monitored_markets WHERE until_ms IS NULL OR until_ms>%s",
                    (ts,),
                ).fetchall()
            for watch in watches:
                with db.transaction():
                    observe(db, watch, now(), cache)
            pulse("detector")
            time.sleep(max(0.05, 1 - (time.monotonic() - start)))


def delivery_loop(sender):
    with connect() as db:
        while True:
            deliver(db, sender, watched_only=True)
            db.commit()
            deliver_price_alert(db, sender)
            db.commit()
            pulse("sender")
            time.sleep(0.6)


def main():
    chat = Path("/run/secrets/telegram_chat").read_text().strip()
    token = Path("/run/secrets/telegram_token").read_text().strip()
    topics = configured_topics(chat, os.environ["ATLAS_TELEGRAM_TOPICS"])
    if "watched" not in topics:
        raise ValueError("缺少监控市场异动话题")
    with httpx.Client() as client:
        sender = TelegramSender(token, chat, client, topics=topics)

        def dispatch():
            while True:
                try:
                    delivery_loop(sender)
                except psycopg.Error as exc:
                    LOG.warning("watch delivery database %s", type(exc).__name__)
                    time.sleep(2)
                except Exception:
                    LOG.exception("watch delivery failed")
                    os._exit(1)

        Thread(target=dispatch, daemon=True).start()
        while True:
            try:
                detection_loop()
            except psycopg.Error as exc:
                LOG.warning("watch observation database %s", type(exc).__name__)
                time.sleep(2)


if __name__ == "__main__":
    main()
