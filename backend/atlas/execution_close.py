"""Read and validate one isolated SWAP leg for a manual reduction."""

import hashlib
import json
from decimal import ROUND_FLOOR, Decimal

from . import binance
from .execution_binance import BUFFER, PRICE_DRIFT, fixed, number, require
from .market import is_contract_base, now


def positions(api, symbol):
    require(symbol in api.config.symbols, "此合约未在交易白名单中。")
    account = api.account()
    net = account["posMode"] == "net_mode"
    pending = api.rows("/fapi/v1/openOrders", symbol)
    rows = api.rows(binance.POSITIONS, symbol)
    found = {}
    for row in rows:
        size = number(row["positionAmt"], False)
        if not size or number(row["isolatedWallet"], False) <= 0:
            continue
        side = row["positionSide"]
        leg = "long" if size > 0 else "short"
        if (
            side != ("BOTH" if net else leg.upper())
            or leg in found
            or int(row["updateTime"]) <= 0
        ):
            raise ValueError()
        quantity = fixed(abs(size))
        entry = fixed(number(row["entryPrice"]))
        revision = hashlib.sha256(
            json.dumps(
                [
                    account["uid"],
                    symbol,
                    side,
                    leg,
                    row["updateTime"],
                    quantity,
                    entry,
                    row["isolatedWallet"],
                ]
            ).encode()
        ).hexdigest()
        found[leg] = dict(leg=leg, quantity=quantity, entry=entry, revision=revision)
    return dict(
        symbol=symbol, pending=bool(pending), positions=list(found.values()), asof=now()
    ), account


def plan_close(api, intent, previous=None):
    symbol = intent.symbol
    snapshot, owner = positions(api, symbol)
    require(not snapshot["pending"], "该合约仍有普通挂单，请先核对成交或撤销余量。")
    position = next((p for p in snapshot["positions"] if p["leg"] == intent.leg), None)
    require(
        position and position["revision"] == intent.revision,
        "逐仓持仓已变化，请重新读取并选择。",
    )
    sell = intent.leg == "long"
    mode = "net" if owner["posMode"] == "net_mode" else intent.leg
    contract = api.contract(intent)
    require(
        contract["instId"] == symbol
        and contract["instType"] == "SWAP"
        and contract["settleCcy"] == "USDT"
        and contract["ctType"] == "linear"
        and contract["state"] == "live"
        and is_contract_base(symbol, contract["ctValCcy"]),
        "该合约暂不支持逐仓平仓。",
    )
    lot, tick, face = (number(contract[k]) for k in ("lotSz", "tickSz", "ctVal"))
    limit = None
    if intent.order_type == "limit":
        limit = number(intent.limit_price, False)
        require(limit > 0 and limit % tick == 0, "限价必须为正且符合最小价位。")
    size = number(position["quantity"])
    # Reject open orders and let Binance enforce reduction at matching time.
    quantity = (size * Decimal(str(intent.percent)) / 100 / lot).to_integral_value(
        rounding=ROUND_FLOOR
    ) * lot
    minimum = number(contract["minSz"])
    maximum = number(contract["maxSz"])
    require(
        minimum <= quantity <= min(size, maximum)
        and size % lot == 0
        and (quantity == size or size - quantity >= minimum),
        "平仓量或剩余数量不符合最小数量、步长或单笔上限。",
    )
    ticker = api.ticker(symbol)
    quote_ms = int(ticker["ts"])
    require(
        ticker["instId"] == symbol and -1000 <= now() - quote_ms <= 3000,
        "报价不完整或已过期，请重新预览。",
    )
    bid, ask = number(ticker["bidPx"]), number(ticker["askPx"])
    require(bid <= ask <= bid * BUFFER, "买卖价差过宽，暂停委托。")
    ref = bid if sell else ask
    notional = quantity * face * max(ref, limit or ref)
    require(
        notional <= number(api.config.max_notional), "估算名义金额超过本机单笔上限。"
    )
    plan = dict(
        **intent.model_dump(),
        action="close",
        side="sell" if sell else "buy",
        pos_side=mode,
        face=fixed(face),
        quantity=fixed(quantity),
        reference=fixed(ref),
        quote_ms=quote_ms,
        notional=fixed(notional),
        position_quantity=position["quantity"],
        remaining=fixed(size - quantity),
    )
    if previous:
        require(
            abs(ref / number(previous["reference"]) - 1) <= PRICE_DRIFT,
            "盘口已变化，请重新预览。",
        )
        require(
            all(
                previous[k] == value
                for k, value in plan.items()
                if k not in ("reference", "notional", "quote_ms")
            ),
            "平仓方向、数量或合约参数已变化，请重新预览。",
        )
    return plan, owner["uid"]
