"""Private read-only Binance connector; keep balances in memory and archive normalized position changes."""

import asyncio
import json
import os
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
from decimal import InvalidOperation
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException, Query
from websockets.asyncio.client import connect as socket_connect
from websockets.exceptions import WebSocketException

from . import binance
from .market import SwapSymbol, now
from .portfolio import (
    BILLS,
    DAY,
    Performance,
    Period,
    amount,
    decimal,
    earliest,
    unrealized,
)
from .position_history import PositionHistory, fingerprint

ARCHIVE = Path("/state/positions.sqlite3")
CONFIG = Path("/account/account.json")
PERMISSIONS = binance.PERMISSIONS
BALANCE = binance.ACCOUNT
POSITIONS = binance.POSITIONS
TRADES = "/fapi/v1/userTrades"
DENIED = "只读账户认证或权限失效，请重新核验"


class AccountError(ValueError):
    pass


def access_denied(status, code):
    return (status in (401, 403) and str(code) != "-1021") or str(code) in (
        "-2014",
        "-2015",
        "-1022",
        "-1002",
    )


def check_permission(row):
    if not binance.permission(row):
        raise AccountError("密钥须仅勾选读取权限")


def normalize(account, positions, configs, algos):
    (cash,) = [r for r in account["assets"] if r["asset"] == "USDT"]
    balance = dict(
        ccy="USDT",
        eq=amount(decimal(cash["marginBalance"])),
        availBal=amount(decimal(cash["availableBalance"])),
        frozenBal=amount(decimal(cash["openOrderInitialMargin"])),
    )
    settings = {r["symbol"]: r for r in configs}
    holdings = []
    for r in positions:
        symbol = r["symbol"]
        size = decimal(r["positionAmt"])
        if not size or not symbol.endswith("USDT"):
            continue
        side = "long" if size > 0 else "short"
        leg = r["positionSide"]
        if leg not in ("BOTH", side.upper()):
            raise ValueError("position mismatch")
        mode = settings[symbol]["marginType"].lower()
        if mode not in ("isolated", "cross", "crossed"):
            raise ValueError("margin mode")
        isolated = mode == "isolated"
        pnl = decimal(r["unRealizedProfit"])
        im = decimal(r["positionInitialMargin"])
        margin = decimal(r["isolatedWallet"]) if isolated else im
        triggers = []
        for order in algos:
            if (
                order["symbol"] != symbol
                or order["positionSide"] != leg
                or order["side"] != ("SELL" if size > 0 else "BUY")
                or not (
                    order.get("closePosition") is True
                    or order.get("reduceOnly") is True
                    or leg != "BOTH"
                )
            ):
                continue
            kind = order["orderType"]
            if kind in ("STOP", "STOP_MARKET", "TAKE_PROFIT", "TAKE_PROFIT_MARKET"):
                take = kind.startswith("TAKE_PROFIT")
                triggers.append(
                    dict(
                        tpTriggerPx=order["triggerPrice"] if take else None,
                        slTriggerPx=None if take else order["triggerPrice"],
                    )
                )
        equity = (
            margin + pnl
            if isolated
            else decimal(cash["crossWalletBalance"]) + decimal(cash["crossUnPnl"])
        )
        maintenance = decimal(r["maintMargin"]) if isolated else None
        holdings.append(
            dict(
                posId=symbol + ":" + leg,
                instId=symbol,
                side=side,
                posSide="net" if leg == "BOTH" else side,
                pos=amount(size),
                avgPx=r["entryPrice"],
                markPx=r["markPrice"],
                upl=amount(pnl),
                uplRatio=amount(pnl / im) if im > 0 else None,
                notionalUsd=amount(decimal(r["notional"])),
                bePx=r.get("breakEvenPrice"),
                margin=amount(margin) if isolated else None,
                imr=amount(im),
                mgnRatio=amount(maintenance / equity)
                if maintenance is not None and equity > 0
                else None,
                mgnMode="isolated" if isolated else "cross",
                lever=str(settings[symbol]["leverage"]),
                liqPx=r["liquidationPrice"]
                if decimal(r["liquidationPrice"]) > 0
                else None,
                ccy="USDT",
                uTime=str(r["updateTime"]),
                triggers=triggers,
            )
        )
    return dict(totalEq=balance["eq"], balances=[balance], positions=holdings)


