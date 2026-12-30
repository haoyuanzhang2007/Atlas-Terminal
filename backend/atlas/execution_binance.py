"""Manually confirmed Binance USDⓈ-M orders and separate conditional protection."""

from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

import httpx
from fastapi import HTTPException

from . import binance
from .market import now

ORDER = "/fapi/v1/order"
ALGO = "/fapi/v1/algoOrder"
PRICE_DRIFT = Decimal("0.002")
BUFFER = Decimal("1.003")
REJECTIONS = {
    -1013,
    -1100,
    -1102,
    -1111,
    -2010,
    -2019,
    -2022,
    -4003,
    -4004,
    -4005,
    -4164,
}


def fixed(value):
    return format(value, "f")


def number(value, positive=True):
    if not isinstance(value, str) or len(value) > 48:
        raise ValueError()
    result = Decimal(value)
    if (
        not result.is_finite()
        or abs(result.as_tuple().exponent) > 30
        or (positive and result <= 0)
    ):
        raise ValueError()
    return result


def one(rows):
    if len(rows) != 1:
        raise ValueError()
    return rows[0]


def require(condition, message):
    if not condition:
        raise HTTPException(409, message)


def check_price(spec, price):
    require(
        number(spec["minPrice"], False) <= price <= number(spec["maxPrice"])
        and price > 0
        and price % number(spec["tickSz"]) == 0,
        "价格超出范围或不符合币安价位步长。",
    )


def position_side(plan):
    return "BOTH" if plan["pos_side"] == "net" else plan["pos_side"].upper()


