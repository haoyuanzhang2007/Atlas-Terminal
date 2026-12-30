"""One durable request slot per five minutes, including failures and restarts."""

from dataclasses import dataclass

PROVIDER = "BlockBeats"
INTERVAL = 300
# The free tier's advertised allowance may be a one-time balance. Leave headroom
# for setup and verification. Never silently reset on key rotation or month-end.
LIMIT = 9_900
USAGE = "Usage/blockbeats/newsflash"
NEXT = "Next/blockbeats/newsflash"
GAP = "Gap/blockbeats/newsflash"


@dataclass(frozen=True)
class Slot:
    allowed: bool
    due: int
    calls: int


def counters(db):
    values = {
        row["source"]: int(row["cursor_value"])
        for row in db.execute(
            "SELECT source,cursor_value FROM source_cursors WHERE source=ANY(%s)",
            ([USAGE, NEXT, GAP],),
        )
    }
    # Both counters are committed in the same transaction. Never interpret a
    # partially restored ledger as a fresh allowance or a free request slot.
    if (USAGE in values) != (NEXT in values) or any(v < 0 for v in values.values()):
        raise ValueError("BlockBeats 计数异常")
    return values


def set_counter(db, name, n):
    db.execute(
        """INSERT INTO source_cursors(source,cursor_value) VALUES(%s,%s)
           ON CONFLICT(source) DO UPDATE SET cursor_value=excluded.cursor_value""",
        (name, str(n)),
    )


def reserve(db, stamp):
    # Called in its own short transaction, committed before any outbound I/O.
    # A crash or failed request still consumes the slot. A refusal costs nothing.
    db.execute("SELECT pg_advisory_xact_lock(178220, 21)")
    seen = counters(db)
    used = seen.get(USAGE, 0)
    due = seen.get(NEXT, 0)
    if used >= LIMIT:
        return Slot(False, stamp + 3_600_000, used)
    if due > stamp:
        return Slot(False, due, used)
    next_at = stamp + INTERVAL * 1000
    set_counter(db, USAGE, used + 1)
    set_counter(db, NEXT, next_at)
    return Slot(True, next_at, used + 1)


def defer(db, slot, due):
    # An old request may not shorten or overwrite a newer reservation.
    db.execute(
        "UPDATE source_cursors SET cursor_value=%s WHERE source=%s AND cursor_value=%s",
        (str(max(slot.due, due)), NEXT, str(slot.due)),
    )


def display(db):
    values = counters(db)
    return {
        "calls": values.get(USAGE, 0),
        "limit": LIMIT,
        "interval": INTERVAL,
        "next": values.get(NEXT),
        "last_gap": values.get(GAP),
    }
