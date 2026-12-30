"""Compare per-contract price and activity over aligned, completed UTC minutes."""

import math

from .market import MINUTE, SYMBOLS

WINDOWS = (5, 15, 60, 240)


def snapshot(rows, end):
    # The minute candle is keyed by its *opening* time. Include one anchor
    # close before the window. Never replace a missing close with a nearby one.
    series = {s: {} for s in SYMBOLS}
    for row in rows:
        if row["symbol"] in series and row["closed"] and row["ts"] < end:
            series[row["symbol"]][row["ts"]] = (row["c"], row["vol"])
    result = []
    for symbol, by_time in series.items():
        bars = []
        for k in range(1, max(WINDOWS) + 2):
            bar = by_time.get(end - k * MINUTE)
            if bar is None or not math.isfinite(bar[0]) or bar[0] <= 0:
                break
            bars.append(bar)
        changes = {}
        for width in WINDOWS:
            changes[str(width)] = (
                round(100 * (bars[0][0] / bars[width][0] - 1), 6)
                if len(bars) > width
                else None
            )
        ratio = None
        volumes = [volume for _, volume in bars[:25]]
        if len(volumes) == 25 and all(math.isfinite(v) and v >= 0 for v in volumes):
            reference = sum(volumes[5:]) / 4
            if reference > 0:
                ratio = round(sum(volumes[:5]) / reference, 4)
        result.append(
            {
                "symbol": symbol,
                "minutes": len(bars),
                "changes": changes,
                "volume_ratio": ratio,
            }
        )
    return {"asof": end, "items": result}


def read(db, clock):
    # Small grace for a final exchange frame. All symbols use the same end.
    end = (clock - 8_000) // MINUTE * MINUTE
    rows = db.execute(
        """SELECT symbol,ts,c,vol,closed FROM candles
        WHERE ts >= %s AND ts < %s AND closed AND symbol=ANY(%s)""",
        (end - (max(WINDOWS) + 1) * MINUTE, end, list(SYMBOLS)),
    )
    return snapshot(rows, end)
