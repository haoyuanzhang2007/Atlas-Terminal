"""Bounded public snapshots and per-subscriber deltas for the desktop."""

from .market import SYMBOLS


def market_view(db, mode, trails=None):
    # Two round trips at any catalog size. The lateral lookup uses the symbol/time index.
    channels = {s: {} for s in SYMBOLS}
    for row in db.execute(
        "SELECT symbol,name,ts,received,payload FROM channels WHERE symbol=ANY(%s)",
        (list(SYMBOLS),),
    ):
        channels[row["symbol"]][row["name"]] = dict(
            ts=row["ts"], received=row["received"], **row["payload"]
        )
    if trails is None:
        trails = market_trails(db)
    return {
        "mode": mode,
        "instruments": [
            dict(
                symbol=s,
                instrument_id="binance:" + s,
                channels=channels[s],
                trail=trails[s],
            )
            for s in SYMBOLS
        ],
    }


def market_trails(db):
    trails = {s: [] for s in SYMBOLS}
    for row in db.execute(
        """SELECT s.symbol,b.c FROM unnest(%s::text[]) s(symbol)
           CROSS JOIN LATERAL (
             SELECT ts,c FROM candles WHERE symbol=s.symbol ORDER BY ts DESC LIMIT 36
           ) b ORDER BY s.symbol,b.ts""",
        (list(SYMBOLS),),
    ):
        trails[row["symbol"]].append(row["c"])
    return trails


def quote_delta(previous, current):
    """A null delta means a full resync, including after a catalog change."""
    if not previous or previous["mode"] != current["mode"]:
        return None
    old, new = previous["instruments"], current["instruments"]
    if [i["symbol"] for i in old] != [i["symbol"] for i in new]:
        return None
    changes = []
    for a, b in zip(old, new):
        if a == b:
            continue
        delta = {"symbol": b["symbol"]}
        if a["trail"] != b["trail"]:
            delta["trail"] = b["trail"]
        if a["channels"].keys() != b["channels"].keys():
            return None
        delta["channels"] = {
            name: v for name, v in b["channels"].items() if v != a["channels"][name]
        }
        changes.append(delta)
    return changes


def candle_delta(previous, series):
    """Never use a previous selection's bars to patch a new selection."""
    if (
        not previous
        or not series
        or not series["bars"]
        or any(previous[k] != series[k] for k in ("symbol", "timeframe"))
    ):
        return None
    prior = {r["ts"]: r for r in previous["bars"]}
    changed = [r for r in series["bars"] if prior.get(r["ts"]) != r]
    if len(changed) >= len(series["bars"]) / 2:
        return None
    return {**series, "bars": changed, "timestamps": [r["ts"] for r in series["bars"]]}
