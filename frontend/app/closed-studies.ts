// Streaming counterpart of atlas/chart_study.py. Input candles are chronological.
// All calculation windows contain only confirmed, contiguous closes.
import type { Bar } from "./types";

export type StudyPoint = { ts: number } & Record<string, number | null>;

class Average {
  private count = 0;
  private value = 0;
  private readonly length: number;
  private readonly alpha: number;
  constructor(length: number, wilder = false) {
    this.length = length;
    this.alpha = wilder ? 1 / length : 2 / (length + 1);
  }
  add(value: number) {
    if (this.count < this.length) {
      this.value += value;
      if (++this.count < this.length) return null;
      this.value /= this.length;
    } else this.value += this.alpha * (value - this.value);
    return this.value;
  }
}

// Summing prices to full precision matters for narrow volatility bands.
function mean(values: number[]) {
  let sum = 0,
    correction = 0;
  for (const value of values) {
    const t = sum + value;
    correction +=
      Math.abs(sum) >= Math.abs(value) ? sum - t + value : value - t + sum;
    sum = t;
  }
  return (sum + correction) / values.length;
}
const typical = (b: Bar) => (b.h + b.l + b.c) / 3;
const closing = (b: Bar) => b.c;
const volume = (b: Bar) => b.vol;
const high = (b: Bar) => b.h;
const low = (b: Bar) => b.l;
function fifo<T>(values: T[], item: T, size: number) {
  values.push(item);
  if (values.length > size) values.shift();
}

class Parabolic {
  private level: number | null = null;
  private extreme = 0;
  private rising = false;
  private acceleration = 0.02;
  add(rows: Bar[]) {
    const bar = rows.at(-1)!,
      prev = rows.at(-2)!;
    if (this.level === null) {
      this.rising = bar.c >= prev.c;
      const floor = Math.min(bar.l, prev.l),
        ceiling = Math.max(bar.h, prev.h);
      this.level = this.rising ? floor : ceiling;
      this.extreme = this.rising ? ceiling : floor;
    } else {
      const next = this.level + this.acceleration * (this.extreme - this.level);
      const target = this.rising
        ? Math.min(next, prev.l, rows.at(-3)!.l)
        : Math.max(next, prev.h, rows.at(-3)!.h);
      const extreme = this.rising
        ? Math.max(bar.h, this.extreme)
        : Math.min(bar.l, this.extreme);
      if (this.rising ? bar.l < target : bar.h > target) {
        this.level = extreme;
        this.rising = !this.rising;
        this.extreme = this.rising ? bar.h : bar.l;
        this.acceleration = 0.02;
      } else {
        if (extreme !== this.extreme)
          this.acceleration = Math.min(0.2, this.acceleration + 0.02);
        this.level = target;
        this.extreme = extreme;
      }
    }
    return this.level;
  }
}

class Studies {
  private readonly period: number;
  private readonly rows: Bar[] = [];
  private readonly stoch: number[] = [];
  private readonly rsis: number[] = [];
  private sar = new Parabolic();
  private obv = 0;
  private adl = 0;
  private k = 50;
  private d = 50;
  private ema5 = new Average(5);
  private ema10 = new Average(10);
  private ema: Average;
  private ema20 = new Average(20);
  private fast = new Average(12);
  private slow = new Average(26);
  private signal = new Average(9);
  private atr = new Average(14, true);
  private gain = new Average(14, true);
  private loss = new Average(14, true);
  private up = new Average(14, true);
  private down = new Average(14, true);
  private adx = new Average(14, true);

  constructor(period: number) {
    this.period = period;
    this.ema = new Average(period);
  }

