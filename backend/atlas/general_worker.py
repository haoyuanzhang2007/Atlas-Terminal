"""Scan the terminal catalogue using the existing minute feed and market topic."""

import json
import logging
import os
import time
from collections import defaultdict
from pathlib import Path

import httpx
import psycopg
from psycopg.types.json import Jsonb

from . import automatic_relations as auto
from . import general_trends as trends
from .integrations import TelegramSender
from .market import MINUTE, now
from .store import connect
from .telegram import deliver
from .telegram_topics import configured_topics

LOG = logging.getLogger(__name__)


def record(db, symbol, at, signal):
    # Updating the episode and creating its outbox item share one transaction.
    episode = db.execute(
        """INSERT INTO general_trend_episodes AS e(symbol,direction,started,last_match)
        VALUES (%s,%s,%s,%s) ON CONFLICT (symbol,direction) DO UPDATE SET
        started=CASE WHEN excluded.last_match-e.last_match>=%s THEN excluded.started ELSE e.started END,
        last_match=excluded.last_match WHERE excluded.last_match>e.last_match RETURNING started""",
        (symbol, signal["direction"], at, at, trends.QUIET_MS),
    ).fetchone()
    if not episode or episode["started"] != at:
        return
    rule = f"general-trend:v1:{signal['direction']}"
    ident = f"{rule}:{symbol}:{at}"
    detail = trends.message(symbol, signal, at)
    db.execute(
        """INSERT INTO previews(id,symbol,at,detail,rule,lifecycle,features,cooldown_seconds)
        VALUES (%s,%s,%s,%s,%s,'confirmed',%s,0)""",
        (ident, symbol, at, detail, rule, Jsonb(signal)),
    )
    db.execute(
        "INSERT INTO signal_history VALUES (%s,'confirmed',%s,%s)", (ident, at, detail)
    )
    db.execute(
        "INSERT INTO deliveries(event_id,destination,available_at) VALUES (%s,'local_preview',%s)",
        (ident, at),
    )
    db.execute(
        "INSERT INTO telegram_queue(event_id,available_at) VALUES (%s,%s)", (ident, at)
    )


def scan(db, ts, since, evaluated):
    at = ts // MINUTE * MINUTE
    if at < since or ts - at > trends.MAX_LAG_MS:
        return
    # The collector registers a candle channel for every admitted terminal contract.
    # Discover them from that feed so a collector-only rollout also extends this scan.
    ready = db.execute(
        """SELECT c.symbol FROM channels ch JOIN candles c ON c.symbol=ch.symbol AND c.ts=%s
           WHERE ch.name='candle1m' AND ch.ts>=%s AND c.closed
             AND c.received BETWEEN %s AND %s""",
        (at - MINUTE, at - MINUTE, at - 1000, ts),
    ).fetchall()
    available = {row["symbol"] for row in ready}
    pending = [s for s in available if evaluated.get(s) != at]
    if not pending:
        return
    candles = defaultdict(list)
    for r in db.execute(
        """SELECT symbol,ts,o,h,l,c,vol,closed FROM candles WHERE symbol=ANY(%s)
           AND ts>=%s AND ts<%s AND received<=%s ORDER BY symbol,ts""",
        (pending, at - trends.HISTORY * MINUTE, at, ts),
    ):
        candles[r["symbol"]].append(r)
    signals = {}
    for symbol, rows in candles.items():
        signal = trends.detect(symbol, rows, at)
        if signal:
            signals[symbol] = signal
        else:
            evaluated[symbol] = at
    if not signals:
        return

    try:
        # Keep the primary alert if the snapshot migration or data is unavailable.
        with db.transaction():
            delayed = check_peers(db, signals, available, at, ts)
    except (psycopg.Error, KeyError, TypeError, ValueError, ArithmeticError):
        LOG.exception("relation snapshot unavailable, sending primary alerts")
        delayed = set()
    for symbol, signal in signals.items():
        if symbol not in delayed:
            record(db, symbol, at, signal)
            evaluated[symbol] = at


def check_peers(db, signals, available, at, ts):
    model = auto.snapshot(db, ts)
    delayed = set()
    groups = {}
    fetch = set()
    for symbol, signal in signals.items():
        candidates = auto.peers_for(model, symbol, signal, at)
        if not candidates:
            continue
        # Other contracts often close one poll later. Never let a missing peer
        # postpone the primary notification past this short collection grace.
        if ts - at < auto.WAIT_FOR_PEERS and candidates.keys() - available:
            delayed.add(symbol)
            continue
        groups[symbol] = candidates
        fetch.update(available.intersection(candidates))
    if not fetch:
        return delayed

    minutes = max(signals[s]["minutes"] for s in groups)
    prices = defaultdict(dict)
    for row in db.execute(
        """SELECT symbol,ts,h,l,c,closed,vol,received FROM candles WHERE symbol=ANY(%s)
           AND ts>=%s AND ts<%s AND received<=%s AND closed""",
        (list(fetch), at - (minutes + 1) * MINUTE, at, ts),
    ):
        prices[row["symbol"]][row["ts"]] = row
    for symbol, candidates in groups.items():
        signal = signals[symbol]
        peers = auto.laggards(candidates, prices, signal["minutes"], at, ts)
        if peers:
            signal.update(peers=peers, fit_end=model["fit_end"])
    return delayed


def main():
    token = Path("/run/secrets/telegram_token").read_text().strip()
    chat = Path("/run/secrets/telegram_chat").read_text().strip()
    topics = configured_topics(chat, os.environ["ATLAS_TELEGRAM_TOPICS"])
    if "market" not in topics:
        raise ValueError("缺少常规市场异动话题")
    since = int(os.environ["ATLAS_GENERAL_SINCE_MS"])
    heartbeat = Path("/tmp/general-trends")
    evaluated = {}
    with httpx.Client() as client, connect() as db:
        sender = TelegramSender(token, chat, client, topics=topics)
        while True:
            with db.transaction():
                scan(db, now(), since, evaluated)
            deliver(db, sender, since=since)
            db.commit()
            pending = heartbeat.with_suffix(".tmp")
            pending.write_text(json.dumps({"evaluated": evaluated, "at": now()}))
            pending.replace(heartbeat)
            time.sleep(2)


if __name__ == "__main__":
    main()