def historical_fill(symbol, r):
    if (
        r["symbol"] != symbol
        or not str(r["id"]).isdigit()
        or r["side"] not in ("BUY", "SELL")
    ):
        raise ValueError("invalid fill")
    return dict(
        instType="SWAP",
        instId=symbol,
        posId=str(r["id"]),
        posSide=r["positionSide"],
        direction=r["side"],
        type="fill",
        ccy="USDT",
        uTime=str(r["time"]),
        cTime=None,
        price=amount(decimal(r["price"])),
        quantity=amount(decimal(r["qty"])),
        realizedPnl=amount(decimal(r["realizedPnl"])),
        fee=amount(-decimal(r["commission"])),
        feeCurrency=r["commissionAsset"],
    )


class AccountMonitor:
    def __init__(self, history_path=ARCHIVE):
        self.history_path = history_path
        self.reset()

    def reset(self):
        if hasattr(self, "performance"):
            self.performance.cancel()
        self.performance = Performance()
        self.connection = None
        self.owner = self.history = self.history_reader = self.binding = None
        self.archive_error = None
        self.snapshot = None
        self.asof = None
        self.stream = False
        self.error = "尚未配置 Binance 只读账户"

    def revoke(self, connection, detail):
        # A late reader from a retired connection must never clear its successor.
        if connection is self.connection:
            self.reset()
            self.error = detail

    def view(self, symbol=None):
        age = time.time() * 1000 - self.asof if self.asof else None
        state = (
            "unconfigured"
            if self.error == "尚未配置 Binance 只读账户"
            else "unavailable"
        )
        if self.snapshot is not None:
            state = (
                "stale"
                if self.error or age is None or not 0 <= age <= 45000
                else "live"
                if self.stream
                else "rest"
            )
        data = self.snapshot
        if data is not None and symbol:
            data = {
                **data,
                "positions": [p for p in data["positions"] if p["instId"] == symbol],
            }
        return {
            "state": state,
            "detail": self.error,
            "asof": self.asof,
            "account": data,
            "history_binding": self.binding if self.history else None,
        }

    async def updates(self, client, creds, refresh):
        # Binance user events invalidate the full snapshot. Never infer a flat book from a delta.
        connection = self.connection
        while connection is not None and self.connection is connection:
            try:

                async def listen(method):
                    res = await client.request(
                        method,
                        binance.FUTURES + "/fapi/v1/listenKey",
                        headers={"X-MBX-APIKEY": creds["key"]},
                    )
                    if access_denied(res.status_code, ""):
                        self.revoke(connection, DENIED)
                        raise AccountError(DENIED)
                    return res.raise_for_status().json()["listenKey"]

                key = await listen("POST")
                async with socket_connect(
                    "wss://fstream.binance.com/private/ws/" + key,
                    proxy=None,
                    open_timeout=8,
                    close_timeout=2,
                ) as ws:
                    if self.connection is not connection:
                        return
                    self.stream = True
                    refresh.set()
                    renew = time.monotonic() + 1800
                    while self.connection is connection:
                        try:
                            raw = await asyncio.wait_for(
                                ws.recv(), max(0, renew - time.monotonic())
                            )
                        except TimeoutError:
                            if await listen("PUT") != key:
                                break
                            renew = time.monotonic() + 1800
                            continue
                        event = json.loads(raw)
                        if event.get("e") == "listenKeyExpired":
                            break
                        if event.get("e") in (
                            "ACCOUNT_UPDATE",
                            "ORDER_TRADE_UPDATE",
                            "ALGO_UPDATE",
                            "ACCOUNT_CONFIG_UPDATE",
                        ):
                            refresh.set()
            except (
                WebSocketException,
                httpx.HTTPError,
                OSError,
                ValueError,
                KeyError,
                TypeError,
            ):
                pass
            finally:
                if self.connection is connection:
                    self.stream = False
                refresh.set()
            await asyncio.sleep(5)

    async def sync(self, creds):
        dirty = asyncio.Event()
        connection = self.connection = object()

        def current():
            if self.connection is not connection:
                raise AccountError(self.error or "账户授权已更新，请重新核验")

        async with httpx.AsyncClient(timeout=8, trust_env=False) as client:

            async def read(path, params=None):
                current()
                if path not in (BILLS, TRADES) and (
                    params is not None
                    or path
                    not in (
                        PERMISSIONS,
                        BALANCE,
                        POSITIONS,
                        binance.CONFIGS,
                        binance.ALGOS,
                        binance.IDENTITY,
                    )
                ):
                    raise ValueError("unsupported read")
                if path == binance.IDENTITY:
                    params = {"omitZeroBalances": "true"}
                url, headers = binance.signed(
                    creds["key"], creds["secret"], path, params or {}
                )
                res = await client.get(url, headers=headers)
                current()
                try:
                    body = res.json()
                except ValueError:
                    body = None
                code = str(body.get("code", "")) if isinstance(body, dict) else ""
                if access_denied(res.status_code, code):
                    self.revoke(connection, DENIED)
                    dirty.set()
                    raise AccountError(DENIED)
                if not res.is_success or code or not isinstance(body, (list, dict)):
                    raise AccountError("币安读取失败，请核对权限与系统时钟")
                return body

            async def verify():
                rows = await read(PERMISSIONS)
                try:
                    check_permission(rows)
                    owner = fingerprint(binance.identity(await read(binance.IDENTITY)))
                    if self.owner is not None and owner != self.owner:
                        raise AccountError("账户身份已变化，请重新核验")
                except (ValueError, AttributeError, LookupError, TypeError) as exc:
                    reason = (
                        str(exc)
                        if isinstance(exc, AccountError)
                        else "账户身份无法核验"
                    )
                    self.revoke(connection, reason)
                    raise AccountError(reason) from None
                if self.owner is None:
                    self.owner, self.binding = owner, uuid4().hex

            await verify()
            self.history_reader = read
            listener = asyncio.create_task(self.updates(client, creds, dirty))
            checked = time.monotonic()
            try:
                while True:
                    dirty.clear()
                    if time.monotonic() - checked >= 300:
                        await verify()
                        self.history_reader = read
                        checked = time.monotonic()
                    # A fast transient failure must not mask an explicit denial
                    # arriving from the other endpoint in this same round.
                    responses = await asyncio.gather(
                        read(BALANCE),
                        read(POSITIONS),
                        read(binance.CONFIGS),
                        read(binance.ALGOS),
                        return_exceptions=True,
                    )
                    current()
                    for response in responses:
                        if isinstance(response, BaseException):
                            raise response
                    self.snapshot = normalize(*responses)
                    self.asof = int(time.time() * 1000)
                    self.error = ""
                    try:
                        if self.history is None:
                            self.history = PositionHistory(self.history_path)
                        await asyncio.to_thread(
                            self.history.observe,
                            self.owner,
                            self.asof,
                            self.snapshot["positions"],
                        )
                        current()
                        self.archive_error = None
                    except (OSError, sqlite3.Error, ValueError):
                        current()
                        self.archive_error = "仓位历史写入失败，观测可能缺失"
                    await asyncio.sleep(5)
                    with suppress(TimeoutError):
                        await asyncio.wait_for(dirty.wait(), 20)
            finally:
                if self.connection is connection:
                    self.connection = self.history_reader = None
                    self.performance.cancel()
                listener.cancel()
                with suppress(asyncio.CancelledError):
                    await listener

    async def run(self):
        task = None
        generation = None
        retry_at = 0
        try:
            while True:
                identity = None
                try:
                    stat = CONFIG.stat()
                    identity = (stat.st_ino, stat.st_mtime_ns)
                except OSError:
                    pass
                if identity != generation:
                    if task:
                        task.cancel()
                    self.reset()
                    if task:
                        await asyncio.gather(task, return_exceptions=True)
                    task = None
                    generation = identity
                    retry_at = 0
                if identity and task is None and time.monotonic() >= retry_at:
                    try:
                        creds = json.loads(CONFIG.read_text())
                        if (
                            creds.get("exchange") != "binance-usdm"
                            or set(creds) != {"exchange", "key", "secret"}
                            or not all(
                                isinstance(creds.get(k), str) and creds[k]
                                for k in ("key", "secret")
                            )
                        ):
                            raise ValueError()
                        self.error = (
                            "正在核验账户" if self.snapshot is None else self.error
                        )
                        task = asyncio.create_task(self.sync(creds))
                    except (ValueError, OSError, TypeError, AttributeError):
                        self.error = "只读配置无法读取"
                if task and task.done():
                    try:
                        task.result()
                    except AccountError as exc:
                        self.error = str(exc)
                    except (
                        ValueError,
                        KeyError,
                        TypeError,
                        OSError,
                        httpx.HTTPError,
                        InvalidOperation,
                        AttributeError,
                    ):
                        self.error = "账户同步失败，稍后重试"
                    task = None
                    # Continue watching for configuration removal during backoff.
                    retry_at = time.monotonic() + 6
                await asyncio.sleep(1)
        finally:
            self.reset()
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