class Exchange:
    def __init__(self, client, config):
        self.client = client
        self.config = config

    def request(self, path, *, method="GET", public=False, deadline=None, **params):
        if public:
            res = self.client.get(binance.FUTURES + path, params=params)
        else:
            url, headers = binance.signed(
                self.config.key, self.config.secret, path, params, deadline
            )
            res = self.client.request(method, url, headers=headers)
        body = res.json()
        if not res.is_success:
            if (
                path == ORDER
                and method == "POST"
                and res.status_code == 400
                and body.get("code") in REJECTIONS
            ):
                return None
            raise HTTPException(502, "币安请求失败，请核对权限、时间及订单状态。")
        if (
            not isinstance(body, (dict, list))
            or isinstance(body, dict)
            and body.get("code", 200) != 200
        ):
            raise ValueError()
        return body

    def account(self):
        require(
            binance.permission(self.request(binance.PERMISSIONS), trade=True),
            "请使用仅开启读取与合约交易、绑定 IP 的币安密钥，关闭提现及划转。",
        )
        owner = binance.identity(
            self.request(binance.IDENTITY, omitZeroBalances="true")
        )
        config = self.request("/fapi/v1/accountConfig")
        if not isinstance(config["dualSidePosition"], bool):
            raise ValueError()
        require(
            config["canTrade"] is True and config["multiAssetsMargin"] is False,
            "请确认币安合约交易权限和单资产保证金模式。",
        )
        return dict(
            uid=owner,
            posMode="long_short_mode" if config["dualSidePosition"] else "net_mode",
        )

    def balance(self):
        data = self.request(binance.ACCOUNT)
        row = one([r for r in data["assets"] if r["asset"] == "USDT"])
        return dict(
            available=fixed(number(row["availableBalance"], False)),
            equity=fixed(number(row["marginBalance"], False)),
            currency="USDT",
            asof=now(),
        )

    def rows(self, path, symbol):
        data = self.request(path, symbol=symbol)
        if not isinstance(data, list) or any(r["symbol"] != symbol for r in data):
            raise ValueError()
        return data

    def contract(self, intent):
        spec = binance.contract(
            self.request(binance.INFO, public=True),
            intent.symbol,
            intent.order_type == "market",
        )
        if intent.limit_price is not None:
            check_price(spec, number(intent.limit_price, False))
        return spec

    def ticker(self, symbol):
        row = self.request("/fapi/v1/ticker/bookTicker", public=True, symbol=symbol)
        return dict(
            instId=row["symbol"],
            ts=row["time"],
            bidPx=row["bidPrice"],
            askPx=row["askPrice"],
        )

    def plan(self, intent, previous=None, *, fixed_budget=None):
        """Re-read every input. A confirmed size may never grow or be replaced."""
        symbol, buy = intent.symbol, intent.side == "buy"
        require(symbol in self.config.symbols, "此合约未在交易白名单中。")
        require(
            (fixed_budget is not None or intent.percent <= self.config.max_percent)
            and intent.leverage <= self.config.max_leverage,
            "下单比例或杠杆超过本机上限。",
        )
        account = self.account()
        pos_side = (
            "net" if account["posMode"] == "net_mode" else ("long" if buy else "short")
        )
        positions = self.rows(binance.POSITIONS, symbol)
        require(
            all(number(p["positionAmt"], False) == 0 for p in positions)
            and not self.rows("/fapi/v1/openOrders", symbol)
            and not self.rows(binance.ALGOS, symbol),
            "已有持仓、挂单或条件单，请在币安核对后再开仓。",
        )
        contract = self.contract(intent)
        brackets = one(self.rows("/fapi/v1/leverageBracket", symbol))["brackets"]
        maximum = max(
            (
                number(str(r["notionalCap"]))
                for r in brackets
                if r["initialLeverage"] >= intent.leverage
            ),
            default=Decimal(0),
        )
        lot, tick, face = (number(contract[k]) for k in ("lotSz", "tickSz", "ctVal"))
        limit = None
        if intent.order_type == "limit":
            limit = number(intent.limit_price, False)
            require(limit > 0 and limit % tick == 0, "限价必须为正且符合最小价位。")
        available = number(self.balance()["available"], False)
        if fixed_budget is not None:
            require(
                fixed_budget <= available,
                "可用 USDT 不足一份固定本金，未缩小开仓金额。",
            )
            require(
                fixed_budget * 100 <= available * Decimal(str(self.config.max_percent)),
                "固定份额超过本机可用余额比例上限，请调整开仓纪律。",
            )
            margin_budget = fixed_budget
        else:
            margin_budget = available * Decimal(str(intent.percent)) / 100
        raw = self.request("/fapi/v1/premiumIndex", public=True, symbol=symbol)
        mark = dict(instId=raw["symbol"], ts=raw["time"], markPx=raw["markPrice"])
        ticker = self.ticker(symbol)
        if ticker["instId"] != symbol or mark["instId"] != symbol:
            raise ValueError()
        for row in (ticker, mark):
            require(
                -1000 <= now() - int(row["ts"]) <= 3000,
                "Binance 行情时间异常，请重新预览。",
            )
        bid, ask = number(ticker["bidPx"]), number(ticker["askPx"])
        ref, trigger = (ask if buy else bid), number(mark["markPx"])
        require(bid <= ask <= bid * BUFFER, "买卖价差过宽，暂停委托。")
        low, high = sorted([number(intent.stop_loss), number(intent.take_profit)])
        require(
            (number(intent.stop_loss) < number(intent.take_profit)) == buy,
            "止盈和止损方向相反。",
        )
        low = (low / tick).to_integral_value(rounding=ROUND_CEILING) * tick
        high = (high / tick).to_integral_value(rounding=ROUND_FLOOR) * tick
        require(
            low < min(ref, trigger, limit or ref)
            and high > max(ref, trigger, limit or ref),
            "止损和止盈须分列委托价、盘口价与标记价两侧，并至少相隔一个有效价位。",
        )
        stop, target = (low, high) if buy else (high, low)
        budget = margin_budget * intent.leverage
        unit = face * max(ref, limit or ref)
        check_price(contract, stop)
        check_price(contract, target)
        quantity = (budget / (unit * BUFFER * lot)).to_integral_value(
            rounding=ROUND_FLOOR
        ) * lot
        if previous:
            old = number(previous["reference"])
            require(abs(ref / old - 1) <= PRICE_DRIFT, "行情已变动，请重新预览。")
            submitted = number(previous["quantity"])
            require(
                submitted <= quantity
                and submitted % lot == 0
                and previous.get("order_type", "market") == intent.order_type
                and previous.get("limit_price") == intent.limit_price
                and previous["pos_side"] == pos_side
                and previous["stop_loss"] == fixed(stop)
                and previous["take_profit"] == fixed(target)
                and previous["face"] == fixed(face),
                "可用额度、合约参数或持仓模式已变化，请重新预览。",
            )
            quantity = submitted
        require(
            number(contract["minSz"]) <= quantity <= number(contract["maxSz"]),
            "估算数量低于最小值或超过可开数量，请调整比例。",
        )
        notional = quantity * unit
        require(
            number(contract["minimum"])
            <= notional
            <= min(maximum, number(self.config.max_notional)),
            "估算名义金额不符合交易所最小金额、杠杆档位或本机单笔上限。",
        )
        return {
            **intent.model_dump(),
            "mode": "fixed" if fixed_budget is not None else "percent",
            "budget": fixed(margin_budget.normalize()),
            "stop_loss": fixed(stop),
            "take_profit": fixed(target),
            "reference": fixed(ref),
            "quantity": fixed(quantity),
            "notional": fixed(notional),
            "margin": fixed(notional / intent.leverage),
            "available": fixed(available),
            "pos_side": pos_side,
            "face": fixed(face),
            "quote_ms": min(int(mark["ts"]), int(ticker["ts"])),
        }, account["uid"]

    def set_leverage(self, plan):
        symbol = plan["symbol"]
        if one(self.rows(binance.CONFIGS, symbol))["marginType"] != "ISOLATED":
            self.request(
                "/fapi/v1/marginType",
                method="POST",
                symbol=symbol,
                marginType="ISOLATED",
            )
        result = self.request(
            "/fapi/v1/leverage", method="POST", symbol=symbol, leverage=plan["leverage"]
        )
        check = one(self.rows(binance.CONFIGS, symbol))
        require(
            result["symbol"] == symbol
            and result["leverage"] == plan["leverage"]
            and check["marginType"] == "ISOLATED"
            and check["leverage"] == plan["leverage"]
            and number(result["maxNotionalValue"]) >= number(plan["notional"]),
            "未核实逐仓、杠杆或额度，主单未提交。",
        )

    def place(self, plan, deadline):
        body = dict(
            symbol=plan["symbol"],
            side=plan["side"].upper(),
            positionSide=position_side(plan),
            type=plan["order_type"].upper(),
            quantity=plan["quantity"],
            newClientOrderId=plan["id"],
        )
        if body["type"] == "LIMIT":
            body.update(price=plan["limit_price"], timeInForce="GTC")
        if plan.get("action") == "close":
            expected = {"long": "sell", "short": "buy"}[plan["leg"]]
            if plan["side"] != expected or plan["pos_side"] not in ("net", plan["leg"]):
                raise ValueError()
            if body["positionSide"] == "BOTH":
                body["reduceOnly"] = "true"
        row = self.request(ORDER, method="POST", deadline=deadline, **body)
        if row is None:
            return "rejected", None
        self.validate(plan, row)
        return "accepted", str(row["orderId"])

    def protection(self, plan, *, submit):
        # A failed protective request must never lead to another opening order.
        if plan.get("action") == "close":
            return None
        confirmed = True
        for suffix, kind, field in (
            ("sl", "STOP_MARKET", "stop_loss"),
            ("tp", "TAKE_PROFIT_MARKET", "take_profit"),
        ):
            key = plan["id"] + suffix
            side = "SELL" if plan["side"] == "buy" else "BUY"
            try:
                if submit:
                    row = self.request(
                        ALGO,
                        method="POST",
                        algoType="CONDITIONAL",
                        symbol=plan["symbol"],
                        clientAlgoId=key,
                        side=side,
                        positionSide=position_side(plan),
                        type=kind,
                        workingType="MARK_PRICE",
                        triggerPrice=plan[field],
                        closePosition="true",
                    )
                else:
                    row = self.request(ALGO, clientAlgoId=key)
                confirmed &= (
                    row["clientAlgoId"] == key
                    and row["symbol"] == plan["symbol"]
                    and row["side"] == side
                    and row["positionSide"] == position_side(plan)
                    and row["orderType"] == kind
                    and row["workingType"] == "MARK_PRICE"
                    and row["closePosition"] is True
                    and number(row["triggerPrice"]) == number(plan[field])
                    and row["algoStatus"] == "NEW"
                )
            except (
                httpx.HTTPError,
                HTTPException,
                ValueError,
                LookupError,
                TypeError,
                ArithmeticError,
                AttributeError,
            ):
                confirmed = False
        return "confirmed" if confirmed else "unverified"

    def validate(self, plan, row):
        if not (
            row["clientOrderId"] == plan["id"]
            and row["symbol"] == plan["symbol"]
            and row["side"] == plan["side"].upper()
            and row["positionSide"] == position_side(plan)
            and row["type"] == plan["order_type"].upper()
            and number(row["origQty"]) == number(plan["quantity"])
            and str(row["orderId"]).isdigit()
            and int(row["orderId"]) > 0
        ):
            raise ValueError()
        if (
            plan.get("action") == "close"
            and plan["pos_side"] == "net"
            and row.get("reduceOnly") is not True
        ):
            raise ValueError()
        if row["type"] == "LIMIT" and number(row["price"]) != number(
            plan["limit_price"]
        ):
            raise ValueError()

    def bound_order(self, plan):
        row = self.request(ORDER, symbol=plan["symbol"], origClientOrderId=plan["id"])
        self.validate(plan, row)
        return row

    def lookup(self, plan):
        return "accepted", str(self.bound_order(plan)["orderId"])

    def order_state(self, plan, exchange_id):
        row = self.bound_order(plan)
        if str(row["orderId"]) != exchange_id:
            raise ValueError()
        requested, filled = number(row["origQty"]), number(row["executedQty"], False)
        state = {
            "NEW": "live",
            "PARTIALLY_FILLED": "partially_filled",
            "FILLED": "filled",
            "CANCELED": "canceled",
            "EXPIRED": "canceled",
            "EXPIRED_IN_MATCH": "canceled",
        }[row["status"]]
        valid = {
            "live": filled == 0,
            "partially_filled": 0 < filled < requested,
            "filled": filled == requested,
            "canceled": 0 <= filled < requested,
            "mmp_canceled": 0 <= filled < requested,
        }
        if not valid.get(state):
            raise ValueError()
        return dict(
            id=plan["id"],
            order_id=exchange_id,
            symbol=plan["symbol"],
            order_type=plan["order_type"],
            side=plan["side"],
            state=state,
            price=plan.get("limit_price"),
            quantity=fixed(requested),
            filled=fixed(filled),
            remaining=fixed(requested - filled),
            asof=now(),
        )

    def cancel(self, symbol, exchange_id):
        row = self.request(ORDER, method="DELETE", symbol=symbol, orderId=exchange_id)
        if str(row["orderId"]) != exchange_id or row["symbol"] != symbol:
            raise ValueError()
        return "requested"
