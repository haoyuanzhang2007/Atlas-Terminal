"""Validate entire frames before buffering their writes in one atomic transaction."""

from dataclasses import dataclass
from functools import lru_cache
from itertools import chain


@dataclass(frozen=True, slots=True)
class Insert:
    """A fixed statement; only the number of bound value tuples varies."""

    target: str
    columns: str
    conflict: str
    key_length: int

    @lru_cache(maxsize=160)  # noqa: B019 - only four immutable SQL specifications
    def query(self, size):
        if not 1 <= size <= 300:
            raise ValueError("invalid write batch")
        return self.target + ",".join([self.columns] * size) + " " + self.conflict


SECOND = Insert(
    "INSERT INTO interval_bars(symbol,frame,ts,payload) VALUES ",
    "(%s,'1s',%s,%s)",
    """ON CONFLICT(symbol,frame,ts) DO UPDATE SET payload=excluded.payload
       WHERE interval_bars.payload IS DISTINCT FROM excluded.payload
         AND NOT (interval_bars.payload->>'closed')::boolean AND
         ((excluded.payload->>'closed')::boolean OR
          (excluded.payload->>'received')::bigint >= (interval_bars.payload->>'received')::bigint)""",
    2,
)
MINUTE_BAR = Insert(
    "INSERT INTO candles VALUES ",
    "(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
    """ON CONFLICT(symbol,ts) DO UPDATE SET h=excluded.h,l=excluded.l,c=excluded.c,
       o=excluded.o,vol=excluded.vol,closed=excluded.closed,received=excluded.received
       WHERE NOT candles.closed AND (excluded.closed OR excluded.received>=candles.received)
       AND (candles.o,candles.h,candles.l,candles.c,candles.vol,candles.closed,candles.received)
       IS DISTINCT FROM (excluded.o,excluded.h,excluded.l,excluded.c,excluded.vol,excluded.closed,excluded.received)""",
    2,
)
DERIVATIVE = Insert(
    "INSERT INTO derivative_minutes VALUES ",
    "(%s,%s,%s,%s,%s)",
    """ON CONFLICT(symbol,name,bucket) DO UPDATE SET ts=excluded.ts,payload=excluded.payload
       WHERE derivative_minutes.ts<excluded.ts""",
    3,
)
CHANNEL = Insert(
    "INSERT INTO channels VALUES ",
    "(%s,%s,%s,%s,%s)",
    """ON CONFLICT(symbol,name) DO UPDATE SET ts=excluded.ts,received=excluded.received,payload=excluded.payload
       WHERE excluded.ts>channels.ts OR (excluded.ts=channels.ts AND (
           (excluded.name='candle1m' AND (excluded.payload->>'closed')::boolean AND NOT (channels.payload->>'closed')::boolean)
           OR (excluded.received>=channels.received AND
               (excluded.received,excluded.payload) IS DISTINCT FROM (channels.received,channels.payload) AND
               NOT (excluded.name='candle1m' AND (channels.payload->>'closed')::boolean AND NOT (excluded.payload->>'closed')::boolean))
       ))""",
    2,
)


class FrameBatch:
    def __init__(self):
        self.writes = []

    def execute(self, statement, values):
        self.writes.append((statement, values))

    def extend(self, statement, rows):
        self.writes.extend((statement, row) for row in rows)

    def statements(self):
        # PostgreSQL cannot touch one conflict key twice in one INSERT.
        # Flush preceding changes instead of dropping intermediate quotes. The
        # per-symbol order of ticker and second-bar triggers must also survive.
        buckets = {}
        seen = set()
        touches = {}

        def drain():
            for stmt, rows in buckets.items():
                yield stmt.query(len(rows)), tuple(chain.from_iterable(rows))
            buckets.clear()
            seen.clear()
            touches.clear()

        for stmt, values in self.writes:
            if not isinstance(stmt, Insert):
                yield from drain()
                yield stmt, values
                continue
            key = (stmt, *values[: stmt.key_length])
            symbol = values[0]
            touching = stmt is SECOND or (stmt is CHANNEL and values[1] == "tickers")
            if (
                key in seen
                or len(seen) >= 300
                or (touching and symbol in touches and touches[symbol] is not stmt)
            ):
                yield from drain()
            buckets.setdefault(stmt, []).append(values)
            seen.add(key)
            if touching:
                touches[symbol] = stmt
        yield from drain()

    def flush(self, db):
        for stmt, values in self.statements():
            db.execute(stmt, values)