monitor = AccountMonitor()


@asynccontextmanager
async def lifespan(app):
    os.umask(0o077)
    job = asyncio.create_task(monitor.run())
    try:
        yield
    finally:
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)


app = FastAPI(lifespan=lifespan, openapi_url=None)


@app.get("/snapshot")
async def snapshot(symbol: str | None = None):
    return monitor.view(symbol)


@app.get("/portfolio")
async def portfolio(days: Period = "30"):
    data = monitor.view()
    data.pop("history_binding", None)
    active = data["state"] in ("rest", "live") and monitor.binding and monitor.owner
    data["upl_usdt"] = unrealized(data["account"]) if active else None
    data["performance"] = monitor.performance.view(
        int(days), monitor.history_reader if active else None
    )
    return data


def authorized_archive(binding):
    if binding is not None and monitor.binding != binding:
        raise HTTPException(409, "账户授权已更新，请重新授权本轮")
    if not monitor.history or not monitor.owner:
        raise HTTPException(503, monitor.archive_error or "账户历史尚未就绪")
    return monitor.history, monitor.owner


@app.get("/history")
async def history(
    symbol: SwapSymbol | None = None,
    source: Literal["all", "observed", "exchange"] = "all",
    limit: int = Query(30, ge=1, le=100),
    cursor: Annotated[str | None, Query(pattern=r"^[0-9]{1,16}:[0-9]{1,18}$")] = None,
    binding: str | None = None,
):
    archive, owner = authorized_archive(binding)
    generation = monitor.binding
    try:
        data = await asyncio.to_thread(
            archive.read, owner, symbol, source, limit, cursor
        )
    except sqlite3.Error:
        raise HTTPException(503, "账户历史暂不可读") from None
    if generation != monitor.binding:
        raise HTTPException(409, "账户授权已更新，请重试")
    data["connection_state"] = monitor.view()["state"]
    data["last_snapshot_ms"] = monitor.asof
    data["archive_warning"] = monitor.archive_error
    return data


