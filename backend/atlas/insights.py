"""Small public evidence views. Never request an account or accept arbitrary paths."""

from math import isfinite

from .market import INSTRUMENTS, LIMIT_MS


def number(value):
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if isfinite(v) else None


def breadth(data, featured, limit):
    moves = []
    missing = []
    for row in data["合约行情"]:
        symbol = row["symbol"]
        if symbol not in INSTRUMENTS or (
            featured and not INSTRUMENTS[symbol]["featured"]
        ):
            continue
        last, start = number(row.get("最新价")), number(row.get("过去24小时开盘价"))
        if not row.get("报价及时") or not last or not start or min(start, last) <= 0:
            missing.append(symbol)
            continue
        moves.append(
            {"symbol": symbol, "change_pct": round((last / start - 1) * 100, 6)}
        )
    moves.sort(key=lambda r: r["change_pct"], reverse=True)
    ups = [m for m in moves if m["change_pct"] > 0]
    downs = [m for m in reversed(moves) if m["change_pct"] < 0]
    return dict(
        asof=data["北京时间"],
        window="24h",
        eligible=len(moves),
        excluded=missing,
        rising=len(ups),
        falling=len(downs),
        flat=len(moves) - len(ups) - len(downs),
        gainers=ups[:limit],
        losers=downs[:limit],
    )


def peers(data, symbol, limit):
    def relevant(move):
        return (
            not symbol
            or move["symbol"] == symbol
            or any(i["symbol"] == symbol for i in move["peers"])
        )

    return {
        **data,
        "pairs": [p for p in data["pairs"] if not symbol or symbol in (p["a"], p["b"])][
            :limit
        ],
        "alerts": [m for m in data["alerts"] if relevant(m)][:limit],
    }


def evidence(data):
    at = data.get("at_ms")
    checks = {}
    channels = data.get("行情")
    if not isinstance(channels, dict):
        channels = {}
    for name in ("tickers", "funding-rate", "open-interest", "mark-price", "book"):
        ts = (data.get("盘口", {}) if name == "book" else channels.get(name, {})).get(
            "ts"
        )
        age = at - ts if at and ts else None
        limit = 5000 if name == "book" else LIMIT_MS[name]
        checks[name] = dict(
            age_ms=age, limit_ms=limit, fresh=age is not None and 0 <= age <= limit
        )
    return dict(
        symbol=data.get("symbol"),
        asof_ms=at,
        channels=checks,
        news_count=len(data.get("关联消息", [])),
    )


def book_pressure(data):
    stats = evidence(data)
    result = {
        "symbol": stats["symbol"],
        "asof_ms": stats["asof_ms"],
        "book": stats["channels"]["book"],
    }
    if not result["book"]["fresh"]:
        return dict(**result, state="stale")
    try:
        book = data["盘口"]
        asks, bids = book["asks"][:5], book["bids"][:5]
        if not asks or len(asks) != len(bids):
            raise ValueError
        for price, size in asks + bids:
            if not (number(price) > 0 and number(size) > 0):
                raise ValueError
        ask, bid = float(asks[0][0]), float(bids[0][0])
        if ask <= bid:
            raise ValueError
        a, b = (sum(float(row[1]) for row in side) for side in (asks, bids))
    except (KeyError, ValueError, IndexError, TypeError):
        return dict(**result, state="insufficient")
    return dict(
        **result,
        state="ok",
        levels=len(asks),
        spread_bp=20000 * (ask - bid) / (ask + bid),
        bid_contracts=b,
        ask_contracts=a,
        imbalance=(b - a) / (b + a),
    )
