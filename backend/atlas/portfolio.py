"""In-memory USDT swap results for one verified Binance read-only account binding."""

import asyncio
import calendar
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, DecimalException, localcontext
from typing import Literal

import httpx

BILLS = "/fapi/v1/income"
Period = Literal["1", "7", "30", "90"]
DAY = 86_400_000
PAGE = 1000
MAX_PAGES = 50
POINT_BUCKETS = 480
REFRESH = 60
OVERLAP = 600_000
ZERO = Decimal(0)


def decimal(value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("invalid amount")
    number = Decimal(value)
    if not number.is_finite() or not -36 <= number.as_tuple().exponent <= 24:
        raise ValueError("invalid amount")
    return number


def amount(value):
    return format(value.normalize(), "f") if value else "0"


def unrealized(account):
    """Current USDT-settled SWAP exposure only. A verified flat book has zero UPL."""
    if not account:
        return None
    try:
        with localcontext() as ctx:
            ctx.prec = 100
            total = ZERO
            for row in account["positions"]:
                if not row.get("ccy"):
                    return None
                if row["ccy"] == "USDT":
                    total += decimal(row["upl"])
            return amount(total)
    except (DecimalException, KeyError, TypeError, ValueError):
        return None


@dataclass(frozen=True, slots=True)
class Bill:
    ts: int
    kind: str
    pnl: Decimal
    fee: Decimal = ZERO


@dataclass(frozen=True, slots=True)
class Window:
    since: int
    asof: int
    rows: tuple[Bill, ...]


def normalize(row, ts):
    """Never count settlement cash movements or margin transfers as trading P&L."""
    if row["asset"] != "USDT":
        return None
    kind = row["incomeType"]
    value = decimal(row["income"])
    if kind == "TRANSFER":
        return Bill(ts, "transfer", value)
    if not row["symbol"].endswith("USDT"):
        return None
    if kind == "REALIZED_PNL":
        return Bill(ts, "trade", value)
    if kind in ("COMMISSION", "COMMISSION_REBATE", "INSURANCE_CLEAR"):
        return Bill(ts, "trade", ZERO, value)
    if kind == "FUNDING_FEE":
        return Bill(ts, "funding", value)
    return None


def earliest(end):
    # Binance permits three calendar months, occasionally shorter than 90 days.
    dt = datetime.fromtimestamp(end / 1000, UTC)
    month = (dt.month - 4) % 12 + 1
    year = dt.year - (dt.month <= 3)
    start = dt.replace(
        year=year, month=month, day=min(dt.day, calendar.monthrange(year, month)[1])
    )
    return max(end - 90 * DAY, int(start.timestamp() * 1000) + 60_000)


async def fetch(reader, end, previous=None):
    """Stable inclusive window with Binance page numbers and type-scoped transaction IDs."""
    start = earliest(end)
    if previous and previous.asof >= end:
        raise ValueError("non-monotone clock")
    after = max(start, previous.asof - OVERLAP) if previous else start
    seen = {}
    rows = []
    for page in range(1, MAX_PAGES + 1):
        if page > 1:
            await asyncio.sleep(0.9)
        batch = await reader(
            BILLS, dict(startTime=after, endTime=end, limit=PAGE, page=page)
        )
        if not isinstance(batch, list) or len(batch) > PAGE:
            raise ValueError("invalid income page")
        count = len(seen)
        for raw in batch:
            key = (raw["incomeType"], str(raw["tranId"]))
            ts = int(raw["time"])
            if not key[1].isdigit() or not after <= ts <= end:
                raise ValueError("invalid income time or id")
            bill = normalize(raw, ts)
            if key in seen:
                if seen[key] != (ts, bill):
                    raise ValueError("inconsistent income")
                continue
            seen[key] = (ts, bill)
            if bill:
                rows.append(bill)
        if len(batch) < PAGE:
            break
        if count == len(seen):
            raise ValueError("stuck page cursor")
    else:
        raise ValueError("incomplete income history")
    rows.sort(key=lambda r: r.ts)
    if previous:
        start = max(start, min(previous.since, after))
        rows = [r for r in previous.rows if start < r.ts <= after] + [
            r for r in rows if r.ts > after
        ]
    if len(rows) > MAX_PAGES * PAGE:
        start = max(start, rows[-MAX_PAGES * PAGE - 1].ts)
    return Window(start, end, tuple(r for r in rows if r.ts > start))


def blank(days, state, detail):
    return {
        "days": days,
        "state": state,
        "detail": detail,
        "since": None,
        "asof": None,
        "net": None,
        "realized": None,
        "fees": None,
        "funding": None,
        "transfer_in": None,
        "transfer_out": None,
        "count": 0,
        "points": [],
    }


def summarize(data, days):
    goal = data.asof - days * DAY
    since = max(data.since, goal)
    out = blank(days, "empty", "所选区间暂无 USDT 永续成交或资金费账单")
    out.update(since=since, asof=data.asof)
    with localcontext() as ctx:
        ctx.prec = 100
        realized = fees = funding = incoming = outgoing = ZERO
        count = 0
        transfers = False
        points = {}
        for r in data.rows:
            if not since < r.ts <= data.asof:
                continue
            if r.kind == "transfer":
                transfers = True
                incoming += max(ZERO, r.pnl)
                outgoing += max(ZERO, -r.pnl)
                continue
            if r.kind == "trade":
                realized += r.pnl
                fees += r.fee
            elif r.kind == "funding":
                funding += r.pnl
            count += 1
            points[r.ts] = realized + fees + funding
        if transfers:
            out.update(transfer_in=amount(incoming), transfer_out=amount(outgoing))
        if count:
            net = amount(realized + fees + funding)
            curve = [{"ts": since, "net": "0"}]
            records = points.items()
            if len(points) > POINT_BUCKETS:
                # Preserve actual bill times. Never interpolate intermediate P&L.
                buckets = {}
                for ts, value in records:
                    bucket = (ts - since - 1) * POINT_BUCKETS // (data.asof - since)
                    buckets[bucket] = (ts, value)
                records = buckets.values()
            curve.extend({"ts": ts, "net": amount(n)} for ts, n in records)
            if curve[-1]["ts"] < data.asof:
                curve.append({"ts": data.asof, "net": net})
            out.update(
                state="ready",
                detail="USDT 永续已实现盈亏，含手续费与资金费",
                net=net,
                realized=amount(realized),
                fees=amount(fees),
                funding=amount(funding),
                count=count,
                points=curve,
            )
    if since > goal:
        out.update(
            state="partial", detail="受交易所历史范围或分页上限限制，仅统计标示时段"
        )
    return out


class Performance:
    """One active reader per binding, irrespective of tabs and chosen windows."""

    def __init__(self):
        self.task = None
        self.window = None
        self.reports = {}
        self.retry = self.full_due = 0
        self.failed = False

    def cancel(self):
        if (
            self.task
            and not self.task.done()
            and self.task is not asyncio.current_task()
        ):
            self.task.cancel()

    async def _refresh(self, reader):
        full = time.monotonic() >= self.full_due
        try:
            async with asyncio.timeout(60):
                result = await fetch(
                    reader,
                    time.time_ns() // 1_000_000,
                    None if full else self.window,
                )
            self.window = result
            self.reports = {}
            self.failed = False
            if full:
                self.full_due = time.monotonic() + 3600
        except (
            ArithmeticError,
            AttributeError,
            LookupError,
            OSError,
            TypeError,
            ValueError,
            httpx.HTTPError,
        ):
            # Access denials already revoke the monitor binding in the signed reader.
            # Ordinary failures retain a stale report and never expose a response.
            self.failed = True
        finally:
            self.retry = time.monotonic() + REFRESH

    def view(self, days, reader):
        if (
            reader
            and (self.task is None or self.task.done())
            and time.monotonic() >= self.retry
        ):
            self.task = asyncio.create_task(self._refresh(reader))
        if not self.window:
            if not reader or self.failed:
                return blank(days, "unavailable", "只读账单暂不可用，请检查账户连接")
            return blank(days, "loading", "正在读取 Binance 的 USDT 账单")
        if days not in self.reports:
            self.reports[days] = summarize(self.window, days)
        report = self.reports[days]
        age = time.time_ns() // 1_000_000 - self.window.asof
        if self.failed or not reader or not 0 <= age <= 2 * REFRESH * 1000:
            return {
                **report,
                "state": "stale",
                "detail": "账单待刷新，仅显示上次统计。" + report["detail"],
            }
        return report
