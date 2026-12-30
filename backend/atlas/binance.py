"""Shared USDⓈ-M wire formats. Only pass credentials to fixed Binance hosts."""

import hashlib
import hmac
from urllib.parse import urlencode

from .market import now

FUTURES = "https://fapi.binance.com"
MARKET = "wss://fstream.binance.com/market"
PUBLIC = "wss://fstream.binance.com/public"
PERMISSIONS = "/sapi/v1/account/apiRestrictions"
IDENTITY = "/api/v3/account"
ACCOUNT = "/fapi/v3/account"
POSITIONS = "/fapi/v3/positionRisk"
CONFIGS = "/fapi/v1/symbolConfig"
ALGOS = "/fapi/v1/openAlgoOrders"
INFO = "/fapi/v1/exchangeInfo"


def signed(key, secret, path, params, deadline=None):
    host = "https://api.binance.com" if path in (PERMISSIONS, IDENTITY) else FUTURES
    stamp = now()
    window = min(5000, deadline - stamp) if deadline is not None else 5000
    if window <= 0:
        raise ValueError("expired")
    data = urlencode(dict(params, recvWindow=window, timestamp=stamp))
    signature = hmac.new(secret.encode(), data.encode(), hashlib.sha256).hexdigest()
    return f"{host}{path}?{data}&signature={signature}", {"X-MBX-APIKEY": key}


def permission(row, trade=False):
    if (
        row.get("enableReading") is not True
        or row.get("enableFutures") is not trade
        or row.get("enableWithdrawals") is not False
        or (trade and row.get("ipRestrict") is not True)
    ):
        return False
    return not any(
        value is not False
        for name, value in row.items()
        if name.startswith(("enable", "permits"))
        and name not in {"enableReading", "enableFixReadOnly", "enableFutures"}
    )


def identity(row):
    uid = str(row["uid"])
    if not uid.isdigit() or int(uid) <= 0:
        raise ValueError("missing identity")
    return "binance-usdm:" + uid


def contract(info, symbol, market=False):
    (row,) = [x for x in info["symbols"] if x["symbol"] == symbol]
    if not (
        row["status"] == "TRADING"
        and row["contractType"] in ("PERPETUAL", "TRADIFI_PERPETUAL")
        and row["quoteAsset"] == row["marginAsset"] == "USDT"
        and row["baseAsset"] + "USDT" == symbol
    ):
        raise ValueError("unavailable contract")
    filters = {f["filterType"]: f for f in row["filters"]}
    size = filters["MARKET_LOT_SIZE" if market else "LOT_SIZE"]
    price = filters["PRICE_FILTER"]
    return dict(
        instId=symbol,
        instType="SWAP",
        ctType="linear",
        settleCcy="USDT",
        state="live",
        ctVal="1",
        ctValCcy=row["baseAsset"],
        lotSz=size["stepSize"],
        tickSz=price["tickSize"],
        minSz=size["minQty"],
        maxSz=size["maxQty"],
        minPrice=price["minPrice"],
        maxPrice=price["maxPrice"],
        minimum=filters["MIN_NOTIONAL"]["notional"],
    )


def kline(row, clock):
    return [*row[:6], "0", row[7], "1" if int(row[6]) < clock else "0"]


def trade(row):
    return dict(
        instId=row["s"],
        tradeId=str(row["a"]),
        px=row["p"],
        sz=row["q"],
        ts=row["T"],
        side="sell" if row["m"] else "buy",
    )
