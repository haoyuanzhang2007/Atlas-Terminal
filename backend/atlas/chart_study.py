"""One causal pass through closed candles. Reset every accumulator on gaps."""

from collections import deque
from math import sqrt
from statistics import fmean

from .market import MINUTE


class _Smooth:
    """Seed a rolling EMA or Wilder average with the first n observations."""

    def __init__(self, length, *, wilder=False):
        self.length = length
        self.alpha = 1 / length if wilder else 2 / (length + 1)
        self.count = 0
        self.value = 0.0

    def add(self, number):
        if self.count < self.length:
            self.value += number
            self.count += 1
            if self.count < self.length:
                return None
            self.value /= self.length
        else:
            self.value += self.alpha * (number - self.value)
        return self.value


class _ParabolicSAR:
    """Wilder SAR, using the first two closed bars to initialize direction."""

    def __init__(self):
        self.value = None
        self.acceleration = 0.02

    def advance(self, rows):
        bar = rows[-1]
        if self.value is None:
            self.rising = bar["c"] >= rows[-2]["c"]
            floor = min(r["l"] for r in rows[-2:])
            ceiling = max(r["h"] for r in rows[-2:])
            self.value, self.extreme = (floor, ceiling) if self.rising else (ceiling, floor)
            return self.value
        target = self.value + self.acceleration * (self.extreme - self.value)
        if self.rising:
            target = min(target, rows[-2]["l"], rows[-3]["l"])
            reverse = bar["l"] < target
            extreme = max(bar["h"], self.extreme)
        else:
            target = max(target, rows[-2]["h"], rows[-3]["h"])
            reverse = bar["h"] > target
            extreme = min(bar["l"], self.extreme)
        if reverse:
            self.value = extreme
            self.rising = not self.rising
            self.extreme = bar["h"] if self.rising else bar["l"]
            self.acceleration = 0.02
        else:
            if extreme != self.extreme:
                self.acceleration = min(0.2, self.acceleration + 0.02)
            self.value, self.extreme = target, extreme
        return self.value


