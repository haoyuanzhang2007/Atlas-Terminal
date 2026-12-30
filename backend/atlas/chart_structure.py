"""Causal chart overlays from the latest contiguous run of closed Binance candles."""

import math

FRAME_MS = {
    "1s": 1000,
    "1m": 60_000,
    "1d": 86_400_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
}
LAYERS = (
    "liquidity",
    "order_block",
    "breaker",
    "structure",
    "fvg",
    "support",
    "resistance",
    "triangle",
)


def geometry(run, layers):
    """Require confirmed pivots; no extrapolation beyond the last closed bar."""
    if len(run) < 15:
        return []
    rows = run[-80:]
    close = rows[-1]["c"]
    tr = [max(b["h"], a["c"]) - min(b["l"], a["c"]) for a, b in zip(rows, rows[1:])]
    pad = sum(tr[-14:]) / 14 * 0.22
    if not pad:
        return []
    points = {}
    result = []
    for key, kind, side, extreme, sign in (
        ("l", "support", "bull", min, 1),
        ("h", "resistance", "bear", max, -1),
    ):
        pivots = [
            (i, r[key])
            for i, r in enumerate(rows[2:-2], 2)
            if r[key] == extreme(b[key] for b in rows[i - 2 : i + 3]) and r[key] != rows[i - 1][key]
        ]
        points[key] = pivots
        valid = [
            (i, p)
            for i, p in pivots
            if sign * (close - p) >= 0
            and all(sign * (bar["c"] - p) >= -pad for bar in rows[i + 1 :])
        ]
        if valid and kind in layers:
            _, price = min(valid, key=lambda pair: abs(pair[1] - close))
            hits = [(i, p) for i, p in valid if abs(p - price) <= pad]
            result.append(
                dict(
                    kind=kind,
                    side=side,
                    low=max(price - pad, price * 0.99),
                    high=price + pad,
                    start=rows[hits[0][0]]["ts"],
                    end=None,
                    touches=len(hits),
                    confirmed=rows[hits[-1][0] + 2]["ts"],
                )
            )
    if "triangle" in layers and all(len(v) >= 2 for v in points.values()):
        (h0, yh0), (h1, yh1) = points["h"][-2:]
        (l0, yl0), (l1, yl1) = points["l"][-2:]
        start = max(h0, l0)
        end = len(rows) - 1

        def top(i):
            return yh0 + (yh1 - yh0) * (i - h0) / (h1 - h0)

        def bottom(i):
            return yl0 + (yl1 - yl0) * (i - l0) / (l1 - l0)

        if (
            yh0 - yh1 > pad
            and yl1 - yl0 > pad
            and start < min(h1, l1)
            and end - start >= 8
            and top(end) > bottom(end)
            and top(end) - bottom(end) < 0.8 * (top(start) - bottom(start))
            and all(bottom(i) - pad <= rows[i]["c"] <= top(i) + pad for i in range(start, end + 1))
        ):
            result.append(
                dict(
                    kind="triangle",
                    side="neutral",
                    start=rows[start]["ts"],
                    end=rows[end]["ts"],
                    low=bottom(start),
                    high=top(start),
                    end_low=bottom(end),
                    end_high=top(end),
                    state="收敛三角形候选 · 方向未定",
                )
            )
    return result


