"""Short-horizon reversal setups shared by market analysis and watch alerts."""

import itertools
from datetime import datetime
from math import ceil, floor
from zoneinfo import ZoneInfo

from .market import MINUTE
from .watch_signals import FRESH_MS, SECOND_COUNT, session

VALID_MS = 30_000
SIDES = ("up", "down")
NAMES = {"up": "抄底做多", "down": "反弹做空"}


def read_inputs(db, symbol, ts, cache=None):
    bucket = ts // MINUTE * MINUTE
    cached = cache.get(symbol) if cache is not None else None
    if cached and cached[0] == bucket:
        minutes = cached[1]
    else:
        minutes = db.execute(
            """SELECT ts,o,h,l,c,vol,closed,received FROM candles
            WHERE symbol=%s AND closed AND ts<%s AND received<=%s ORDER BY ts DESC LIMIT 121""",
            (symbol, bucket, ts),
        ).fetchall()[::-1]
        if cache is not None and minutes and minutes[-1]["ts"] == bucket - MINUTE:
            cache[symbol] = bucket, minutes
    rows = db.execute(
        """SELECT ts,payload FROM interval_bars WHERE symbol=%s AND frame='1s'
        AND ts BETWEEN %s AND %s AND (payload->>'closed')::boolean ORDER BY ts DESC LIMIT %s""",
        (symbol, ts - (SECOND_COUNT + 6) * 1000, ts - 1000, SECOND_COUNT),
    ).fetchall()
    seconds = [dict(r["payload"], ts=r["ts"]) for r in reversed(rows)]
    quote = db.execute(
        """SELECT d.book,c.payload->>'tickSz' AS tick FROM market_depth d
        JOIN channels c ON c.symbol=d.symbol AND c.name='instruments'
        WHERE d.symbol=%s AND d.received BETWEEN %s AND %s AND (d.book->>'ts')::bigint BETWEEN %s AND %s""",
        (symbol, ts - FRESH_MS, ts, ts - FRESH_MS, ts),
    ).fetchone()
    book = quote["book"] if quote else {}
    if not book.get("asks") or not book.get("bids") or not quote["tick"]:
        return minutes, seconds, None
    return (
        minutes,
        seconds,
        (book["bids"][0][0], book["asks"][0][0], float(quote["tick"])),
    )


def evaluate_side(minutes, seconds, quote, ts, side, level, started):
    sign = 1 if side == "up" else -1
    floor_key, ceiling_key = ("l", "h") if sign == 1 else ("h", "l")
    bid, ask, tick = quote
    wait = {
        "status": "等待",
        "reason": "等下探支撑后收回" if sign == 1 else "等上探压力后回落",
        "direction": side,
        "level": level
        or (min if sign == 1 else max)(r[floor_key] for r in minutes[-15:]),
    }
    # Signed prices make both the level order and the evidence identical for shorts and longs.
    for i in range(len(minutes) - 1, max(14, len(minutes) - 5), -1):
        sweep = minutes[i]
        if sweep["ts"] < started:
            break
        past = minutes[i - 15 : i]
        if sweep["vol"] <= 0 or sum(r["vol"] > 0 for r in past) < 8:
            continue
        ref = (
            sign * level
            if level is not None
            else min(sign * r[floor_key] for r in past if r["vol"] > 0)
        )
        extreme = sign * sweep[floor_key]
        ranges = [
            max(r["h"] - r["l"], abs(r["h"] - p["c"]), abs(r["l"] - p["c"]))
            for p, r in itertools.pairwise(past)
        ]
        atr = sum(ranges) / len(ranges)
        margin = max(tick, 0.10 * atr)
        if (
            atr < 2 * tick
            or ref - extreme < tick * 0.99
            or sign * past[-1]["c"] < ref
            or sign * sweep["c"] < ref + margin
            or sign * sweep["c"] < (sign * sweep[ceiling_key] + extreme) / 2
            or max(sign * r[ceiling_key] for r in past[-5:]) - extreme < atr
        ):
            continue
        target = max(sign * r[ceiling_key] for r in past if r["vol"] > 0)
        plan = {
            "direction": side,
            "level": round(sign * ref, 12),
            "invalidation": sweep[floor_key],
            "reference_target": round(sign * target, 12),
            "atr": atr,
            "setup_at": sweep["ts"],
            "status": "等待",
            "reason": "已收回支撑，等回踩守住"
            if sign == 1
            else "已跌回压力下方，等反抽受阻",
        }
        end = sweep["ts"] + MINUTE
        following = minutes[i + 1 :]
        after = [r for r in seconds if r["ts"] >= end and r["vol"] > 0]
        if (
            any(r["vol"] > 0 and sign * r[floor_key] <= extreme for r in following)
            or any(sign * r[floor_key] <= extreme for r in after)
            or sign * (bid if sign == 1 else ask) <= extreme
        ):
            return {**plan, "status": "失效", "reason": "价格再次触及或越过本次极值"}
        retest = next(
            (
                r
                for r in following[:2]
                if r["vol"] > 0
                and extreme + tick * 0.99
                <= sign * r[floor_key]
                <= ref + max(tick, 0.25 * atr)
                and sign * r["c"] >= ref + margin
            ),
            None,
        )
        if retest is None:
            if ts >= end + 2 * MINUTE + FRESH_MS:
                return {
                    **plan,
                    "status": "过期",
                    "reason": "两根分钟线内未完成二次测试",
                }
            return plan
        earliest = max(r["received"] for r in [*past, sweep, retest])
        return check_trigger(plan, retest, seconds, quote, ts, earliest)
    return wait


