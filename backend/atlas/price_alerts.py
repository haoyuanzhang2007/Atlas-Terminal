"""One-shot contract price alarms based on Binance last-trade prices."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .market import LIMIT_MS, SYMBOLS, MarketSymbol, now
from .store import connect
from .telegram import minute_chart, send_attempt, send_market_alert

router = APIRouter(prefix="/price-alerts")
FIELDS = "id,symbol,target::text,direction,created_at,state,triggered_at,hit_price::text,bark_state"


class PriceAlert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    direction: Literal["up", "down"] | None = None
    target: Decimal = Field(gt=0, max_digits=30, decimal_places=15)


@router.get("")
def monitoring():
    """One snapshot of live boundaries, unexpired watches and recent observed touches."""
    clock = now()
    with connect() as db:
        return db.execute(
            f"""WITH enabled AS (SELECT unnest(%s::text[]) AS symbol),
            active AS (
              SELECT {FIELDS} FROM price_alerts WHERE state='armed' AND symbol IN (SELECT symbol FROM enabled)
            ), history AS (
              SELECT {FIELDS} FROM price_alerts WHERE triggered_at IS NOT NULL AND state <> 'cancelled'
              AND symbol IN (SELECT symbol FROM enabled)
              ORDER BY triggered_at DESC,id LIMIT 40
            ), watched AS (
              SELECT symbol,intent,level,started,until_ms,revision::text FROM monitored_markets
              WHERE (until_ms IS NULL OR until_ms>%s) AND symbol IN (SELECT symbol FROM enabled)
            )
            SELECT %s::bigint AS asof,
              COALESCE((SELECT jsonb_agg(a ORDER BY a.created_at DESC,a.id) FROM active a),'[]') AS active,
              COALESCE((SELECT jsonb_agg(h ORDER BY h.triggered_at DESC,h.id) FROM history h),'[]') AS history,
              COALESCE((SELECT jsonb_agg(w ORDER BY w.started DESC,w.symbol) FROM watched w),'[]') AS watches""",
            (list(SYMBOLS),clock,clock),
        ).fetchone()


@router.get("/{symbol}")
def list_alerts(symbol: MarketSymbol):
    with connect() as db:
        return db.execute(
            f"""SELECT {FIELDS} FROM price_alerts WHERE symbol=%s AND state IN ('armed','queued','sending')
            UNION ALL (SELECT {FIELDS} FROM price_alerts WHERE symbol=%s AND state NOT IN ('armed','queued','sending')
                       ORDER BY created_at DESC,id LIMIT 30)
            ORDER BY created_at DESC,id""",
            (symbol, symbol),
        ).fetchall()


class PriceRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lower: Decimal = Field(gt=0, max_digits=30, decimal_places=15)
    upper: Decimal = Field(gt=0, max_digits=30, decimal_places=15)


@router.put("/{symbol}/range/{group_id}")
def create_range(symbol: MarketSymbol, group_id: UUID, body: PriceRange):
    """Both boundaries commit together. A retry reuses both identifiers."""
    if body.lower >= body.upper:
        raise HTTPException(422, "下界必须小于上界")
    with connect() as db:
        return {
            "symbol": symbol,
            "boundaries": [
                arm_alert(db, symbol, uuid5(group_id, side), value, requested_direction=side, strict=True)
                for side, value in (("down", body.lower), ("up", body.upper))
            ],
        }


def existing(db, symbol, alert_id, target, direction):
    row = db.execute(
        f"SELECT {FIELDS} FROM price_alerts WHERE id=%s", (alert_id,)
    ).fetchone()
    if row and (row["symbol"] != symbol or Decimal(row["target"]) != target):
        raise HTTPException(409, "该预警编号已用于其他设置")
    if row and direction and row["direction"] != direction:
        raise HTTPException(409, "该预警编号已用于其他方向")
    return row


@router.put("/{symbol}/{alert_id}")
def create_alert(symbol: MarketSymbol, alert_id: UUID, body: PriceAlert):
    with connect() as db:
        return arm_alert(
            db, symbol, alert_id, body.target, requested_direction=body.direction
        )


def arm_alert(
    db, symbol, alert_id, target, *, telegram_general=False, requested_direction=None, strict=False
):
    prior = existing(db, symbol, alert_id, target, requested_direction)
    if prior:
        return prior
    # Serialize arming with ticker updates so the next tick sees the new rule.
    quote = db.execute(
        """SELECT ts,received,(payload->>'last')::numeric AS price FROM channels
        WHERE symbol=%s AND name='tickers' FOR SHARE""",
        (symbol,),
    ).fetchone()
    at = now()
    if (
        not quote
        or not quote["price"]
        or not all(
            0 <= at - quote[k] <= LIMIT_MS["tickers"] for k in ("ts", "received")
        )
    ):
        raise HTTPException(409, "最新成交价暂不可用，请等行情更新后重试")
    price = quote["price"]
    direction = "up" if target >= price else "down"
    hit = target == price
    if hit and strict:
        raise HTTPException(409, "区间边界不能等于最新成交价，请重新选择区间")
    if hit and requested_direction:
        direction = requested_direction
    if requested_direction and not hit and direction != requested_direction:
        raise HTTPException(
            409, f"当前成交价为 {price:f} USDT，目标价与指定的涨跌方向不符。"
        )
    row = db.execute(
        f"""INSERT INTO price_alerts(id,symbol,target,direction,created_at,state,triggered_at,hit_price,available_at,telegram_general)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING {FIELDS}""",
        (
            alert_id,
            symbol,
            target,
            direction,
            at,
            "queued" if hit else "armed",
            at if hit else None,
            price if hit else None,
            at,
            telegram_general,
        ),
    ).fetchone()
    if row:
        return row
    prior = existing(db, symbol, alert_id, target, requested_direction)
    if prior:
        return prior
    raise HTTPException(409, "这个价位已有相同方向的预警")


@router.delete("/{symbol}/{alert_id}")
def cancel_alert(symbol: MarketSymbol, alert_id: UUID):
    with connect() as db:
        row = db.execute(
            f"""UPDATE price_alerts SET state='cancelled'
            WHERE id=%s AND symbol=%s AND state IN ('armed','queued','cancelled')
            AND bark_state IS NULL RETURNING {FIELDS}""",
            (alert_id, symbol),
        ).fetchone()
        if row:
            return row
        if db.execute(
            "SELECT 1 FROM price_alerts WHERE id=%s AND symbol=%s", (alert_id, symbol)
        ).fetchone():
            raise HTTPException(409, "预警已进入发送流程，请查看最新状态")
        raise HTTPException(404, "未找到此价格预警")


def price_alert_text(row):
    when = datetime.fromtimestamp(row["triggered_at"] / 1000, ZoneInfo("Asia/Shanghai"))
    direction = "涨至或高于" if row["direction"] == "up" else "跌至或低于"
    return (
        f"{row['symbol']} · 价格到达预警\n"
        f"条件：成交价{direction} {row['target']:f} USDT\n"
        f"触发行情价 {row['hit_price']:f} USDT · {when:%Y-%m-%d %H:%M:%S} 北京时间"
    )


def deliver_price_alert(db, sender):
    at = now()
    db.execute(
        """UPDATE price_alerts SET state='unknown' WHERE state='sending' AND available_at<%s""",
        (at - 60_000,),
    )
    row = db.execute(
        """UPDATE price_alerts SET state='sending',attempts=attempts+1,available_at=%s WHERE id=(
            SELECT id FROM price_alerts WHERE state='queued' AND available_at<=%s
            AND NOT EXISTS (SELECT 1 FROM alert_delivery_gates WHERE destination=%s
                            AND dedupe_key='*' AND allow_after>%s)
            ORDER BY available_at,id LIMIT 1 FOR UPDATE SKIP LOCKED
        ) RETURNING *""",
        (at, at, sender.destination_ref, at),
    ).fetchone()
    if not row:
        return
    chart = minute_chart(db, row["symbol"])
    topic = "general" if row["telegram_general"] else "watched"
    db.commit()
    state, _, retry, mid = send_attempt(
        db,
        sender.destination_ref,
        str(row["id"]),
        row["attempts"],
        at,
        lambda: send_market_alert(sender, topic, price_alert_text(row), chart),
    )
    db.execute(
        """UPDATE price_alerts SET state=%s,available_at=%s,message_id=%s
               WHERE id=%s AND state='sending'""",
        (state, retry, mid, row["id"]),
    )
