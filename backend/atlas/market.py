"""Exchange contracts and deterministic test frames. All timestamps are UTC milliseconds."""

import json
import math
import time
import tomllib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

with Path(__file__).with_name("market.toml").open("rb") as config_file:
    MARKET_CONFIG = tomllib.load(config_file)
catalog_path = Path(__file__).with_name("instruments.json")
if not catalog_path.exists():
    catalog_path = Path(__file__).with_name("demo.json")
INSTRUMENTS = json.loads(catalog_path.read_text(encoding="utf-8"))
SYMBOLS = tuple(INSTRUMENTS)
MarketSymbol = Literal[SYMBOLS]
SwapSymbol = Annotated[str, Field(pattern=r"^[A-Z0-9]+USDT$", max_length=64)]
PRIMARY_SYMBOL = SYMBOLS[0]
SECONDARY_SYMBOL = SYMBOLS[1] if len(SYMBOLS) > 1 else PRIMARY_SYMBOL
FIXTURE_PRICES = {s: (100 + i * 37, 2 + i) for i, s in enumerate(SYMBOLS)}
FIXTURE_PRECISIONS = {}
LIVE_RULES = MARKET_CONFIG["live_rules"]
CHANNELS = ("tickers", "mark-price", "open-interest", "funding-rate", "candle1m")
LIMIT_MS = MARKET_CONFIG["freshness_ms"]
if (
    set(LIMIT_MS) != set(CHANNELS)
    or any(type(v) is not int or v <= 0 for v in LIMIT_MS.values())
    or any(
        not 0 < LIVE_RULES[k] < 1000
        for k in ("minimum_rvol20", "minimum_body_atr", "reclaim_rvol20", "maximum_reversal_atr")
    )
    or not 0 <= LIVE_RULES["reclaim_cooldown_seconds"] <= 86400
    or not 0 <= LIVE_RULES["aggregation_seconds"] <= LIVE_RULES["cooldown_seconds"] <= 86400
):
    raise ValueError("invalid market thresholds")
MINUTE = 60_000


def now():
    return time.time_ns() // 1_000_000


def is_contract_base(symbol, unit):
    return bool(unit) and unit in (
        symbol.removesuffix("USDT"),
        INSTRUMENTS.get(symbol, {}).get("base_alias"),
    )


