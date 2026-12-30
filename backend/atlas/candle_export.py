"""Render the most recent Binance contract candles as a Telegram-sized PNG."""

from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

import httpx
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator

from .binance import kline
from .market import MINUTE, normalize, now
from .store import bars as minute_bars
from .worker import REST

BEIJING = ZoneInfo("Asia/Shanghai")
FRAMES = {"5m": 300_000, "15m": 900_000}


class CandlesUnavailable(ValueError):
    pass


def render(db, symbol, frame):
    if frame == "1m":
        minutes = minute_bars(db, symbol, 60)
        if not minutes or not 0 <= now() - minutes[-1]["ts"] < 2 * MINUTE:
            raise CandlesUnavailable()
        rows = [{"ts": bar["ts"], "payload": bar} for bar in minutes]
        return draw(symbol, frame, MINUTE, rows)

    step = FRAMES[frame]
    rows = db.execute(
        """SELECT ts,payload FROM interval_bars WHERE symbol=%s AND frame=%s
                      ORDER BY ts DESC LIMIT 60""",
        (symbol, frame),
    ).fetchall()[::-1]
    if not rows or not 0 <= now() - rows[-1]["ts"] < step:
        # The upstream can start the next candle before the local thirty-second refresh.
        try:
            response = httpx.get(
                REST + "klines",
                params={"symbol": symbol, "interval": frame, "limit": 60},
                timeout=6,
            )
            body = response.raise_for_status().json()
            if isinstance(body, list):
                bars = dict(normalize("candle1m", kline(raw, now())) for raw in body)
                if bars and (not rows or max(bars) >= rows[-1]["ts"]):
                    rows = [{"ts": ts, "payload": bars[ts]} for ts in sorted(bars)]
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            pass
    if not rows or not 0 <= now() - rows[-1]["ts"] <= step + 90_000:
        raise CandlesUnavailable()
    return draw(symbol, frame, step, rows)


def draw(symbol, frame, step, rows):
    last = rows[-1]["payload"]
    bg, grid, fg = "#14181e", "#343b45", "#d5dbe4"
    fig = Figure(figsize=(9.6, 5.25), dpi=125, facecolor=bg)
    FigureCanvasAgg(fig)
    top, volume = fig.subplots(2, 1, sharex=True, gridspec_kw={"height_ratios": [4, 1]})
    fig.subplots_adjust(left=0.07, right=0.89, top=0.83, bottom=0.13, hspace=0.08)
    for ax in (top, volume):
        ax.set_facecolor(bg)
        ax.grid(axis="y", color=grid, linewidth=0.5)
        ax.set_axisbelow(True)
        ax.tick_params(colors=fg, labelsize=9, length=0, pad=5)
        ax.yaxis.tick_right()
        ax.yaxis.set_major_locator(MaxNLocator(5 if ax is top else 2))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y:,.8g}"))
        for spine in ax.spines.values():
            spine.set_visible(False)
    xs = [(r["ts"] - rows[0]["ts"]) / step for r in rows]
    for x, row in zip(xs, rows, strict=True):
        bar = row["payload"]
        color = "#35b78b" if bar["c"] >= bar["o"] else "#ed6279"
        top.vlines(x, bar["l"], bar["h"], color=color, lw=1)
        if bar["o"] == bar["c"]:
            top.hlines(bar["c"], x - 0.32, x + 0.32, color=color, lw=1.2)
        else:
            top.bar(
                x,
                abs(bar["o"] - bar["c"]),
                bottom=min(bar["o"], bar["c"]),
                width=0.65,
                color=color,
            )
        volume.bar(x, bar["vol"], width=0.65, color=color, alpha=0.8)
    top.axhline(last["c"], color="#8e9aaa", ls=":", lw=0.8)
    top.set_xlim(-1, xs[-1] + 1)
    positions = sorted({round(i * (len(rows) - 1) / 4) for i in range(5)})
    volume.set_xticks(
        [xs[i] for i in positions],
        [
            datetime.fromtimestamp(rows[i]["ts"] / 1000, BEIJING).strftime(
                "%m/%d %H:%M"
            )
            for i in positions
        ],
    )
    fig.text(
        0.07, 0.93, f"{symbol}   /   {frame}", color=fg, fontsize=17, weight="bold"
    )
    fig.text(
        0.07,
        0.87,
        "   ".join(f"{k.upper()} {last[k]:,.8g}" for k in ("o", "h", "l", "c")),
        color=fg,
        fontsize=10,
    )
    fig.text(
        0.07,
        0.035,
        "Binance   /   Base volume   /   Beijing time (UTC+8)",
        color="#a5b0bd",
        fontsize=9,
    )
    buf = BytesIO()
    fig.savefig(buf, format="png", facecolor=bg)
    status = "已收盘" if last["closed"] else "形成中"
    start = datetime.fromtimestamp(rows[-1]["ts"] / 1000, BEIJING).strftime(
        "%m-%d %H:%M"
    )
    caption = f"{symbol} · {frame[:-1]} 分钟 K 线 · 最近 {len(rows)} 根\n最新 K 线 {start} 北京时间 · {status} · 收盘/最新价 {last['c']:.8g} USDT"
    return buf.getvalue(), caption