def chart_structure(series, at, layers):
    frame = series["timeframe"]
    step = FRAME_MS[frame]
    run = []
    for row in series["bars"]:
        ts = row["ts"]
        if ts + step > at:
            break
        if not row["closed"]:
            run.clear()
            continue
        prices = [row[k] for k in ("l", "o", "c", "h")]
        if (
            type(ts) is not int
            or ts % step
            or not all(math.isfinite(p) for p in prices)
            or not 0 < prices[0] <= min(prices[1:3]) <= max(prices[1:3]) <= prices[3]
        ):
            raise ValueError("无效 K 线")
        if run and ts != run[-1]["ts"] + step:
            run.clear()
        run.append(row)

    levels, zones, marks = [], [], []
    trend = None
    for i, bar in enumerate(run):
        ts, high, low, close = (bar[k] for k in ("ts", "h", "l", "c"))
        for zone in zones[:]:
            bull = zone["side"] == "bull"
            if close < zone["low"] if bull else close > zone["high"]:
                zones.remove(zone)
                if zone["kind"] == "order_block":
                    zones.append(
                        dict(
                            zone,
                            kind="breaker",
                            start=ts,
                            confirmed=ts,
                            side="bear" if bull else "bull",
                        )
                    )
            elif zone["kind"] == "fvg" and (
                low <= zone["low"] if bull else high >= zone["high"]
            ):
                zones.remove(zone)

        if i >= 4:
            pivot = run[i - 2]
            neighbors = run[i - 4 : i - 2] + run[i - 1 : i + 1]
            for side, key in (("buy", "h"), ("sell", "l")):
                price = pivot[key]
                if all(
                    price > p[key] if side == "buy" else price < p[key]
                    for p in neighbors
                ):
                    levels.append(
                        {
                            "kind": "liquidity",
                            "side": side,
                            "low": price,
                            "high": price,
                            "start": pivot["ts"],
                            "confirmed": ts,
                            "end": None,
                        }
                    )

        # Multiple pivots can break on the same bar. Use the latest broken one for the block.
        broken = {}
        for level in levels:
            if level["end"] is not None:
                continue
            buy, price = level["side"] == "buy", level["low"]
            crossed = high > price if buy else low < price
            if not crossed:
                continue
            level["end"] = ts
            closed_beyond = close > price if buy else close < price
            if closed_beyond:
                broken["bull" if buy else "bear"] = level
                level["state"] = "broken"
            else:
                level["state"] = "swept"
        for side, level in broken.items():
            marks.append(
                {
                    "kind": "structure",
                    "side": side,
                    "low": level["low"],
                    "high": level["high"],
                    "start": level["start"],
                    "end": ts,
                    "state": "CHoCH" if trend and trend != side else "BOS",
                }
            )
            trend = side
            for prev in reversed(run[:i]):
                if prev["ts"] < level["start"]:
                    break
                opposite = (
                    prev["c"] < prev["o"] if side == "bull" else prev["c"] > prev["o"]
                )
                if opposite:
                    zone = {
                        "kind": "order_block",
                        "side": side,
                        "low": prev["l"],
                        "high": prev["h"],
                        "start": prev["ts"],
                        "confirmed": ts,
                        "end": None,
                    }
                    if not any(
                        z["start"] == zone["start"]
                        and z["kind"] == "order_block"
                        and z["side"] == side
                        for z in zones
                    ):
                        zones.append(zone)
                    break
        if i >= 2:
            old = run[i - 2]
            if low > old["h"] or high < old["l"]:
                bull = low > old["h"]
                zones.append(
                    {
                        "kind": "fvg",
                        "side": "bull" if bull else "bear",
                        "low": old["h"] if bull else high,
                        "high": low if bull else old["l"],
                        "start": old["ts"],
                        "confirmed": ts,
                        "end": None,
                    }
                )

    close = run[-1]["c"] if run else None
    output = geometry(run, layers)
    if len(run) >= 5:
        for kind in layers:
            group = [
                r
                for r in levels + zones + marks
                if r["kind"] == kind and r.get("state") != "broken"
            ]
            for side in ("buy", "sell", "bull", "bear"):
                choices = [r for r in group if r["side"] == side]
                if kind == "structure":
                    output.extend(choices[-2:])
                else:
                    choices.sort(
                        key=lambda r: (
                            max(r["low"] - close, close - r["high"], 0),
                            -r["start"],
                        )
                    )
                    if kind == "liquidity":
                        output.extend([r for r in choices if r["end"] is None][:2])
                        output.extend(
                            sorted(
                                (r for r in choices if r["end"] is not None),
                                key=lambda r: -r["end"],
                            )[:1]
                        )
                    else:
                        output.extend(choices[:2])
    return {
        "symbol": series["symbol"],
        "frame": frame,
        "mode": series["mode"],
        "asof_ms": at,
        "last_closed_ms": run[-1]["ts"] if run else None,
        "close": close,
        "bars_used": len(run),
        "status": "insufficient"
        if len(run) < 5
        else "stale"
        if at - run[-1]["ts"] >= 2 * step
        else "ok",
        "layers": list(dict.fromkeys(layers)),
        "annotations": output,
    }
