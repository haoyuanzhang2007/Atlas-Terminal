"""Public market evidence. Nothing here can send orders or notifications."""

import hashlib
import math
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from decimal import Decimal
from statistics import median
from urllib.parse import urlsplit

from .market import MINUTE, SYMBOLS

COINS = {s.removesuffix("USDT"): s for s in SYMBOLS}
CRYPTO = tuple(COINS)
WALLET = re.compile("0x[0-9a-fA-F]{40}")
LABELS = {
    "activity": "持仓与量能",
    "binance": "Binance 强平",
    "bybit": "Bybit 强平",
    "whale": "Hyperliquid",
    "tree": "Tree News",
    "binancenews": "Binance 公告",
    "bybitnews": "Bybit 公告",
}
FLOORS = {}


@dataclass(frozen=True)
class Event:
    kind: str
    feed: str
    key: str
    ts: int
    title: str
    detail: str
    url: str | None = None
    symbol: str = "MACRO"
    author: str = ""
    cooldown: int = 0

    @property
    def ident(self):
        if self.feed == "eq":
            return self.key
        token = hashlib.sha256(self.key.encode()).hexdigest()[:32]
        return f"move:{self.kind}:{self.feed}:{token}"


def number(v):
    n = float(v)
    if not math.isfinite(n) or n <= 0:
        raise ValueError("invalid market observation")
    return n


def clean(s):
    return " ".join((s or "").replace("\0", "").split())[:5000]


def link(value):
    if (
        isinstance(value, str)
        and len(value) <= 2000
        and value.startswith("https://")
        and not re.search(r"[\s\\\x00-\x1f]", value)
    ):
        p = urlsplit(value)
        if p.hostname and not p.username and not p.password:
            return value
    return None


def story(feed, item):
    url = link(item.get("url")) or (link(item.get("link")) if feed == "tree" else None)
    title = clean(item.get("title"))
    if not title:
        raise ValueError("empty headline")
    if feed == "tree":
        source = clean(item.get("source") or item.get("sourceName"))[:52]
        body = clean(item.get("body"))
        if body and body not in title:
            title = (title + " " + body)[:5500]
        return Event(
            "wire",
            feed,
            str(item["_id"]),
            int(item["time"]),
            title,
            f"Tree News 转述，原始渠道 {source}。社交平台言论只代表发言人观点。",
            url,
            author=f"Tree · {source}" if source else "Tree News",
        )
    if not url:
        raise ValueError("invalid notice link")
    if feed == "binancenews":
        ts = int(item["releaseDate"])
        note = clean(item.get("category"))
    else:
        ts = int(item["publishTime"])
        note = clean(item.get("description"))
    return Event("notice", feed, url, ts, title, note, url)


def activity(symbol, stamp, rows, oi, multiplier):
    """Use completed bars only. OI is contracts, independent of price change."""
    coin = symbol.removesuffix("USDT")
    cutoff = stamp // MINUTE * MINUTE
    hits = []
    evidence = []
    if (
        len(rows) == 31
        and rows[0]["ts"] == cutoff - MINUTE
        and rows[-1]["ts"] == cutoff - 31 * MINUTE
    ):
        bar = rows[0]
        prev = [x["vol"] for x in rows[1:]]
        base = median(prev)
        value = bar["vol"] * multiplier * bar["c"]
        if (
            base > 0
            and bar["vol"] >= max(4 * base, 1.25 * sorted(prev)[-2])
            and value >= FLOORS.get(coin, 50_000)
        ):
            hits.append(f"1 分钟放量 {bar['vol'] / base:.1f} 倍")
            evidence.append(
                f"已收线成交额估算 {value:,.0f} USDT，前 30 分钟成交量中位数 {base:,.2f} 基础单位，本分钟 {bar['vol']:,.2f} 基础单位，涨跌 {(bar['c'] / bar['o'] - 1):+.2%}。"
            )
    if (
        len(oi) >= 2
        and oi[0]["bucket"] == cutoff - MINUTE
        and oi[-1]["bucket"] == cutoff - 6 * MINUTE
    ):
        new, old = oi[0], oi[-1]
        if (old["qty"] or 0) > 0 and (new["qty"] or 0) > 0:
            change = new["qty"] / old["qty"] - 1
            usd = new["usd"]
            basis = "按最新持仓价值折算"
            if not usd and rows and rows[0]["ts"] == new["bucket"]:
                usd = new["qty"] * multiplier * rows[0]["c"]
                basis = "按同一分钟收盘价估算"
            value = abs(change / (1 + change)) * (usd or 0)
            if abs(change) >= 0.012 and value >= FLOORS.get(coin, 50_000):
                hits.append(f"5 分钟持仓 {change:+.2%}")
                evidence.append(
                    f"未平仓量由 {old['qty']:,.1f} 基础单位变为 {new['qty']:,.1f} 基础单位。{basis}，变化约 {value:,.0f} 美元，无法据此判断净多空。"
                )
    if hits:
        return Event(
            "activity",
            "activity",
            f"{symbol}:{cutoff}",
            cutoff,
            f"{coin} · " + "，".join(hits),
            " ".join(evidence),
            symbol=symbol,
            author="Binance 永续",
            cooldown=10 * MINUTE,
        )