def check_trigger(plan, retest, seconds, quote, ts, earliest):
    sign = 1 if plan["direction"] == "up" else -1
    ceiling_key = "h" if sign == 1 else "l"
    bid, ask, tick = quote
    entry = ask if sign == 1 else bid
    px = sign * entry
    atr = plan["atr"]
    extreme = sign * plan["invalidation"]
    target = sign * plan["reference_target"]
    trigger = sign * retest[ceiling_key] + tick
    plan.update(
        trigger=round(sign * trigger, 12),
        retest_at=retest["ts"],
        reason="等连续3个有成交的秒收盘越过触发价",
    )
    limit = min(extreme + 1.25 * atr, (target + 1.5 * extreme) / 2.5)
    if limit >= trigger:
        lo, hi = sorted((sign * trigger, sign * limit))
        plan.update(
            entry_low=round(ceil(lo / tick - 1e-8) * tick, 12),
            entry_high=round(floor(hi / tick + 1e-8) * tick, 12),
        )
    retest_end = retest["ts"] + MINUTE
    if earliest > retest_end + FRESH_MS:
        return {**plan, "status": "数据不足", "reason": "二次测试时缺少及时的分钟线"}
    start = ((max(retest_end, earliest) + 999) // 1000) * 1000
    if ts > retest_end + MINUTE + VALID_MS:
        return {**plan, "status": "过期", "reason": "触发窗口已结束"}
    bars = [r for r in seconds if r["ts"] >= start]
    if not bars:
        return plan
    if bars[0]["ts"] != start or any(
        r["received"] > ts
        or not 1000 <= r["received"] - r["ts"] <= 2700
        or (j and r["ts"] != bars[j - 1]["ts"] + 1000)
        for j, r in enumerate(bars)
    ):
        return {
            **plan,
            "status": "数据不足",
            "reason": "确认窗口秒线不连续或曾延迟",
        }
    run = 0
    for r in bars:
        if r["ts"] >= retest_end + MINUTE:
            break
        run = run + 1 if r["vol"] > 0 and sign * r["c"] >= trigger - tick * 0.01 else 0
        if run == 3:
            t = r["ts"] + 1000
            plan.update(trigger_at=t, valid_until=t + VALID_MS, quote=entry)
            if ts >= t + VALID_MS:
                return {**plan, "status": "过期", "reason": "本次触发超过30秒"}
            if ask - bid > 0.25 * atr:
                return {**plan, "status": "等待", "reason": "当前买卖价差过宽"}
            if px < trigger - tick * 1e-8:
                return {
                    **plan,
                    "status": "等待",
                    "reason": "当前报价已退回触发位以内",
                }
            risk = px - extreme
            room = target - px
            plan.update(
                distance_atr=round(risk / atr, 3), space_ratio=round(room / risk, 3)
            )
            if (
                "entry_low" not in plan
                or not plan["entry_low"] - tick * 1e-8
                <= entry
                <= plan["entry_high"] + tick * 1e-8
                or risk > 1.25 * atr
                or room < 1.5 * risk
            ):
                return {
                    **plan,
                    "status": "等待",
                    "reason": "现价距失效位过远或到区间对侧的空间不足",
                }
            return {
                **plan,
                "status": "入场候选",
                "reason": "二次测试后连续3个成交秒越过触发位",
            }
    if ts >= retest_end + MINUTE:
        return {**plan, "status": "过期", "reason": "一分钟内未越过触发价"}
    return plan


def assess(symbol, minutes, seconds, quote, ts, *, level=None, started=0):
    def unavailable(reason):
        return {
            s: {"direction": s, "status": "数据不足", "reason": reason} for s in SIDES
        }

    if not quote or not (0 < quote[0] <= quote[1] and quote[2] > 0):
        return unavailable("等待新鲜有效的买一、卖一与价格档位")
    if (
        not seconds
        or not 0 <= ts - seconds[-1]["ts"] - 1000 < FRESH_MS
        or seconds[-1]["received"] > ts
        or seconds[-1]["received"] - seconds[-1]["ts"] > 2700
    ):
        return unavailable("等待新鲜的已收盘秒线")
    # A gap or a change of underlying trading session starts a fresh lookback.
    clean = []
    current = session(symbol, ts)
    for r in minutes[-21:]:
        if (
            not r["closed"]
            or r["received"] > ts
            or r["ts"] + MINUTE > ts
            or session(symbol, r["ts"]) != current
        ):
            clean = []
            continue
        if clean and r["ts"] != clean[-1]["ts"] + MINUTE:
            clean = []
        clean.append(r)
    if (
        len(clean) < 16
        or ts - clean[-1]["ts"] - MINUTE > MINUTE + FRESH_MS
        or sum(r["vol"] > 0 for r in clean[-15:]) < 8
    ):
        return unavailable("连续的已收盘分钟线不足")
    return {
        s: evaluate_side(clean, seconds, quote, ts, s, level, started) for s in SIDES
    }


def notification(symbol, plan, *, terminal_link=True):
    at = datetime.fromtimestamp(
        plan["trigger_at"] / 1000, ZoneInfo("Asia/Shanghai")
    ).strftime("%H:%M:%S")
    detail = (
        f"{symbol} · {NAMES[plan['direction']]}候选 · {at} 北京时间\n{plan['reason']}。"
        f"触发价 {plan['trigger']:.10g}，当时报价 {plan['quote']:.10g}。\n"
        f"候选区间 {plan['entry_low']:.10g}–{plan['entry_high']:.10g}，失效价 {plan['invalidation']:.10g}。\n"
        f"对侧参考位 {plan['reference_target']:.10g}，空间 / 失效距离 {plan['space_ratio']:.2f} 倍。"
        "本次触发有效 30 秒。"
    )
    return (
        detail + f"\n本机终端 http://127.0.0.1:8780/chart/?symbol={symbol}"
        if terminal_link
        else detail
    )
