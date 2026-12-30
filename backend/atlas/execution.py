"""Manual execution only. No scheduler, signal, AI, account archive or broker subscription."""

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import discipline, execution_close
from .execution_binance import Exchange, number, require
from .market import SYMBOLS, now

CONFIG = Path("/execution/live.json")
LEDGER = Path("/state/execution.sqlite3")
PREFIX = "/api/execution"
EXPIRES_MS = 30_000
PRICE = r"^[0-9]{1,14}(\.[0-9]{1,18})?$"
UNAVAILABLE = "交易服务未启用或配置无效。"
INVALID = "交易参数无效，请检查方向、比例、杠杆与保护价。"
RECHECK = "未收到完整数据。请核对 Binance 订单、杠杆和本机回执，勿重复下单。"
FAULTS = (
    httpx.HTTPError,
    KeyError,
    ValueError,
    TypeError,
    ArithmeticError,
    AttributeError,
)
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class Settings(Strict):
    exchange: Literal["binance-usdm"]
    key: str = Field(min_length=1, repr=False)
    secret: str = Field(min_length=1, repr=False)
    token_sha256: str = Field(pattern=r"^[a-f0-9]{64}$", repr=False)
    symbols: list[str] = Field(min_length=1)
    max_leverage: int = Field(ge=1, le=125)
    max_percent: float = Field(gt=0, le=100)
    max_notional: str = Field(pattern=PRICE)


class Intent(Strict):
    symbol: str = Field(max_length=64)
    side: Literal["buy", "sell"]
    percent: float | None = Field(default=None, gt=0, le=100)
    discipline_version: int | None = Field(default=None, ge=0, le=2**53 - 1)
    leverage: int = Field(ge=1, le=125)
    order_type: Literal["market", "limit"] = "market"
    limit_price: str | None = Field(default=None, pattern=PRICE)
    stop_loss: str = Field(pattern=PRICE)
    take_profit: str = Field(pattern=PRICE)


class CloseIntent(Strict):
    symbol: str = Field(max_length=64)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    leg: Literal["long", "short"]
    percent: float = Field(gt=0, le=100)
    order_type: Literal["market", "limit"]
    limit_price: str | None = Field(default=None, pattern=PRICE)


class Receipt(Strict):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")


class ReceiptQuery(Strict):
    symbol: str = Field(max_length=64)


class Confirm(Receipt):
    confirm: bool


class Cancel(Confirm):
    review_id: str = Field(pattern=r"^[a-f0-9]{32}$")


def settings():
    try:
        config = Settings.model_validate_json(CONFIG.read_bytes())
        number(config.max_notional)
        if set(config.symbols) <= set(SYMBOLS):
            return config
    except (OSError, ValueError, ArithmeticError):
        pass
    raise HTTPException(503, UNAVAILABLE)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@app.middleware("http")
async def gate(request: Request, call_next):
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if (
        not re.fullmatch(r"(localhost|127\.0\.0\.1|\[::1\])(:\d{1,5})?", host)
        or origin not in (None, "http://" + host, "https://" + host)
        or request.headers.get("sec-fetch-site") not in (None, "same-origin")
    ):
        return JSONResponse({"detail": "仅支持本机同源访问。"}, 403)
    if request.method == "PUT" and not origin:
        return JSONResponse({"detail": "请从本机同源页面保存纪律。"}, 403)
    if request.method in ("POST", "PUT"):
        if (
            request.headers.get("content-type", "").split(";")[0] != "application/json"
            or not re.fullmatch("[0-9]{1,4}", request.headers.get("content-length", ""))
            or int(request.headers["content-length"]) > 2048
        ):
            return JSONResponse({"detail": INVALID}, 400)
        try:
            active = discipline_config() if request.method == "PUT" else settings()
        except HTTPException:
            return JSONResponse({"detail": UNAVAILABLE}, 503)
        if active is not None:
            authorization = request.headers.get("authorization", "")
            if not re.fullmatch(
                r"Bearer [a-zA-Z0-9_-]{32,128}", authorization
            ) or not hmac.compare_digest(
                digest(authorization[7:]), active.token_sha256
            ):
                return JSONResponse({"detail": "请核对独立交易口令。"}, 401)
        request.state.active = active
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    if request.method == "PUT":
        return JSONResponse({"detail": "请检查本金、份数、比例、杠杆和纪律版本。"}, 422)
    return JSONResponse({"detail": INVALID}, 422)


@contextmanager
def exchange(request):
    try:
        with httpx.Client(timeout=3, trust_env=False) as client:
            yield Exchange(client, request.state.active)
    except FAULTS:
        raise HTTPException(502, RECHECK) from None
    except sqlite3.Error:
        raise HTTPException(
            503, "本地交易记录不可用，请先核对回执，勿重复下单。"
        ) from None


