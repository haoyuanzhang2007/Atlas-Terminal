"""Causal watch rules on completed exchange candles. Timestamps denote bar opens."""

from datetime import datetime
from math import sqrt
from statistics import median
from zoneinfo import ZoneInfo

from .market import MINUTE, indicators

INTENTS = {"up": "看涨", "down": "看跌", "either": "只看大波动"}
STAGES = {
    "setup": "蓄势",
    "break": "启动突破",
    "impulse": "快速启动",
    "retest": "关键位收回",
    "risk": "反向破位",
}
SECOND_COUNT = 130
FRESH_MS = 5000
MARKET_HOURS = {}


def session(symbol, ts):
    hours = MARKET_HOURS.get(symbol.removesuffix("USDT"))
    if not hours:
        return "continuous"
    dt = datetime.fromtimestamp(ts / 1000, ZoneInfo(hours[0]))
    return (
        "regular"
        if dt.weekday() < 5 and hours[1] <= dt.hour * 60 + dt.minute < hours[2]
        else "off"
    )


def context(symbol, minutes, cutoff):
    clean = []
    current_session = session(symbol, cutoff)
    for row in minutes:
        if row["ts"] >= cutoff:
            break
        if not row["closed"] or session(symbol, row["ts"]) != current_session:
            clean = []
            continue
        if clean and row["ts"] != clean[-1]["ts"] + MINUTE:
            clean = []
        clean.append(row)
    if len(clean) < 30 or clean[-1]["ts"] != cutoff - MINUTE:
        return None
    atr = indicators(clean)["atr14"]
    if not atr or sum(r["vol"] > 0 for r in clean[-15:]) < 8:
        return None
    prices = [r["c"] for r in clean]
    widths = []
    for end in range(20, len(prices) + 1):
        window = prices[end - 20 : end]
        avg = sum(window) / 20
        widths.append(4 * sqrt(sum((x - avg) ** 2 for x in window) / 20) / avg)
    history = sorted(widths[:-1])
    return {
        "atr": atr,
        "compressed": widths[-1] <= history[(len(history) - 1) // 5],
        "high": max(r["h"] for r in clean[-15:]),
        "low": min(r["l"] for r in clean[-15:]),
    }


def detect(watch, ctx, seconds, tick, spread):
    if (
        not ctx
        or len(seconds) != SECOND_COUNT
        or not tick
        or spread is None
        or spread < 0
    ):
        return None
    if any(r["ts"] != seconds[0]["ts"] + i * 1000 for i, r in enumerate(seconds)):
        return None
    last = seconds[-1]
    if seconds[-10]["ts"] < watch["started"] or last["vol"] <= 0:
        return None
    atr = ctx["atr"]
    if spread > 0.35 * atr:
        return None
    vols = [r["vol"] for r in seconds]
    baseline = [sum(vols[i : i + 10]) for i in range(0, SECOND_COUNT - 10, 10)]
    normal = median(baseline)
    if normal <= 0 or sum(v > 0 for v in vols[-5:]) < 3:
        return None
    multiple = sum(vols[-10:]) / normal
    if multiple < 1.5:
        return None
    px = last["c"]
    pad = max(tick * 1.5, spread, 0.04 * atr)
    held = [r["c"] for r in seconds[-5:]]
    prior = seconds[-15:-5]
    moves = sorted(
        abs(seconds[i + 9]["c"] - seconds[i]["o"])
        for i in range(0, SECOND_COUNT - 10, 10)
    )
    jump = max(1.6 * atr, 2 * moves[-2], 3 * pad)
    candidates = []
    for direction, sign in (("up", 1), ("down", -1)):
        same = watch["intent"] in ("either", direction)
        level = watch["level"] or (ctx["high"] if sign == 1 else ctx["low"])
        edge = min(sign * (v - level) for v in held)
        before = [sign * (r["c"] - level) for r in prior]
        move = sign * (px - seconds[-10]["o"])
        stage = None
        if multiple >= 2.5 and edge >= pad and min(before) <= 0 and move >= 0.25 * atr:
            stage = "break" if same else "risk"
        elif (
            same
            and watch["level"]
            and multiple >= 2
            and edge >= pad
            and before[0] >= pad
            and min(sign * (r["l" if sign == 1 else "h"] - level) for r in prior) <= pad
            and move > 0
        ):
            stage = "retest"
        elif (
            same
            and multiple >= 4
            and move >= jump
            and min(sign * (v - seconds[-10]["o"]) for v in held) > jump / 3
        ):
            stage = "impulse"
            level = seconds[-10]["o"]
        elif (
            same
            and multiple >= 1.8
            and ctx["compressed"]
            and -0.3 * atr <= sign * (px - level) <= 0
            and move >= pad
        ):
            stage = "setup"
        if stage:
            rank = {"risk": 5, "break": 4, "retest": 3, "impulse": 2, "setup": 1}[stage]
            candidates.append(
                (
                    rank,
                    {
                        "stage": stage,
                        "direction": direction,
                        "price": px,
                        "level": level,
                        "atr": atr,
                        "volume_ratio": multiple,
                        "distance_atr": abs(px - level) / atr,
                    },
                )
            )
    return max(candidates, key=lambda pair: pair[0])[1] if candidates else None


def advance(episodes, candidate, ts):
    """Persist a directional episode until five quiet minutes. A setup can escalate immediately."""
    side, stage = candidate["direction"], candidate["stage"]
    previous = episodes.get(side, {})
    if ts <= previous.get("last", -1):
        return False
    seen = previous.get("seen", []) if ts - previous.get("last", 0) <= 300_000 else []
    group = "startup" if stage in ("impulse", "break") else stage
    send = group not in seen and (group != "setup" or not seen)
    episodes[side] = {"last": ts, "seen": seen + [group] if send else seen}
    return send


def message(symbol, intent, signal, ts, oi_change=None):
    side = "向上" if signal["direction"] == "up" else "向下"
    stage = signal["stage"]
    sign = "下方" if signal["direction"] == "up" else "上方"
    condition = {
        "setup": "观察边界能否放量突破；退回区间内部则解除蓄势。",
        "impulse": "观察能否维持加速；回到起动价格附近则动量减弱。",
        "risk": "若重新收回关键价，可重新评估此次反向破位。",
        "break": f"若重新回到关键价{sign}，复核这次突破。",
        "retest": f"若再次回到关键价{sign}，复核本次收回。",
    }[stage]
    time = datetime.fromtimestamp(ts / 1000, ZoneInfo("Asia/Shanghai")).strftime(
        "%m-%d %H:%M:%S"
    )
    oi = f" · 持仓数量约5分钟变化 {oi_change:+.2f}%" if oi_change is not None else ""
    return (
        f"{symbol} · {INTENTS[intent]} · {side}{STAGES[stage]}\n"
        f"{time} 北京时间 · 现价 {signal['price']:.10g} · 参考价 {signal['level']:.10g}\n"
        f"10秒量 {signal['volume_ratio']:.1f} 倍 · 距参考价 {signal['distance_atr']:.2f} ATR{oi}\n"
        f"{condition}\n本机终端 http://127.0.0.1:8780/chart/?symbol={symbol}"
    )