  add(bar: Bar): StudyPoint {
    const rows = this.rows,
      n = this.period,
      c = bar.c;
    fifo(rows, bar, Math.max(n + 1, 30));
    const p: StudyPoint = {
      ts: bar.ts,
      volume: bar.vol,
      ema5: this.ema5.add(c),
      ema10: this.ema10.add(c),
      ema20: null,
      rsi14: null,
      atr14: null,
      rvol20: null,
      sma20: null,
      macd: null,
      macd_signal: null,
      boll_upper: null,
      boll_lower: null,
      vwap20: null,
      adx14: null,
    };
    const prev = rows.at(-2);
    if (rows.length >= 5) p.vol_ma5 = mean(rows.slice(-5).map(volume));
    if (rows.length >= 10) p.vol_ma10 = mean(rows.slice(-10).map(volume));
    if (prev) {
      p.sar = this.sar.add(rows);
      this.obv += Math.sign(c - prev.c) * bar.vol;
    }
    if (bar.h !== bar.l)
      this.adl += ((2 * c - bar.l - bar.h) / (bar.h - bar.l)) * bar.vol;
    p.obv = this.obv;
    p.adl = this.adl;
    if (rows.length >= 9) {
      const nine = rows.slice(-9);
      const h = Math.max(...nine.map(high)),
        l = Math.min(...nine.map(low));
      const rsv = h > l ? (100 * (c - l)) / (h - l) : 50;
      this.k = (2 * this.k + rsv) / 3;
      this.d = (2 * this.d + this.k) / 3;
      p.kdj_k = this.k;
      p.kdj_d = this.d;
      p.kdj_j = 3 * this.k - 2 * this.d;
    }
    if (rows.length >= 24)
      p.bbi = mean(
        [3, 6, 12, 24].map((v) => mean(rows.slice(-v).map(closing))),
      );
    if (rows.length >= 15) {
      let moneyIn = 0,
        moneyOut = 0;
      let a = typical(rows.at(-15)!);
      for (const r of rows.slice(-14)) {
        const b = typical(r);
        if (b > a) moneyIn += b * r.vol;
        if (b < a) moneyOut += b * r.vol;
        a = b;
      }
      if (moneyIn + moneyOut) p.mfi = (100 * moneyIn) / (moneyIn + moneyOut);
      p.mom = c - rows.at(-15)!.c;
    }
    const ema = this.ema.add(c),
      ema20 = this.ema20.add(c),
      fast = this.fast.add(c),
      slow = this.slow.add(c);
    if (slow !== null && fast !== null) {
      const difference = fast - slow,
        signal = this.signal.add(difference);
      p.macd = difference;
      p.macd_signal = signal;
      if (signal !== null) p.macd_hist = difference - signal;
    }
    if (ema !== null) {
      const group = rows.slice(-n);
      p.custom_ema = ema;
      p.custom_sma = mean(group.map(closing));
      p.custom_wma =
        group.reduce((sum, bar, i) => sum + (i + 1) * bar.c, 0) /
        ((n * (n + 1)) / 2);
      p.dc_high = Math.max(...group.map(high));
      p.dc_low = Math.min(...group.map(low));
    }
    const past = rows.at(-n - 1);
    if (past?.c) p.roc = 100 * (c / past.c - 1);
    if (rows.length >= 14) {
      const group = rows.slice(-14);
      const h = Math.max(...group.map(high)),
        l = Math.min(...group.map(low));
      if (h > l) {
        p.wr = (-100 * (h - c)) / (h - l);
        p.stoch_k = (100 * (c - l)) / (h - l);
        fifo(this.stoch, p.stoch_k, 3);
        if (this.stoch.length === 3) p.stoch_d = mean(this.stoch);
      } else this.stoch.length = 0;
    }
    if (rows.length >= 20) {
      const group = rows.slice(-20),
        avg = mean(group.map(closing));
      const sd = Math.sqrt(mean(group.map((b) => (b.c - avg) ** 2)));
      const amount = group.reduce((sum, b) => sum + b.vol, 0),
        prices = group.map(typical);
      const mid = mean(prices),
        deviation = mean(prices.map((price) => Math.abs(price - mid)));
      p.sma20 = avg;
      p.boll_upper = avg + 2 * sd;
      p.boll_lower = avg - 2 * sd;
      if (avg) {
        p.bias = 100 * (c / avg - 1);
        p.bbw = (400 * sd) / avg;
        p.env_high = avg * 1.025;
        p.env_low = avg * 0.975;
      }
      if (sd) p.percent_b = (c - avg + 2 * sd) / (4 * sd);
      if (amount)
        p.vwap20 =
          prices.reduce((sum, v, i) => sum + v * group[i].vol, 0) / amount;
      if (deviation) p.cci20 = (prices[19] - mid) / (0.015 * deviation);
    }
    if (prev) this.movement(p, bar, prev, ema20);
    return p;
  }