@contextmanager
def ledger(*, reading=False):
    # Serialize checks and dispatch claims, including across process restarts.
    with closing(sqlite3.connect(LEDGER, timeout=1)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN" if reading else "BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS discipline(
            live INTEGER PRIMARY KEY CHECK(live IN (0,1)), binding TEXT NOT NULL,
            version INTEGER NOT NULL, rules TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS tickets(
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, generation TEXT NOT NULL,
            plan TEXT NOT NULL, expires INTEGER NOT NULL, status TEXT NOT NULL,
            order_id TEXT, dispatched INTEGER)""")
        db.execute(
            "CREATE INDEX IF NOT EXISTS ticket_status ON tickets(status,dispatched)"
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS ticket_owner_time ON tickets(owner, dispatched DESC)"
        )
        db.execute("""CREATE TABLE IF NOT EXISTS cancel_reviews(
            id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL, checked INTEGER NOT NULL, filled TEXT NOT NULL,
            state TEXT NOT NULL, dispatched INTEGER)""")
        db.execute(
            "CREATE INDEX IF NOT EXISTS cancel_ticket ON cancel_reviews(ticket_id,dispatched)"
        )
        yield db


def ticket(db, key):
    row = db.execute("SELECT * FROM tickets WHERE id=?", (key,)).fetchone()
    if row is None:
        raise HTTPException(404, "未找到该预览或回执，请先核对订单编号。")
    return row


def receipt(row):
    result = {key: row[key] for key in ("id", "status", "order_id")}
    protection = json.loads(row["plan"]).get("protection")
    if protection:
        result["protection"] = protection
    return result


def verify_ready(db):
    pending = db.execute(
        "SELECT id FROM tickets WHERE status='unknown' LIMIT 1"
    ).fetchone()
    if pending:
        raise HTTPException(409, f"存在未核实的委托，请先查回执 {pending['id']}。")
    require(
        not db.execute(
            "SELECT 1 FROM tickets WHERE status='accepted' AND dispatched>? LIMIT 1",
            (now() - 15_000,),
        ).fetchone(),
        "刚提交过委托，请稍后核对持仓。",
    )


def save_receipt(key, status, order_id, protection=None):
    with ledger() as db:
        db.execute(
            "UPDATE tickets SET status=?,order_id=? WHERE id=? AND status='unknown'",
            (status, order_id, key),
        )
        if protection:
            db.execute(
                "UPDATE tickets SET plan=json_set(plan,'$.protection',?) WHERE id=? AND order_id=?",
                (protection, key, order_id),
            )
        return receipt(ticket(db, key))


def discipline_config():
    # Missing file means planning only. A broken live file must fail closed.
    return settings() if CONFIG.exists() else None


@app.exception_handler(sqlite3.Error)
async def storage_error(request, exc):
    return JSONResponse({"detail": "执行账本正忙或不可用，请稍后核对。"}, 503)


@app.get(PREFIX + "/discipline")
def get_discipline():
    with ledger(reading=True) as db:
        return discipline.view(db, discipline_config())


@app.put(PREFIX + "/discipline")
def put_discipline(request: Request, rules: discipline.Discipline):
    with ledger() as db:
        config = request.state.active
        require(config == discipline_config(), "交易配置已变化，请刷新后再保存。")
        discipline.save(db, config, rules)
        return discipline.view(db, config)


@app.get(PREFIX + "/status")
def status():
    try:
        active = settings()
    except HTTPException:
        return {
            "enabled": False,
            "symbols": [],
            "max_leverage": 0,
            "max_percent": 0,
            "max_notional": "0",
        }
    return dict(
        enabled=True,
        **active.model_dump(
            include={"symbols", "max_leverage", "max_percent", "max_notional"}
        ),
    )


@app.post(PREFIX + "/balance")
def balance(request: Request):
    with exchange(request) as api:
        api.account()
        return api.balance()


@app.post(PREFIX + "/preview")
def preview(request: Request, intent: Intent):
    if (intent.order_type == "limit") != (intent.limit_price is not None):
        raise HTTPException(422, INVALID)
    if not number(intent.stop_loss, False) or not number(intent.take_profit, False):
        raise HTTPException(422, INVALID)
    with exchange(request) as api, ledger() as db:
        verify_ready(db)
        intent, budget = discipline.apply(db, api.config, intent)
        plan, owner = api.plan(intent, fixed_budget=budget)
        return save_preview(db, api, plan, owner)


@app.post(PREFIX + "/close-positions")
def close_positions(request: Request, item: ReceiptQuery):
    with exchange(request) as api:
        snapshot, _ = execution_close.positions(api, item.symbol)
        require(settings() == api.config, "交易配置已变化，请重新读取。")
        return snapshot


@app.post(PREFIX + "/close-preview")
def close_preview(request: Request, intent: CloseIntent):
    if (intent.order_type == "limit") != (intent.limit_price is not None):
        raise HTTPException(422, INVALID)
    with exchange(request) as api, ledger() as db:
        verify_ready(db)
        plan, owner = execution_close.plan_close(api, intent)
        return save_preview(db, api, plan, owner)


def save_preview(db, api, plan, owner):
    require(settings() == api.config, "交易配置已变化，请重新预览。")
    plan.update(id=secrets.token_hex(16), expires_at=now() + EXPIRES_MS)
    db.execute("DELETE FROM tickets WHERE status='preview' AND expires<=?", (now(),))
    db.execute(
        """INSERT INTO tickets(id,owner,generation,plan,expires,status)
           VALUES(?,?,?,?,?,'preview')""",
        (
            plan["id"],
            digest(owner),
            digest(api.config.model_dump_json()),
            json.dumps(
                {k: v for k, v in plan.items() if k not in ("available", "budget")}
            ),
            plan["expires_at"],
        ),
    )
    return {k: v for k, v in plan.items() if k not in {"quote_ms", "pos_side", "face"}}


def check_generation(config, row):
    require(
        0 < row["expires"] - now() <= EXPIRES_MS
        and row["generation"] == digest(config.model_dump_json())
        and settings() == config,
        "预览已过期或配置变更，请重新预览。",
    )


@app.post(PREFIX + "/confirm")
def confirm(request: Request, item: Confirm):
    return dispatch(request, item, closing=False)


@app.post(PREFIX + "/close-confirm")
def confirm_close(request: Request, item: Confirm):
    return dispatch(request, item, closing=True)


def dispatch(request, item, *, closing):
    require(item.confirm, "请明确确认本次委托。")
    with exchange(request) as api:
        with ledger() as db:
            row = ticket(db, item.id)
            plan = json.loads(row["plan"])
            require(
                plan["id"] == item.id
                and plan.get("action", "open") == ("close" if closing else "open"),
                "本次确认与委托类型不匹配。",
            )
            if row["status"] != "preview":
                require(
                    row["generation"] == digest(api.config.model_dump_json()),
                    "配置已变化，请查询回执。",
                )
                return receipt(row)
            check_generation(api.config, row)
            verify_ready(db)
            if closing:
                intent = CloseIntent(**{k: plan[k] for k in CloseIntent.model_fields})
                checked, owner = execution_close.plan_close(api, intent, plan)
            else:
                require(plan.get("discipline_version") is not None, discipline.STALE)
                intent = Intent(
                    **{k: plan[k] for k in Intent.model_fields if k in plan}
                )
                intent, budget = discipline.apply(db, api.config, intent)
                checked, owner = api.plan(intent, plan, fixed_budget=budget)
            require(digest(owner) == row["owner"], "账户已变化，请重新预览。")
            check_generation(api.config, row)
            if not closing:
                api.set_leverage(plan)
                check_generation(api.config, row)
            deadline = min(checked["quote_ms"] + 3000, row["expires"], now() + 2000)
            require(
                deadline > now(),
                "平仓报价已过期，请重新预览。"
                if closing
                else "报价已过期。杠杆可能已设置，主单未提交。",
            )
            # An unknown claim must be durable before the first byte of the order.
            db.execute(
                "UPDATE tickets SET status='unknown', dispatched=? WHERE id=?",
                (now(), item.id),
            )
            db.execute("DELETE FROM tickets WHERE status='preview'")
        try:
            result = api.place(plan, deadline)
        except (*FAULTS, HTTPException):
            return {"id": item.id, "status": "unknown", "order_id": None}
        protection = (
            api.protection(plan, submit=True) if result[0] == "accepted" else None
        )
        return save_receipt(item.id, *result, protection)


@app.post(PREFIX + "/receipts")
def recent_receipts(request: Request, item: ReceiptQuery):
    """Owner-bound terminal history. Only exchange call is the read-only identity check."""
    require(item.symbol in SYMBOLS, "请核对合约。")
    with exchange(request) as api:
        owner = digest(api.account()["uid"])
        require(settings() == api.config, "交易配置已变更，请重新读取。")
        with ledger(reading=True) as db:
            records = db.execute(
                """SELECT id,status,dispatched,plan FROM tickets
                   WHERE owner=? AND dispatched IS NOT NULL
                     AND status IN ('accepted','rejected','unknown')
                     AND json_extract(plan,'$.symbol')=?
                   ORDER BY dispatched DESC,id DESC LIMIT 20""",
                (owner, item.symbol),
            ).fetchall()
        items = []
        for row in records:
            plan = json.loads(row["plan"])
            require(plan["id"] == row["id"], "回执不匹配，请重新核实。")
            items.append(
                dict(
                    id=row["id"],
                    status=row["status"],
                    dispatched=row["dispatched"],
                    side=plan["side"],
                    order_type=plan.get("order_type", "market"),
                    quantity=plan["quantity"],
                    price=plan.get("limit_price"),
                    **(
                        {"close_leg": plan["leg"]}
                        if plan.get("action") == "close"
                        else {}
                    ),
                )
            )
        return {"symbol": item.symbol, "items": items}


@app.post(PREFIX + "/receipt")
def recover(request: Request, item: Receipt):
    with exchange(request) as api:
        with ledger() as db:
            row = ticket(db, item.id)
        require(row["status"] != "preview", "此预览尚未提交。")
        require(digest(api.account()["uid"]) == row["owner"], "委托不属于当前账户。")
        plan = json.loads(row["plan"])
        if row["status"] != "unknown":
            if row["status"] == "accepted" and plan.get("action") != "close":
                return save_receipt(
                    item.id,
                    "accepted",
                    row["order_id"],
                    api.protection(plan, submit=False),
                )
            return receipt(row)
        try:
            result = api.lookup(json.loads(row["plan"]))
        except (*FAULTS, HTTPException):
            return receipt(row)
        return save_receipt(item.id, *result, api.protection(plan, submit=False))


def live_ticket(api, ident):
    with ledger(reading=True) as db:
        row = ticket(db, ident)
    require(row["status"] == "accepted" and row["order_id"], "请先核实原委托回执。")
    require(digest(api.account()["uid"]) == row["owner"], "委托不属于当前账户。")
    plan = json.loads(row["plan"])
    require(plan.get("id") == ident, "回执不匹配，请重新核实。")
    return row, plan, api.order_state(plan, row["order_id"])


def cancellation_allowed(api, row, plan, state):
    return (
        state["order_type"] == "limit"
        and state["state"] in ("live", "partially_filled")
        and plan["symbol"] in api.config.symbols
        and digest(api.config.model_dump_json()) == row["generation"]
        and settings() == api.config
    )


@app.post(PREFIX + "/order-status")
def order_status(request: Request, item: Receipt):
    with exchange(request) as api:
        row, plan, state = live_ticket(api, item.id)
        with ledger() as db:
            db.execute(
                "DELETE FROM cancel_reviews WHERE dispatched IS NULL AND (ticket_id=? OR checked<=?)",
                (item.id, now() - EXPIRES_MS),
            )
            pending = db.execute(
                """SELECT state FROM cancel_reviews
                WHERE ticket_id=? AND dispatched IS NOT NULL ORDER BY dispatched DESC LIMIT 1""",
                (item.id,),
            ).fetchone()
            if pending:
                state["cancel"] = pending["state"]
            elif cancellation_allowed(api, row, plan, state):
                review = secrets.token_hex(16)
                db.execute(
                    "INSERT INTO cancel_reviews VALUES(?,?,?,?,'review',NULL)",
                    (review, item.id, state["asof"], state["filled"]),
                )
                state.update(review_id=review, expires_at=state["asof"] + EXPIRES_MS)
        return state


@app.post(PREFIX + "/cancel")
def cancel_order(request: Request, item: Cancel):
    """One human-confirmed cancellation for the remaining size of a local limit order."""
    require(item.confirm, "请明确确认撤销剩余委托。")
    with exchange(request) as api:
        row, plan, state = live_ticket(api, item.id)
        with ledger() as db:
            check = db.execute(
                "SELECT * FROM cancel_reviews WHERE id=? AND ticket_id=?",
                (item.review_id, item.id),
            ).fetchone()
            require(check, "撤单核对已失效，请重新查询。")
            if check["dispatched"] is not None:
                return {"id": item.id, "cancel": check["state"]}
            require(
                cancellation_allowed(api, row, plan, state),
                "委托已结束或权限已变更，请重新查询。",
            )
            require(
                0 <= now() - check["checked"] < EXPIRES_MS
                and check["filled"] == state["filled"],
                "成交量已变化或核对已过期，请重新查询。",
            )
            # Persist the claim before dispatch. No automatic resend on unknown receipts.
            db.execute(
                "UPDATE cancel_reviews SET state='unknown',dispatched=? WHERE id=?",
                (now(), item.review_id),
            )
        try:
            outcome = api.cancel(plan["symbol"], row["order_id"])
        except (*FAULTS, HTTPException):
            return {"id": item.id, "cancel": "unknown"}
        with ledger() as db:
            db.execute(
                "UPDATE cancel_reviews SET state=? WHERE id=?",
                (outcome, item.review_id),
            )
        return {"id": item.id, "cancel": outcome}