def number(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("nonfinite value")
    return value


def normalize(name, raw):
    if name in ("candle1m", "candle1s"):
        ts, o, h, l, c, vol, _, _, confirm = raw
        o, h, l, c, vol = map(number, (o, h, l, c, vol))
        if (
            int(ts) % (1000 if name == "candle1s" else MINUTE)
            or min(o, c) < l
            or max(o, c) > h
            or l <= 0
            or vol < 0
            or confirm not in ("0", "1")
        ):
            raise ValueError("invalid candle")
        return int(ts), dict(o=o, h=h, l=l, c=c, vol=vol, closed=confirm == "1")
    if name == "instruments":
        if (
            raw["instType"] != "SWAP"
            or raw["settleCcy"] != "USDT"
            or raw["ctType"] != "linear"
            or raw["state"] != "live"
        ):
            raise ValueError("unavailable contract")
        return int(raw.get("ts") or now()), {
            k: raw.get(k)
            for k in ("state", "tickSz", "lotSz", "ctVal", "ctValCcy", "settleCcy")
        }
    ts = int(raw["ts"])
    fields = {
        "tickers": ("last", "open24h", "vol24h", "volCcy24h", "high24h", "low24h"),
        "mark-price": ("markPx",),
        "open-interest": ("oi", "oiUsd", "oiCcy"),
        "funding-rate": ("fundingRate", "fundingTime", "nextFundingTime"),
    }[name]
    values = {
        k: number(raw[k]) if raw.get(k) not in (None, "") else None for k in fields
    }
    if values[fields[0]] is None or (
        name != "funding-rate"
        and values[fields[0]] <= 0
        and not (name == "open-interest" and values["oi"] == 0)
    ):
        raise ValueError("invalid quote")
    return ts, values


def fixture_bar(symbol, ts, closed=True, phase=1):
    # Stable across restarts, including the open of the next minute.
    base, amplitude = FIXTURE_PRICES[symbol]
    minute = ts // MINUTE

    def price(i):
        return base + amplitude * (
            math.sin(i / 37) + 0.55 * math.sin(i / 8.4) + 0.21 * math.sin(i * 1.47)
        )

    o = price(minute - 1)
    c = o + (price(minute) - o) * phase
    wick = amplitude * (0.03 + 0.08 * abs(math.sin(minute)))
    volume_base = 480 if symbol == PRIMARY_SYMBOL else 1100
    vol = volume_base * (1.2 + math.sin(minute * 0.63)) * phase
    if minute % 13 == 0:
        vol *= 4
    digits = FIXTURE_PRECISIONS.get(symbol, 2)
    return [
        str(ts),
        *[f"{v:.{digits}f}" for v in (o, max(o, c) + wick, min(o, c) - wick, c)],
        f"{vol:.2f}",
        "0",
        "0",
        "1" if closed else "0",
    ]


def fixture_frames(symbol, ts):
    start = ts // MINUTE * MINUTE
    bar = fixture_bar(symbol, start, False, max(0.01, (ts - start) / MINUTE))
    primary = symbol == PRIMARY_SYMBOL
    settle = (ts // 28_800_000 + 1) * 28_800_000
    quotes = {
        "tickers": dict(
            last=bar[4],
            open24h=fixture_bar(symbol, start - 1440 * MINUTE)[4],
            vol24h="182905" if primary else "72510",
        ),
        "mark-price": dict(
            markPx=round(float(bar[4]) * 1.00012, FIXTURE_PRECISIONS.get(symbol, 2))
        ),
        "open-interest": dict(oi=203451 if primary else 16832),
        "funding-rate": dict(
            fundingRate=0.0001 if primary else -0.00003,
            fundingTime=settle,
            nextFundingTime=settle + 28_800_000,
        ),
    }
    for name, values in quotes.items():
        yield name, [dict(values, ts=str(ts), instId=symbol)]
    yield "candle1m", [fixture_bar(symbol, start - MINUTE), bar]


def aggregate(rows, minutes):
    result = []
    for r in rows:
        bucket = r["ts"] // (minutes * MINUTE) * minutes * MINUTE
        if not result or bucket != result[-1]["ts"]:
            result.append(
                dict(
                    ts=bucket,
                    o=r["o"],
                    h=r["h"],
                    l=r["l"],
                    c=r["c"],
                    vol=0,
                    closed=True,
                    count=0,
                )
            )
        b = result[-1]
        b.update(
            h=max(b["h"], r["h"]),
            l=min(b["l"], r["l"]),
            c=r["c"],
            vol=b["vol"] + r["vol"],
            closed=b["closed"] and r["closed"],
            count=b["count"] + 1,
        )
    for b in result:
        b["closed"] &= b["count"] == minutes
    return result


def indicators(rows, minutes=1):
    # Restart warm-up after every hole. Use only contiguous completed buckets.
    clean = []
    for r in rows:
        if clean and r["ts"] - clean[-1]["ts"] != MINUTE * minutes:
            clean = []
        if r["closed"]:
            clean.append(r)
        elif r is not rows[-1]:
            clean = []
    result = dict(ema20=None, rsi14=None, atr14=None, rvol20=None)
    if len(clean) < 21:
        return result
    closes = [r["c"] for r in clean]
    ema = sum(closes[:20]) / 20
    for c in closes[20:]:
        ema += 2 / 21 * (c - ema)
    gains, losses, ranges = [], [], []
    for prev, r in zip(closes, clean[1:]):
        change = r["c"] - prev
        gains.append(max(0, change))
        losses.append(max(0, -change))
        ranges.append(max(r["h"] - r["l"], abs(r["h"] - prev), abs(r["l"] - prev)))

    def wilder(series):
        value = sum(series[:14]) / 14
        for x in series[14:]:
            value = (value * 13 + x) / 14
        return value

    gain, loss = wilder(gains), wilder(losses)
    mean_vol = sum(r["vol"] for r in clean[-21:-1]) / 20
    result.update(
        ema20=ema,
        rsi14=100 * gain / (gain + loss) if gain + loss else 50,
        atr14=wilder(ranges),
        rvol20=clean[-1]["vol"] / mean_vol if mean_vol else None,
    )
    return result


def extended_indicators(rows, minutes):
    from statistics import fmean, pstdev

    clean = []
    for r in rows:
        if not r["closed"]:
            if r is not rows[-1]:
                clean = []
            continue
        if clean and r["ts"] - clean[-1]["ts"] != minutes * MINUTE:
            clean = []
        clean.append(r)
    result = dict.fromkeys(
        ["sma20", "macd", "macd_signal", "boll_upper", "boll_lower", "vwap20", "adx14"]
    )
    if len(clean) < 20:
        return result
    closes = [r["c"] for r in clean]
    avg = fmean(closes[-20:])
    sd = pstdev(closes[-20:])
    volume = sum(r["vol"] for r in clean[-20:])
    result.update(
        sma20=avg,
        boll_upper=avg + 2 * sd,
        boll_lower=avg - 2 * sd,
        vwap20=sum((r["h"] + r["l"] + r["c"]) * r["vol"] / 3 for r in clean[-20:])
        / volume
        if volume
        else None,
    )

    def ema(seq, n):
        a = [fmean(seq[:n])]
        for v in seq[n:]:
            a.append(a[-1] + 2 / (n + 1) * (v - a[-1]))
        return a

    if len(clean) >= 26:
        macd = [a - b for a, b in zip(ema(closes, 12)[14:], ema(closes, 26))]
        result["macd"] = macd[-1]
        if len(macd) >= 9:
            result["macd_signal"] = ema(macd, 9)[-1]
    if len(clean) >= 28:
        movement = []
        for p, r in zip(clean, clean[1:]):
            up, down = r["h"] - p["h"], p["l"] - r["l"]
            movement.append(
                (
                    max(r["h"] - r["l"], abs(r["h"] - p["c"]), abs(r["l"] - p["c"])),
                    up if up > max(down, 0) else 0,
                    down if down > max(up, 0) else 0,
                )
            )
        smooth = [sum(c) for c in zip(*movement[:14])]
        dx = []
        for i in range(13, len(movement)):
            if i > 13:
                smooth = [v - v / 14 + n for v, n in zip(smooth, movement[i])]
            _, pos, neg = smooth
            dx.append(100 * abs(pos - neg) / (pos + neg) if pos + neg else 0)
        adx = fmean(dx[:14])
        for v in dx[14:]:
            adx += (v - adx) / 14
        result["adx14"] = adx
    return result