def liquidations(feed, msg, units):
    if feed == "binance":
        order = msg["o"]
        if order["s"] in units and float(order["z"]) > 0:
            yield (
                order["s"],
                {"SELL": "long", "BUY": "short"}[order["S"]],
                int(order["T"]),
                number(order["z"]) * number(order["ap"]),
            )
    else:
        for d in msg["data"]:
            if not d["s"].endswith("USDT"):
                continue
            symbol = COINS.get(d["s"][:-4])
            if symbol:
                yield (
                    symbol,
                    {"Buy": "long", "Sell": "short"}[d["S"]],
                    int(d["T"]),
                    number(d["v"]) * number(d["p"]),
                )


class Bursts:
    def __init__(self):
        self.history = defaultdict(deque)
        self.last = {}
        self.seen = {}
        self.pruned = 0

    def add(self, feed, symbol, pos, ts, usd, stamp, floor):
        if not max(floor, stamp - MINUTE) <= ts <= stamp + 5000:
            return
        key = (feed, symbol, pos)
        if stamp - self.pruned > MINUTE:
            self.seen = {k: t for k, t in self.seen.items() if t >= stamp - MINUTE}
            self.pruned = stamp
        fingerprint = (*key, ts, usd)
        if fingerprint in self.seen:
            return
        self.seen[fingerprint] = ts
        q = self.history[key]
        q.append((ts, usd))
        while q and q[0][0] < stamp - MINUTE:
            q.popleft()
        coin = symbol.removesuffix("USDT")
        total = sum(v for t, v in q if t >= stamp - MINUTE)
        if (
            total < max(25_000, FLOORS.get(coin, 50_000) / 2)
            or stamp - self.last.get(key, -MINUTE) < MINUTE
        ):
            return
        self.last[key] = stamp
        side = "多头" if pos == "long" else "空头"
        note = (
            "Binance 按已成交量和平均成交价折算，推送可能不全。"
            if feed == "binance"
            else "Bybit 按破产价格折算。"
        )
        e = Event(
            "liquidation",
            feed,
            f"{symbol}:{pos}:{ts}",
            ts,
            f"{coin} · {side}强平约 {total:,.0f} USDT",
            f"近 60 秒 {len(q)} 条同向强平记录。{note}仅为观察到的名义金额，不代表实际损失或全市场总额。",
            symbol=symbol,
        )
        q.clear()
        return e


def whale(trade, address, fills):
    """Match exchange fill ids, never infer an opening position from buy/sell alone."""
    coin = trade["coin"]
    if not WALLET.fullmatch(address):
        raise ValueError("invalid address")
    fill = next(
        (
            f
            for f in fills
            if f["coin"] == coin
            and f["tid"] == trade["tid"]
            and int(f["time"]) == int(trade["time"])
        ),
        None,
    )
    if fill is None:
        return
    start = Decimal(fill["startPosition"])
    size = Decimal(fill["sz"])
    if not size.is_finite() or size <= 0 or not start.is_finite():
        raise ValueError("invalid size")
    end = start + size * {"B": 1, "A": -1}[fill["side"]]
    if start * end < 0:
        action = "空翻多" if end > 0 else "多翻空"
    elif not start:
        action = "开多" if end > 0 else "开空"
    elif not end:
        action = "平多" if start > 0 else "平空"
    elif abs(end) > abs(start):
        action = "加多" if end > 0 else "加空"
    else:
        action = "减多" if end > 0 else "减空"
    value = number(fill["px"]) * number(size)
    label = address[:6] + "…" + address[-4:]
    return Event(
        "whale",
        "whale",
        f"{address}:{coin}:{trade['tid']}",
        int(fill["time"]),
        f"{coin} · {label} {action}约 {value:,.0f} 美元",
        f"Hyperliquid 公开成交核对。该笔前后净仓 {start:+f} → {end:+f} {coin}，成交价 {fill['px']} 美元。正值为多，负值为空。仅反映该笔成交。",
        "https://app.hyperliquid.xyz/explorer/address/" + address,
        COINS[coin],
    )
