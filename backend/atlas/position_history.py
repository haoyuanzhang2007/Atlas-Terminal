"""Private per-account position archive. Times are Unix milliseconds, sizes are base quantities."""

import hashlib
import json
import sqlite3
from contextlib import closing

OBSERVED_FIELDS = (
    "instId",
    "posSide",
    "side",
    "pos",
    "avgPx",
    "mgnMode",
    "lever",
    "ccy",
    "triggers",
)
CLOSED_FIELDS = (
    "instId",
    "posSide",
    "direction",
    "type",
    "mgnMode",
    "lever",
    "ccy",
    "price",
    "quantity",
    "feeCurrency",
    "openAvgPx",
    "closeAvgPx",
    "openMaxPos",
    "closeTotalPos",
    "realizedPnl",
    "fee",
    "fundingFee",
    "pnl",
    "pnlRatio",
    "liqPenalty",
    "cTime",
    "uTime",
)


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


class PositionHistory:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS active(
                    owner TEXT, position TEXT, data TEXT NOT NULL, PRIMARY KEY(owner,position));
                CREATE TABLE IF NOT EXISTS history(
                    id INTEGER PRIMARY KEY, owner TEXT NOT NULL, symbol TEXT NOT NULL,
                    at INTEGER NOT NULL, kind TEXT NOT NULL, exchange_key TEXT, data TEXT NOT NULL,
                    UNIQUE(owner,exchange_key));
                CREATE INDEX IF NOT EXISTS history_symbol ON history(owner,symbol,at DESC,id DESC);
                CREATE INDEX IF NOT EXISTS history_account ON history(owner,at DESC,id DESC);
                CREATE TABLE IF NOT EXISTS coverage(owner TEXT PRIMARY KEY, first_ms INTEGER NOT NULL);
            """)

    def observe(self, owner, at, positions):
        current = {}
        for row in positions:
            key = fingerprint(
                row["instId"], row["posId"], row["posSide"], row["mgnMode"], row["ccy"]
            )
            values = {field: row[field] for field in OBSERVED_FIELDS}
            values["triggers"] = sorted(
                values["triggers"], key=lambda v: json.dumps(v, sort_keys=True)
            )
            if key in current:
                raise ValueError("duplicate position in snapshot")
            current[key] = json.dumps(values, sort_keys=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO coverage VALUES(?,?)", (owner, at))
            active = dict(
                db.execute("SELECT position,data FROM active WHERE owner=?", (owner,))
            )
            for key in current.keys() | active.keys():
                data = current.get(key)
                if data == active.get(key):
                    continue
                if data is None:
                    row = json.loads(active[key])
                    event = {"instId": row["instId"], "last_observed": row}
                    kind = "absent"
                    db.execute(
                        "DELETE FROM active WHERE owner=? AND position=?", (owner, key)
                    )
                else:
                    event = json.loads(data)
                    kind = "changed" if key in active else "present"
                    db.execute(
                        "INSERT OR REPLACE INTO active VALUES(?,?,?)",
                        (owner, key, data),
                    )
                db.execute(
                    "INSERT INTO history(owner,symbol,at,kind,data) VALUES(?,?,?,?,?)",
                    (owner, event["instId"], at, kind, json.dumps(event)),
                )

    def import_page(self, owner, symbol, rows, before):
        entries = []
        times = []
        for row in rows:
            at = int(row["uTime"])
            if (
                row["instType"] != "SWAP"
                or row["instId"] != symbol
                or not row["posId"]
                or at <= 0
                or (before is not None and at >= before)
            ):
                raise ValueError("invalid history page")
            key = fingerprint(
                symbol, row["posId"], row.get("cTime"), at, row["direction"]
            )
            data = json.dumps({k: row.get(k) or None for k in CLOSED_FIELDS})
            entries.append((owner, symbol, at, key, data))
            times.append(at)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany(
                """INSERT INTO history(owner,symbol,at,kind,exchange_key,data)
                VALUES(?,?,?,'binance_fill',?,?) ON CONFLICT(owner,exchange_key)
                DO UPDATE SET data=excluded.data""",
                entries,
            )
        return {
            "received": len(rows),
            "next_before_ms": min(times) if len(rows) >= 100 else None,
        }

    def read(self, owner, symbol, source, limit, cursor):
        terms = ["owner=?"]
        args = [owner]
        if symbol is not None:
            terms.append("symbol=?")
            args.append(symbol)
        if source == "exchange":
            terms.append("kind='binance_fill'")
        elif source == "observed":
            terms.append("kind!='binance_fill'")
        if cursor:
            at, seq = map(int, cursor.split(":"))
            terms.append("(at,id)<(?,?)")
            args.extend([at, seq])
        with closing(sqlite3.connect(self.path)) as db:
            first = db.execute(
                "SELECT first_ms FROM coverage WHERE owner=?", (owner,)
            ).fetchone()
            rows = db.execute(
                "SELECT at,id,kind,data FROM history WHERE "
                + " AND ".join(terms)
                + " ORDER BY at DESC,id DESC LIMIT ?",
                (*args, limit + 1),
            ).fetchall()
        page = rows[:limit]
        return {
            "symbol": symbol,
            "observation_started_ms": first[0] if first else None,
            "items": [
                {"at_ms": at, "kind": kind, "position": json.loads(data)}
                for at, _, kind, data in page
            ],
            "next_cursor": f"{page[-1][0]}:{page[-1][1]}"
            if len(rows) > limit
            else None,
        }