  private movement(p: StudyPoint, bar: Bar, prev: Bar, ema20: number | null) {
    const change = bar.c - prev.c;
    const gain = this.gain.add(Math.max(0, change));
    const loss = this.loss.add(Math.max(0, -change));
    let rsi: number | null = null;
    if (gain !== null && loss !== null) {
      rsi = gain + loss ? (100 * gain) / (gain + loss) : 50;
      fifo(this.rsis, rsi, 14);
      if (this.rsis.length === 14) {
        const bottom = Math.min(...this.rsis),
          top = Math.max(...this.rsis);
        if (top > bottom) p.stoch_rsi = (100 * (rsi - bottom)) / (top - bottom);
      }
    }
    const atr = this.atr.add(Math.max(bar.h, prev.c) - Math.min(bar.l, prev.c));
    const up = bar.h - prev.h,
      down = prev.l - bar.l;
    const positive = this.up.add(up > Math.max(down, 0) ? up : 0);
    const negative = this.down.add(down > Math.max(up, 0) ? down : 0);
    if (positive !== null && negative !== null) {
      if (atr) {
        p.di_plus = (100 * positive) / atr;
        p.di_minus = (100 * negative) / atr;
      }
      const total = positive + negative;
      p.adx14 = this.adx.add(
        total ? (100 * Math.abs(positive - negative)) / total : 0,
      );
    }
    if (this.rows.length >= 21 && atr !== null && ema20 !== null) {
      const prior = mean(this.rows.slice(-21, -1).map(volume));
      p.ema20 = ema20;
      p.rsi14 = rsi;
      p.atr14 = atr;
      p.rvol20 = prior ? bar.vol / prior : null;
      p.kc_high = ema20 + 2 * atr;
      p.kc_low = ema20 - 2 * atr;
    }
  }
}

function unchanged(a: Bar, b: Bar) {
  return (
    a === b ||
    (a.ts === b.ts &&
      a.closed === b.closed &&
      (!a.closed ||
        (a.c === b.c && a.h === b.h && a.l === b.l && a.vol === b.vol)))
  );
}

// The trailing open bar never enters the accumulators. Appending a close
// therefore costs one step, even when thousands of candles are visible.
// Changes to an earlier input (e.g. a repair or prepend) invalidate the
// recursive smoothers. A missing or unclosed bar starts a fresh run.
export class ClosedStudies {
  private readonly span: number;
  private readonly period: number;
  private rows: readonly Bar[] = [];
  private series: StudyPoint[] = [];
  private state: Studies | null = null;
  private stable = 0;

  constructor(span: number, period: number) {
    this.span = span;
    this.period = period;
  }

  read(rows: readonly Bar[], budget = Infinity) {
    if (budget !== Infinity && (!Number.isSafeInteger(budget) || budget < 1))
      throw new RangeError("Invalid batch size");
    if (rows === this.rows) return this.series;
    const previous = this.rows;
    let size = rows.length;
    let stable = size && !rows[size - 1].closed ? size - 1 : size;
    let keep = this.stable;
    if (keep > stable) keep = 0;
    for (let i = 0; i < keep; i++) {
      if (!unchanged(rows[i], previous[i])) {
        keep = 0;
        break;
      }
    }
    if (stable > keep + budget) {
      // Return a prefix so the caller can yield to the browser between batches.
      size = stable = keep + budget;
      rows = rows.slice(0, size);
    }
    this.rows = rows;
    if (
      keep === stable &&
      previous.length === size &&
      this.stable === stable &&
      (stable === size || rows[stable].ts === previous[stable].ts)
    )
      return this.series;

    let state = keep ? this.state : null;
    const points = this.series.slice(0, keep);
    for (let i = keep; i < stable; i++) {
      const bar = rows[i];
      if (!bar.closed) {
        state = null;
        points.push({ ts: bar.ts });
        continue;
      }
      if (!state || i === 0 || rows[i - 1].ts + this.span !== bar.ts)
        state = new Studies(this.period);
      points.push(state.add(bar));
    }
    if (stable < size) points.push({ ts: rows[stable].ts });
    this.stable = stable;
    this.series = points;
    this.state = state;
    return points;
  }
}
