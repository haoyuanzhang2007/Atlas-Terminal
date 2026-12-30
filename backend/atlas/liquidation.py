"""Scenario heatmap for linear USDT swaps, using paired public minute observations."""

import math

from .market import MINUTE

LEVERAGE = (10, 25, 50)
MAINTENANCE = 0.005
# Stable 0.1% price levels independent of the display window.
LOG_STEP = math.log1p(0.001)
PRICE_BANDS = 180
COLUMNS = 120


def _level(price):
    return math.exp(round(math.log(price) / LOG_STEP) * LOG_STEP)


def _advance(book, mark, oi, previous, short):
    retained = min(1, oi / previous) if previous else 0
    for price in list(book):
        crossed = mark >= price if short else mark <= price
        if crossed or not retained:
            del book[price]
        elif retained < 1:
            book[price] *= retained
    if oi > previous:
        for leverage in LEVERAGE:
            distance = 1 / leverage if short else -1 / leverage
            maintenance = MAINTENANCE if short else -MAINTENANCE
            price = _level(mark * (1 + distance) / (1 + maintenance))
            book[price] = book.get(price, 0) + (oi - previous) / len(LEVERAGE)


def heatmap(rows, start, end):
    """Use only finished minutes in [start, end). Never carry positions over a gap."""
    minutes = (end - start) // MINUTE
    stride = max(1, minutes // COLUMNS)
    observations = {
        row["bucket"]: (row["mark"], row["oi"])
        for row in rows
        if start <= row["bucket"] < end
        and row["mark"] is not None
        and row["oi"] is not None
        and math.isfinite(row["mark"])
        and row["mark"] > 0
        and math.isfinite(row["oi"])
        and row["oi"] >= 0
    }
    marks = [mark for mark, _ in observations.values()]
    # Include the widest leverage scenario on both sides and its price-level rounding.
    low = min(marks) * 0.90 if marks else None
    high = max(marks) * 1.10 if marks else None
    longs, shorts = {}, {}
    previous = None
    complete = True
    columns = []
    peak = 0
    for minute in range(minutes):
        sample = observations.get(start + minute * MINUTE)
        if sample is None:
            longs.clear()
            shorts.clear()
            previous = None
            complete = False
        else:
            mark, oi = sample
            if previous is not None:
                _advance(longs, mark, oi, previous, False)
                _advance(shorts, mark, oi, previous, True)
            previous = oi
        if (minute + 1) % stride:
            continue
        if complete:
            bands = {}
            for side, book in enumerate((longs, shorts)):
                for price, weight in book.items():
                    index = min(
                        PRICE_BANDS - 1,
                        max(0, int((price - low) / (high - low) * PRICE_BANDS)),
                    )
                    bands.setdefault(index, [0, 0])[side] += weight
            cells = [
                [index, long, short] for index, (long, short) in sorted(bands.items())
            ]
            peak = max(peak, max((long + short for _, long, short in cells), default=0))
            columns.append(dict(mark=mark, cells=cells))
        else:
            columns.append(None)
        complete = True

    # One shared scale across the displayed window and both sides.
    if peak:
        for column in columns:
            if column:
                column["cells"] = [
                    [i, round(long / peak * 100, 2), round(short / peak * 100, 2)]
                    for i, long, short in column["cells"]
                ]
    return dict(
        start=start,
        end=end,
        stride_minutes=stride,
        price_bands=PRICE_BANDS,
        low=low,
        high=high,
        columns=columns,
        observed=len(observations),
        last_minute=max(observations, default=None),
        leverage=LEVERAGE,
        maintenance=MAINTENANCE,
    )
