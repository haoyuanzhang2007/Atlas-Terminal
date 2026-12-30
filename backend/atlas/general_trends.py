"""Confirmed directional trends on closed Binance minute candles."""

import itertools
from datetime import datetime
from statistics import median
from zoneinfo import ZoneInfo

from .market import MINUTE, indicators
from .watch_signals import session

# Each window is measured against the same contract before the move began.
# (window in minutes, minimum absolute percentage change, minimum minute ATRs)
WINDOWS = ((3, 1.25, 3.5), (15, 2.5, 5.0))
BASELINE = 180
HISTORY = BASELINE + max(n for n, _, _ in WINDOWS)
MIN_VOLUME_RATIO = 4.5
QUIET_MS = 30 * MINUTE
MAX_LAG_MS = 30_000
DELIVERY_MS = 90_000
RULES = ("general-trend:v1:up", "general-trend:v1:down")


def detect(symbol, rows, at):
    """at is the minute close. Inputs must be ascending and end at that close."""
    if not rows or at % MINUTE or rows[-1]["ts"] + MINUTE != at:
        return None
    active_session = session(symbol, at - 1)
    history = []
    for i, row in enumerate(reversed(rows[-HISTORY:]), 1):
        if (
            row["ts"] != at - i * MINUTE
            or not row["closed"]
            or session(symbol, row["ts"]) != active_session
        ):
            break
        history.append(row)
    history.reverse()
    for size, min_pct, min_atr in WINDOWS:
        base, move = history[-(BASELINE + size) : -size], history[-size:]
        # Compare equal-length blocks. Require at least four complete blocks.
        if len(base) < max(30, 4 * size):
            continue
        if sum(r["vol"] > 0 for r in base[-30:]) < 24 or any(
            r["vol"] <= 0 for r in move
        ):
            continue
        start, end = base[-1]["c"], move[-1]["c"]
        delta = end - start
        pct = 100 * delta / start
        if abs(pct) < min_pct:
            continue
        sign = 1 if delta > 0 else -1
        edge = (
            max(r["h"] for r in base[-15:])
            if sign == 1
            else min(r["l"] for r in base[-15:])
        )
        if any(sign * (r["c"] - edge) <= 0 for r in move[-2:]):
            continue
        # Require price to progress over multiple closes and retain most of the move.
        closes = [start] + [r["c"] for r in move]
        steps = [sign * (b - a) for a, b in itertools.pairwise(closes)]
        extreme = max(r["h"] for r in move) if sign == 1 else min(r["l"] for r in move)
        if (
            sum(v > 0 for v in steps) < (size + 1) // 2
            or abs(delta) < 0.65 * sum(abs(v) for v in steps)
            or abs(delta) < 0.70 * abs(extreme - start)
        ):
            continue
        atr = indicators(base[-30:])["atr14"]
        if not atr or abs(delta) < min_atr * atr:
            continue
        block_volumes = [
            sum(r["vol"] for r in base[i - size : i])
            for i in range(len(base), size - 1, -size)
        ]
        normal = median(block_volumes)
        volume = sum(r["vol"] for r in move)
        if normal <= 0 or volume < MIN_VOLUME_RATIO * normal:
            continue
        return {
            "direction": "up" if sign == 1 else "down",
            "minutes": size,
            "price": end,
            "start_price": start,
            "boundary": edge,
            "change_pct": pct,
            "atr": atr,
            "move_atr": abs(delta) / atr,
            "volume_ratio": volume / normal,
            "baseline_minutes": len(block_volumes) * size,
            "closed_only": True,
        }
    return None


def message(symbol, signal, at):
    time = datetime.fromtimestamp(at / 1000, ZoneInfo("Asia/Shanghai")).strftime(
        "%m-%d %H:%M"
    )
    side = "上涨" if signal["direction"] == "up" else "下跌"
    detail = (
        f"{symbol} · 强趋势{side}\n"
        f"{time} 北京时间收盘 · {signal['minutes']} 分钟 {signal['change_pct']:+.2f}%\n"
        f"{signal['start_price']:.10g} → {signal['price']:.10g} · 突破边界 {signal['boundary']:.10g}\n"
        f"位移 {signal['move_atr']:.1f} 倍分钟 ATR · 同窗成交量 {signal['volume_ratio']:.1f} 倍\n"
        f"http://127.0.0.1:8780/chart/?symbol={symbol}"
    )
    peers = signal.get("peers")
    if peers:
        detail += "\n同窗未跟随 · 实际 / 历史联动估算（非预测）"
        for i, p in enumerate(peers):
            line = (
                f"\n{p['symbol'].removesuffix('USDT')} {p['change_pct']:+.2f}% / "
                f"{p['expected_pct']:+.2f}%  r={p['pearson']:+.2f}"
            )
            # Reserve space for the attached chart caption.
            if len(detail + line) > 820:
                detail += f"\n另有 {len(peers) - i} 项，详见跨资产"
                break
            detail += line
    return detail
