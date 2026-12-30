"""Read the isolated connector's in-memory view. This API has no Binance credentials."""

from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException, Query, Request

from .market import MarketSymbol, SwapSymbol
from .portfolio import Period, blank

router = APIRouter()


def account_view(symbol=None):
    try:
        res = httpx.get(
            "http://personal-account:8002/snapshot",
            params={"symbol": symbol} if symbol else {},
            timeout=3,
            trust_env=False,
        )
        res.raise_for_status()
        return res.json()
    except (httpx.HTTPError, ValueError):
        return {
            "state": "unavailable",
            "detail": "账户连接器暂不可用",
            "asof": None,
            "account": None,
        }


def require_local(req):
    if req.headers.get("sec-fetch-site") != "same-origin":
        raise HTTPException(403, "请从本地终端打开账户页")


@router.get("/personal/account")
def personal_account(req: Request, symbol: MarketSymbol | None = None):
    require_local(req)
    view = account_view(symbol)
    return {k: v for k, v in view.items() if k != "history_binding"}


@router.get("/personal/assistant-summary")
def assistant_summary(req: Request, binding: str):
    require_local(req)
    view = account_view()
    if not binding or binding != view.get("history_binding"):
        raise HTTPException(409, "查询期间账户已切换")
    if view["state"] not in ("rest", "live") or not view.get("account"):
        raise HTTPException(409, "当前账户数据不可用")
    account = view["account"]
    return {
        "asof": view["asof"],
        "totalEq": account["totalEq"],
        "balances": account["balances"],
        "positions": [{k: v for k, v in p.items() if k != "posId"} for p in account["positions"]],
    }


@router.get("/personal/portfolio")
def portfolio(req: Request, days: Period = "30"):
    require_local(req)
    try:
        res = httpx.get(
            "http://personal-account:8002/portfolio",
            params={"days": days},
            timeout=3,
            trust_env=False,
        )
        res.raise_for_status()
        view = res.json()
        return {
            key: view[key]
            for key in ("state", "detail", "asof", "account", "upl_usdt", "performance")
        }
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return {
            "state": "unavailable",
            "detail": "账户连接器暂不可用",
            "asof": None,
            "account": None,
            "upl_usdt": None,
            "performance": blank(int(days), "unavailable", "账户连接器暂不可用"),
        }


@router.get("/personal/position")
def current_position(req: Request, symbol: MarketSymbol, binding: str | None = None):
    require_local(req)
    data = position_context(symbol)
    if binding and binding != data.get("history_binding"):
        raise HTTPException(409, "读取账户已切换，请重新提问")
    if "current_error" in data:
        raise HTTPException(409, data["current_error"])
    data.pop("history_binding", None)
    return data


def archive_request(method, path, params):
    try:
        resp = httpx.request(
            method,
            "http://personal-account:8002/" + path,
            params={k: v for k, v in params.items() if v is not None},
            timeout=12,
            trust_env=False,
        )
        if not resp.is_success:
            raise HTTPException(resp.status_code, resp.json()["detail"])
        return resp.json()
    except (httpx.HTTPError, KeyError, ValueError):
        raise HTTPException(503, "账户历史连接器暂不可用") from None


@router.get("/personal/position-history")
def position_history(
    req: Request,
    symbol: SwapSymbol | None = None,
    source: Literal["all", "observed", "exchange"] = "all",
    limit: int = Query(30, ge=1, le=100),
    cursor: Annotated[str | None, Query(pattern=r"^[0-9]{1,16}:[0-9]{1,18}$")] = None,
    binding: str | None = None,
):
    require_local(req)
    return archive_request(
        "GET",
        "history",
        {
            "symbol": symbol,
            "source": source,
            "limit": limit,
            "cursor": cursor,
            "binding": binding,
        },
    )


@router.post("/personal/position-history/import")
def import_history(
    req: Request,
    symbol: SwapSymbol,
    before_ms: int | None = Query(None, ge=1, le=4102444800000),
    binding: str | None = None,
):
    require_local(req)
    return archive_request(
        "POST",
        "history/import",
        {"symbol": symbol, "before_ms": before_ms, "binding": binding},
    )


def position_context(symbol):
    view = account_view(symbol)
    if view["state"] not in ("rest", "live") or not view["account"]:
        detail = view.get("detail") or "持仓数据待更新，请稍后重试"
        if view.get("history_binding"):
            return {
                "合约": symbol,
                "history_binding": view["history_binding"],
                "current_error": detail,
            }
        raise HTTPException(409, detail)
    return {
        "合约": symbol,
        "history_binding": view.get("history_binding"),
        "同步时间毫秒": view["asof"],
        "永续持仓": [
            {k: v for k, v in row.items() if k != "posId"}
            for row in view["account"]["positions"]
            if row["instId"] == symbol
        ],
    }
