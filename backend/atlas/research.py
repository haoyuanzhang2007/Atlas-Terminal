"""Closed-bar analytics including the default pair comparison."""

from math import log
from statistics import fmean, pstdev

from .market import PRIMARY_SYMBOL, MINUTE, SECONDARY_SYMBOL


def ranks(values):
    pairs = sorted(enumerate(values), key=lambda p: p[1])
    result = [0.0] * len(pairs)
    i = 0
    while i < len(pairs):
        j = i + 1
        while j < len(pairs) and pairs[j][1] == pairs[i][1]:
            j += 1
        for index, _ in pairs[i:j]:
            result[index] = (i + j - 1) / 2
        i = j
    return result


def covariance(x, y):
    a, b = fmean(x), fmean(y)
    return fmean((u - a) * (v - b) for u, v in zip(x, y))


def corr(x, y):
    denom = pstdev(x) * pstdev(y)
    return covariance(x, y) / denom if denom else None


def relationship(rows, window):
    prices = {
        s: {r["ts"]: r["c"] for r in rows if r["symbol"] == s and r["closed"]}
        for s in (PRIMARY_SYMBOL, SECONDARY_SYMBOL)
    }
    a, b = prices[PRIMARY_SYMBOL], prices[SECONDARY_SYMBOL]
    common = sorted(a.keys() & b.keys())
    end = max((max(p, default=0) for p in (a, b)), default=0)
    t = end
    pairs = []
    while (
        len(pairs) < window
        and t in a
        and t in b
        and t - MINUTE in a
        and t - MINUTE in b
    ):
        pairs.append((log(a[t] / a[t - MINUTE]), log(b[t] / b[t - MINUTE])))
        t -= MINUTE
    out = {
        "window": window,
        "samples": len(pairs),
        "end": end,
        "start": t,
        "metrics": None,
        "points": [],
    }
    if PRIMARY_SYMBOL == SECONDARY_SYMBOL or len(pairs) < window:
        return out
    x, y = zip(*reversed(pairs))
    vx = covariance(x[:-1], x[:-1])
    if not vx:
        return out
    # Fit secondary on primary through the previous bar, then score the held-out residual.
    beta = covariance(x[:-1], y[:-1]) / vx
    alpha = fmean(y[:-1]) - beta * fmean(x[:-1])
    residual = [v - alpha - beta * u for u, v in zip(x, y)]
    scale = pstdev(residual[:-1])
    mid = len(x) // 2
    first_corr = corr(x[:mid], y[:mid])
    last_corr = corr(x[mid:], y[mid:])
    out["metrics"] = {
        "early_pearson": first_corr,
        "late_pearson": last_corr,
        "correlation_change": last_corr - first_corr
        if first_corr is not None and last_corr is not None
        else None,
        "residual_bp": residual[-1] * 10000,
        "threshold_z": 2,
        "self_primary": 1 if pstdev(x) > 0 else None,
        "self_secondary": 1 if pstdev(y) > 0 else None,
        "pearson": corr(x, y),
        "spearman": corr(ranks(x), ranks(y)),
        "beta": beta,
        "z": residual[-1] / scale if scale else None,
        "primary_leads": corr(x[:-1], y[1:]),
        "secondary_leads": corr(y[:-1], x[1:]),
    }
    recent_vol = pstdev(y[-15:])
    reference = pstdev(y[:-15])
    out["regime"] = (
        "unavailable"
        if not reference
        else "elevated"
        if recent_vol / reference >= 1.5
        else "quiet"
        if recent_vol / reference <= 0.67
        else "normal"
    )
    out["vol_ratio"] = recent_vol / reference if reference else None
    out["points"] = [
        {"ts": u, "primary": 100 * a[u] / a[t], "secondary": 100 * b[u] / b[t]}
        for u in common
        if u >= t
    ]
    # Extend the uninterrupted prefix for prior rolling fits; every scored return stays held out.
    earliest = t
    while (
        earliest - MINUTE in a
        and earliest - MINUTE in b
        and t - earliest < 120 * MINUTE
    ):
        earliest -= MINUTE
    full_x = [
        log(a[u] / a[u - MINUTE])
        for u in range(earliest + MINUTE, end + MINUTE, MINUTE)
    ]
    full_y = [
        log(b[u] / b[u - MINUTE])
        for u in range(earliest + MINUTE, end + MINUTE, MINUTE)
    ]
    last = len(full_x) - 1
    ends = sorted({last, *range(window - 1, last, max(1, (last - window + 1) // 24))})
    trace = []
    for j in ends:
        xx, yy = full_x[j - window + 1 : j], full_y[j - window + 1 : j]
        var = covariance(xx, xx)
        if not var:
            continue
        slope = covariance(xx, yy) / var
        intercept = fmean(yy) - slope * fmean(xx)
        scale = pstdev(v - intercept - slope * u for u, v in zip(xx, yy))
        held = full_y[j] - intercept - slope * full_x[j]
        trace.append(
            {
                "ts": earliest + (j + 1) * MINUTE,
                "beta": slope,
                "pearson": corr(
                    full_x[j - window + 1 : j + 1], full_y[j - window + 1 : j + 1]
                ),
                "spearman": corr(
                    ranks(full_x[j - window + 1 : j + 1]),
                    ranks(full_y[j - window + 1 : j + 1]),
                ),
                "residual_bp": 10000 * held,
                "z": held / scale if scale else None,
            }
        )
    out["rolling"] = trace
    return out
