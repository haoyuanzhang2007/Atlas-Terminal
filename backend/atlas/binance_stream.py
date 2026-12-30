"""Normalize futures streams for the durable market consumer."""

from decimal import Decimal


def frames(symbol, row):
    if row["s"] != symbol:
        raise ValueError("symbol mismatch")
    kind = row["e"]
    base = dict(instId=symbol, ts=row["E"])
    if kind == "24hrTicker":
        yield (
            "tickers",
            [
                dict(
                    base,
                    last=row["c"],
                    open24h=row["o"],
                    vol24h=row["v"],
                    volCcy24h=row["q"],
                    high24h=row["h"],
                    low24h=row["l"],
                )
            ],
        )
    elif kind == "markPriceUpdate":
        yield "mark-price", [dict(base, markPx=row["p"])]
        if row.get("r") not in (None, ""):
            yield (
                "funding-rate",
                [dict(base, fundingRate=row["r"], fundingTime=row["T"])],
            )
    elif kind == "kline":
        k = row["k"]
        if k["i"] != "1m" or k["s"] != symbol:
            raise ValueError("wrong bar")
        yield (
            "candle1m",
            [
                [
                    k["t"],
                    k["o"],
                    k["h"],
                    k["l"],
                    k["c"],
                    k["v"],
                    "0",
                    k["q"],
                    "1" if k["x"] else "0",
                ]
            ],
        )


class Seconds:
    """Only close observed trade buckets. Discard the partial first second and gaps."""

    def __init__(self):
        self.bar = self.last = None
        self.partial = True

    def add(self, trade):
        ts = int(trade["T"]) // 1000 * 1000
        ident = int(trade["a"])
        price, qty = Decimal(trade["p"]), Decimal(trade["q"])
        bar = self.bar
        if self.last is not None and (ident <= self.last or ts < bar[0]):
            return []
        if self.last is not None and ident != self.last + 1:
            self.partial = True
            bar = None
        self.last = ident
        result = []
        if bar is None or ts != bar[0]:
            if bar is not None:
                if not self.partial:
                    result.append(self.row(True))
                self.partial = False
            self.bar = [ts, price, price, price, price, qty]
        else:
            bar[2] = max(bar[2], price)
            bar[3] = min(bar[3], price)
            bar[4] = price
            bar[5] += qty
        if not self.partial:
            result.append(self.row(False))
        return result

    def row(self, closed):
        return [self.bar[0], *map(str, self.bar[1:]), "0", "0", "1" if closed else "0"]