@app.post("/history/import")
async def import_history(
    symbol: SwapSymbol,
    before_ms: int | None = Query(None, ge=1, le=4102444800000),
    binding: str | None = None,
):
    archive, owner = authorized_archive(binding)
    reader, generation = monitor.history_reader, monitor.binding
    if reader is None:
        raise HTTPException(503, "只读账户连接暂不可用")
    end = min(now(), before_ms - 1) if before_ms else now()
    floor = earliest(now())
    start = max(end - 7 * DAY + 1, floor)
    if start > end:
        return {"received": 0, "next_before_ms": None}
    try:
        # A full page may have omitted fills at either edge. Bisect the time
        # window until this newest slice is complete before moving the cursor.
        for _ in range(31):
            fills = await reader(
                TRADES, dict(symbol=symbol, startTime=start, endTime=end, limit=1000)
            )
            if not isinstance(fills, list) or len(fills) > 1000:
                raise ValueError("invalid history")
            if len(fills) < 1000:
                break
            if start == end:
                raise ValueError("incomplete fill history")
            start = (start + end + 1) // 2
        else:
            raise ValueError("history range too dense")
        rows = [historical_fill(symbol, r) for r in fills]
        if any(not start <= int(r["uTime"]) <= end for r in rows):
            raise ValueError("time mismatch")
        if reader is not monitor.history_reader or generation != monitor.binding:
            raise HTTPException(409, "账户授权已更新，请重试")
        result = await asyncio.to_thread(
            archive.import_page, owner, symbol, rows, before_ms
        )
        if generation != monitor.binding:
            raise HTTPException(409, "账户授权已更新，请重试")
        return dict(result, next_before_ms=start if start > floor else None)
    except (
        ArithmeticError,
        AccountError,
        httpx.HTTPError,
        ValueError,
        TypeError,
        KeyError,
        sqlite3.Error,
    ):
        raise HTTPException(503, "交易所历史补录失败，请稍后重试") from None
