"""Fit minute-return pairs off the ingestion path and check live, closed-window peers."""

import asyncio
import logging
from collections import defaultdict
from itertools import combinations, pairwise
from math import expm1, fsum, isfinite, log, log1p, sqrt

from psycopg.types.json import Jsonb

from .general_trends import WINDOWS
from .market import MINUTE, SYMBOLS, now
from .store import connect
from .watch_signals import session

LOG = logging.getLogger(__name__)
WINDOW = 240
MIN_SAMPLES = 90
MIN_CORRELATION = 0.65
HOLDOUT = max(n for n, *_ in WINDOWS) * MINUTE
MAX_AGE = 3 * MINUTE
WAIT_FOR_PEERS = 8_000


def _returns(symbol, prices, end):
    closes = []
    active = session(symbol, end - 1)
    for i in range(1, WINDOW + 2):
        ts = end - i * MINUTE
        if ts not in prices or session(symbol, ts) != active:
            break
        closes.append(prices[ts])
    # Newest first for common trailing windows across symbols with unequal history.
    return [log(newer) - log(older) for newer, older in pairwise(closes)]


def _moments(x, y):
    ax, ay = fsum(x) / len(x), fsum(y) / len(y)
    xx = fsum((v - ax) ** 2 for v in x)
    yy = fsum((v - ay) ** 2 for v in y)
    if min(xx, yy) <= 1e-18:
        return None, None
    xy = fsum((u - ax) * (v - ay) for u, v in zip(x, y))
    return min(1.0, max(-1.0, xy / sqrt(xx * yy))), xy / xx


