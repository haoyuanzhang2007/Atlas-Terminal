from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .frame_batch import CHANNEL, DERIVATIVE, MINUTE_BAR, SECOND, FrameBatch
from .market import MINUTE, SYMBOLS, normalize


def connection_options():
    return dict(
        host="postgres",
        dbname="atlas",
        user="atlas",
        password=Path("/run/secrets/db_password").read_text().strip(),
        connect_timeout=3,
        row_factory=dict_row,
    )


def connect():
    return psycopg.connect(**connection_options())


def apply(db, event):
    # Reuse identical validation/ordering for streamed frames and direct repair.
    if isinstance(db, FrameBatch):
        _prepare(db, event)
        return
    pending = FrameBatch()
    _prepare(pending, event)
    pending.flush(db)


def _prepare(db, event):
    symbol, name, received = event["symbol"], event["channel"], event["received"]
    if symbol not in SYMBOLS:
        raise ValueError("unknown instrument")
    if name == "candle1s":
        rows = []
        for raw in event["data"]:
            ts, payload = normalize(name, raw)
            if not 0 < ts <= received + MINUTE:
                raise ValueError("invalid second candle clock")
            rows.append(
                (symbol, ts, Jsonb(dict(**payload, count=1, received=received)))
            )
        db.extend(SECOND, rows)
        return
    latest = None
    candles = []
    for raw in event["data"]:
        if isinstance(raw, dict) and raw.get("instId") != symbol:
            raise ValueError("instrument mismatch")
        ts, payload = normalize(name, raw)
        if ts <= 0 or ts > received + MINUTE:
            raise ValueError("invalid source clock")
        if name == "candle1m":
            candles.append(
                (
                    symbol,
                    ts,
                    *[payload[k] for k in ("o", "h", "l", "c", "vol", "closed")],
                    received,
                )
            )
        if latest is None or ts >= latest[0]:
            latest = (ts, payload)
    db.extend(MINUTE_BAR, candles)
    if latest:
        ts, payload = latest
        if name in {"mark-price", "open-interest", "funding-rate"}:
            db.execute(
                DERIVATIVE, (symbol, name, ts // MINUTE * MINUTE, ts, Jsonb(payload))
            )
        db.execute(CHANNEL, (symbol, name, ts, received, Jsonb(payload)))


def bars(db, symbol, limit):
    return db.execute(
        """SELECT * FROM (SELECT * FROM candles WHERE symbol=%s
        ORDER BY ts DESC LIMIT %s) b ORDER BY ts""",
        (symbol, limit),
    ).fetchall()


def missing(db, symbol, start, end):
    # Inclusive minute bounds. Group missing or unfinished bars into REST requests.
    rows = db.execute(
        """SELECT ts FROM candles WHERE symbol=%s AND closed AND ts BETWEEN %s AND %s""",
        (symbol, start, end),
    ).fetchall()
    have = {r["ts"] for r in rows}
    absent = [t for t in range(start, end + 1, MINUTE) if t not in have]
    groups = []
    for t in absent:
        if groups and t == groups[-1][1] + MINUTE:
            groups[-1][1] = t
        else:
            groups.append([t, t])
    return groups