class _Studies:
    """Keep fixed-size windows, never rescan the whole prefix for a new point."""

    def __init__(self, period):
        self.period = period
        self.rows = deque(maxlen=max(period + 1, 30))
        self.stoch = deque(maxlen=3)
        self.rsis = deque(maxlen=14)
        self.sar = _ParabolicSAR()
        self.obv = self.adl = 0
        self.k = self.d = 50
        self.ema5 = _Smooth(5)
        self.ema10 = _Smooth(10)
        self.ema = _Smooth(period)
        self.ema20 = _Smooth(20)
        self.fast = _Smooth(12)
        self.slow = _Smooth(26)
        self.signal = _Smooth(9)
        self.atr = _Smooth(14, wilder=True)
        self.gain = _Smooth(14, wilder=True)
        self.loss = _Smooth(14, wilder=True)
        self.up = _Smooth(14, wilder=True)
        self.down = _Smooth(14, wilder=True)
        self.adx = _Smooth(14, wilder=True)

    def add(self, row):
        p = dict.fromkeys(
            [
                "ema20",
                "rsi14",
                "atr14",
                "rvol20",
                "sma20",
                "macd",
                "macd_signal",
                "boll_upper",
                "boll_lower",
                "vwap20",
                "adx14",
            ]
        )
        p["ts"] = row["ts"]
        self.rows.append(row)
        rows = list(self.rows)
        c, n = row["c"], self.period
        p.update(volume=row["vol"], ema5=self.ema5.add(c), ema10=self.ema10.add(c))
        if len(rows) >= 5:
            p["vol_ma5"] = fmean(r["vol"] for r in rows[-5:])
        if len(rows) >= 10:
            p["vol_ma10"] = fmean(r["vol"] for r in rows[-10:])
        if len(rows) >= 2:
            p["sar"] = self.sar.advance(rows)
        if row["h"] != row["l"]:
            self.adl += (2 * c - row["l"] - row["h"]) / (row["h"] - row["l"]) * row["vol"]
        if len(rows) > 1:
            diff = c - rows[-2]["c"]
            self.obv += row["vol"] if diff > 0 else -row["vol"] if diff < 0 else 0
        p.update(obv=self.obv, adl=self.adl)
        if len(rows) >= 9:
            h, l = max(x["h"] for x in rows[-9:]), min(x["l"] for x in rows[-9:])
            rsv = 100 * (c - l) / (h - l) if h > l else 50
            self.k = (2 * self.k + rsv) / 3
            self.d = (2 * self.d + self.k) / 3
            p.update(kdj_k=self.k, kdj_d=self.d, kdj_j=3 * self.k - 2 * self.d)
        if len(rows) >= 24:
            p["bbi"] = fmean(fmean(x["c"] for x in rows[-v:]) for v in (3, 6, 12, 24))
        if len(rows) >= 15:
            typical = [(x["h"] + x["l"] + x["c"]) / 3 for x in rows[-15:]]
            money = [t * r["vol"] for t, r in zip(typical[1:], rows[-14:])]
            pos = sum(m for a, b, m in zip(typical, typical[1:], money) if b > a)
            neg = sum(m for a, b, m in zip(typical, typical[1:], money) if b < a)
            if pos + neg:
                p["mfi"] = 100 * pos / (pos + neg)
            p["mom"] = c - rows[-15]["c"]
        ema = self.ema.add(c)
        ema20 = self.ema20.add(c)
        fast, slow = self.fast.add(c), self.slow.add(c)
        if slow is not None:
            diff = fast - slow
            signal = self.signal.add(diff)
            p.update(macd=diff, macd_signal=signal)
            if signal is not None:
                p["macd_hist"] = diff - signal
        if ema is not None:
            window = rows[-n:]
            p.update(
                custom_ema=ema,
                custom_sma=fmean(x["c"] for x in window),
                custom_wma=sum(i * x["c"] for i, x in enumerate(window, 1))
                / (n * (n + 1) / 2),
                dc_high=max(x["h"] for x in window),
                dc_low=min(x["l"] for x in window),
            )
        if len(rows) > n and rows[-n - 1]["c"]:
            p["roc"] = 100 * (c / rows[-n - 1]["c"] - 1)
        if len(rows) >= 14:
            low = min(x["l"] for x in rows[-14:])
            high = max(x["h"] for x in rows[-14:])
            if high > low:
                p["wr"] = -100 * (high - c) / (high - low)
                p["stoch_k"] = 100 * (c - low) / (high - low)
                self.stoch.append(p["stoch_k"])
                if len(self.stoch) == 3:
                    p["stoch_d"] = fmean(self.stoch)
            else:
                self.stoch.clear()
        if len(rows) >= 20:
            window = rows[-20:]
            avg = fmean(x["c"] for x in window)
            sd = sqrt(fmean((x["c"] - avg) ** 2 for x in window))
            volume = sum(x["vol"] for x in window)
            typical = [(x["h"] + x["l"] + x["c"]) / 3 for x in window]
            mean = fmean(typical)
            deviation = fmean(abs(x - mean) for x in typical)
            p.update(sma20=avg, boll_upper=avg + 2 * sd, boll_lower=avg - 2 * sd)
            if avg:
                p.update(
                    bias=(c / avg - 1) * 100,
                    bbw=400 * sd / avg,
                    env_high=avg * 1.025,
                    env_low=avg * 0.975,
                )
            if sd:
                p["percent_b"] = (c - avg + 2 * sd) / (4 * sd)
            if volume:
                p["vwap20"] = (
                    sum(x * r["vol"] for x, r in zip(typical, window)) / volume
                )
            if deviation:
                p["cci20"] = (typical[-1] - mean) / (0.015 * deviation)
        if len(rows) > 1:
            prev = rows[-2]
            change = c - prev["c"]
            gain = self.gain.add(max(0, change))
            loss = self.loss.add(max(0, -change))
            if gain is not None:
                rsi = 100 * gain / (gain + loss) if gain + loss else 50
                self.rsis.append(rsi)
                if len(self.rsis) == 14:
                    bottom, top = min(self.rsis), max(self.rsis)
                    if top > bottom:
                        p["stoch_rsi"] = 100 * (rsi - bottom) / (top - bottom)
            tr = max(row["h"], prev["c"]) - min(row["l"], prev["c"])
            atr = self.atr.add(tr)
            up = row["h"] - prev["h"]
            down = prev["l"] - row["l"]
            positive = self.up.add(up if up > max(down, 0) else 0)
            negative = self.down.add(down if down > max(up, 0) else 0)
            if positive is not None:
                if atr:
                    p.update(di_plus=positive * 100 / atr, di_minus=negative * 100 / atr)
                total = positive + negative
                dx = 100 * abs(positive - negative) / total if total else 0
                p["adx14"] = self.adx.add(dx)
            # Match the public indicators() snapshot's common warm-up boundary.
            if len(rows) >= 21:
                mean_volume = fmean(x["vol"] for x in rows[-21:-1])
                p.update(
                    ema20=ema20,
                    rsi14=100 * gain / (gain + loss) if gain + loss else 50,
                    atr14=atr,
                    rvol20=row["vol"] / mean_volume if mean_volume else None,
                    kc_high=ema20 + 2 * atr,
                    kc_low=ema20 - 2 * atr,
                )
        return p


def technical_series(rows, step, period):
    result = []
    state = None
    for row in rows:
        if not row["closed"]:
            state = None
            result.append({"ts": row["ts"]})
            continue
        if state is None or row["ts"] != result[-1]["ts"] + step * MINUTE:
            state = _Studies(period)
        result.append(state.add(row))
    return result