def fit(rows, end):
    """Use contiguous, traded, closed candles through end (exclusive bar-open bound)."""
    prices = defaultdict(dict)
    for row in rows:
        c = row["c"]
        if row["closed"] and row["vol"] > 0 and 0 < c and isfinite(c):
            prices[row["symbol"]][row["ts"]] = c
    returns = {s: _returns(s, p, end) for s, p in prices.items()}
    pairs = []
    for a, b in combinations(sorted(returns), 2):
        n = min(len(returns[a]), len(returns[b]))
        if n < MIN_SAMPLES:
            continue
        x, y = returns[a][:n], returns[b][:n]
        r, beta = _moments(x, y)
        if r is None:
            continue
        # A single shock in one half must not create a spurious strong relationship.
        strong = abs(r) >= MIN_CORRELATION and all(
            partial is not None and (partial if r > 0 else -partial) >= 0.45
            for partial, _ in (
                _moments(x[: n // 2], y[: n // 2]),
                _moments(x[n // 2 :], y[n // 2 :]),
            )
        )
        pairs.append(
            {"a": a, "b": b, "pearson": r, "beta": beta, "samples": n, "strong": strong}
        )
    return sorted(pairs, key=lambda p: -abs(p["pearson"]))


def refresh(db, ts):
    # Exclude the entire longest event window, including on a concurrent worker restart.
    end = ts // MINUTE * MINUTE - HOLDOUT
    rows = db.execute(
        """SELECT symbol,ts,c,closed,vol FROM candles
           WHERE symbol=ANY(%s) AND ts>=%s AND ts<%s AND received<=%s AND closed""",
        (list(SYMBOLS), end - (WINDOW + 1) * MINUTE, end, ts),
    ).fetchall()
    pairs = fit(rows, end)
    db.execute(
        """INSERT INTO automatic_relations AS old (singleton,generated_at,fit_end,pairs)
           VALUES (true,%s,%s,%s) ON CONFLICT (singleton) DO UPDATE SET
           generated_at=excluded.generated_at,fit_end=excluded.fit_end,pairs=excluded.pairs
           WHERE old.generated_at < excluded.generated_at""",
        (ts, end, Jsonb(pairs)),
    )


def _refresh_once():
    with connect() as db:
        db.execute("SET LOCAL statement_timeout='5s'")
        refresh(db, now())


async def run():
    while True:
        try:
            await asyncio.to_thread(_refresh_once)
        except Exception:
            # A failed analysis must not cancel the durable market consumer TaskGroup.
            LOG.exception("automatic relation update failed")
        # Stagger from the minute close and general-alerts scan.
        await asyncio.sleep(((MINUTE // 2 - now()) % MINUTE or MINUTE) / 1000)


def snapshot(db, ts):
    data = db.execute(
        "SELECT generated_at,fit_end,pairs FROM automatic_relations WHERE singleton"
    ).fetchone()
    if not data:
        return {"state": "warming", "generated_at": None, "fit_end": None, "pairs": []}
    state = "ready" if data["pairs"] else "warming"
    if (
        not 0 <= ts - data["generated_at"] <= MAX_AGE
        or not HOLDOUT <= ts - data["fit_end"] <= HOLDOUT + MAX_AGE + MINUTE
    ):
        state = "stale"
    return dict(state=state, **data)


def overview(db, ts):
    recent = db.execute(
        """SELECT at,symbol,(features->>'minutes')::int AS minutes,
                  (features->>'change_pct')::float AS change_pct,features->'peers' AS peers
           FROM previews WHERE features ? 'peers' AND at BETWEEN %s AND %s
           ORDER BY at DESC,symbol LIMIT 20""",
        (ts - 24 * 60 * MINUTE, ts),
    ).fetchall()
    return dict(
        **snapshot(db, ts),
        window=WINDOW,
        min_samples=MIN_SAMPLES,
        min_correlation=MIN_CORRELATION,
        alerts=recent,
    )


def peers_for(model, symbol, signal, at):
    if model["state"] != "ready" or not -100 < signal["change_pct"] < float("inf"):
        return {}
    end = model["fit_end"]
    if end > at - signal["minutes"] * MINUTE:
        return {}
    result = {}
    for p in model["pairs"]:
        if not p["strong"] or not p["beta"] or symbol not in (p["a"], p["b"]):
            continue
        other = p["b"] if symbol == p["a"] else p["a"]
        if any(session(s, end - 1) != session(s, at - 1) for s in (symbol, other)):
            continue
        # The inverse regression slope is r² / beta, not 1 / beta.
        slope = p["beta"] if symbol == p["a"] else p["pearson"] ** 2 / p["beta"]
        delta = slope * log1p(signal["change_pct"] / 100)
        if abs(delta) > 1:
            continue
        expected = 100 * expm1(delta)
        if abs(expected) >= 0.30:
            result[other] = {
                "symbol": other,
                "expected_pct": expected,
                "pearson": p["pearson"],
                "samples": p["samples"],
            }
    return result


def laggards(candidates, prices, minutes, at, ts):
    """Never mistake a missing, untraded or delayed close for an unchanged price."""
    peers = []
    for symbol, stats in candidates.items():
        bars = prices.get(symbol, {})
        active = session(symbol, at - 1)
        window = []
        for i in range(minutes + 1, 0, -1):
            t = at - i * MINUTE
            r = bars.get(t)
            if (
                not r
                or not r["closed"]
                or not r["vol"] > 0
                or not 0 < r["l"] <= r["c"] <= r["h"] < float("inf")
                or not t + MINUTE - 1000 <= r["received"] <= ts
                or session(symbol, t) != active
            ):
                break
            window.append(r)
        if len(window) != minutes + 1:
            continue
        start = window[0]["c"]
        change = 100 * (window[-1]["c"] / start - 1)
        # A spike that has already reversed is not an unmoved contract.
        excursion = max(
            100 * abs(row[k] / start - 1) for row in window[1:] for k in ("h", "l")
        )
        magnitude = abs(stats["expected_pct"])
        if abs(change) <= min(0.20, magnitude * 0.25) and excursion <= min(
            0.40, magnitude * 0.50
        ):
            peers.append(dict(**stats, change_pct=change))
    return peers
