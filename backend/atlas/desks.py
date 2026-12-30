from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, FiniteFloat, model_validator

from .event_study import (
    HORIZONS,
    MINUTE,
    effective_time,
    event_class,
    summarize,
    window,
)
from .liquidation import heatmap
from .macro import dashboard
from .market import PRIMARY_SYMBOL, SECONDARY_SYMBOL, MarketSymbol, is_contract_base, now
from .news_topics import peer_label
from .research import relationship
from .store import connect

router = APIRouter()


@router.get("/macro")
def macro():
    with connect() as db:
        return dashboard(db)


@router.get("/market/depth")
def depth(symbol: MarketSymbol):
    with connect() as db:
        return db.execute(
            "SELECT * FROM market_depth WHERE symbol=%s", (symbol,)
        ).fetchone()


@router.get("/market/derivatives")
def derivatives(symbol: MarketSymbol):
    with connect() as db:
        return db.execute(
            """SELECT name,bucket,ts,payload FROM derivative_minutes WHERE symbol=%s AND bucket>=%s
            ORDER BY bucket""",
            (symbol, now() - 6 * 3600000),
        ).fetchall()


@router.get("/market/liquidation-heatmap")
def liquidation_heatmap(
    symbol: MarketSymbol,
    window: Literal["15m", "30m", "1h", "2h", "6h", "24h"] = "6h",
    at: int | None = Query(None, gt=0, le=4102444800000),
):
    clock = now()
    end = (min(at, clock) if at is not None else clock) // MINUTE * MINUTE
    start = (
        end - {"15m": 15, "30m": 30, "1h": 60, "2h": 120, "6h": 360, "24h": 1440}[window] * MINUTE
    )
    with connect() as db:
        rows = db.execute(
            """SELECT m.bucket, (m.payload->>'markPx')::float8 AS mark, (i.payload->>'oi')::float8 AS oi
               FROM derivative_minutes m JOIN derivative_minutes i USING (symbol, bucket)
               WHERE m.symbol=%s AND m.name='mark-price' AND i.name='open-interest'
                 AND m.bucket >= %s AND m.bucket < %s""",
            (symbol, start, end),
        ).fetchall()
    return dict(symbol=symbol, **heatmap(rows, start, end))


@router.get("/events/reaction")
def reaction(symbol: MarketSymbol, at: int = Query(gt=0)):
    start = at // MINUTE * MINUTE
    with connect() as db:
        prices = event_prices(db, symbol, start, -1, 1440)
    asof = now()
    return {
        "symbol": symbol,
        "at": at,
        "returns": {
            str(h): window(prices, start, h, asof).get("change") for h in HORIZONS
        },
    }


def event_prices(db, symbol, start, prior, after):
    rows = db.execute(
        "SELECT ts,c FROM candles WHERE symbol=%s AND closed AND ts BETWEEN %s AND %s",
        (symbol, start + prior * MINUTE, start + (after - 1) * MINUTE),
    )
    return {r["ts"]: r["c"] for r in rows}


@router.get("/events/study")
def event_study(
    source: Literal["Official", "Calendar", "News", "X"],
    event_id: str = Query(min_length=1, max_length=2048),
    symbol: MarketSymbol = PRIMARY_SYMBOL,
):
    asof = now()
    with connect() as db:
        item = db.execute(
            "SELECT * FROM event_items WHERE source=%s AND external_id=%s",
            (source, event_id),
        ).fetchone()
        if not item:
            raise HTTPException(404, "事件不存在")
        if item["symbol"] not in ("MACRO", "SOCIAL", symbol):
            raise HTTPException(422, "标的与事件不匹配")
        at = effective_time(item)
        start = at // MINUTE * MINUTE
        prices = event_prices(db, symbol, start, -1441, 1440)
        category = event_class(item)
        group = peer_label(item["title"]) if source=="News" else category
        if source=="X" and category=="社交动态":
            group=None
        cutoff = min(start,asof)
        prior = db.execute(
            """SELECT title,source,external_id AS id,author,scheduled,published,received FROM event_items
             WHERE source=%s AND author IS NOT DISTINCT FROM %s AND symbol=%s
             AND coalesce(scheduled,published)<%s AND received<%s AND external_id<>%s
             ORDER BY coalesce(scheduled,published) DESC, external_id LIMIT 480""",
            (source, item["author"], item["symbol"], cutoff, cutoff, event_id),
        ).fetchall() if group else []
        # Keep the latest eligible release in each minute. Related summaries
        # from the same minute do not get separate votes in the percentile.
        chosen={}
        for record in prior:
            key=peer_label(record["title"]) if source=="News" else event_class(record)
            if key!=group:
                continue
            moment=effective_time(record)//MINUTE*MINUTE
            chosen.setdefault(moment,record)
            if len(chosen)>=20:
                break
        times=list(chosen)
        samples = {t: {} for t in times}
        if times:
            for row in db.execute(
                """SELECT event_at, c.ts, c.c FROM unnest(%s::bigint[]) event_at
                   JOIN candles c ON c.symbol=%s AND c.closed
                   AND c.ts BETWEEN event_at-60000 AND least(event_at+1439*60000,%s)
                   AND c.received<=%s""",
                (times, symbol, min(start, asof) - MINUTE, asof),
            ):
                samples[row["event_at"]][row["ts"]] = row["c"]
        peers = list(samples.items())
    return dict(
        symbol=symbol,
        at=at,
        asof=asof,
        category=category,
        comparison=group,
        examples=[
            {"at":effective_time(row),"source":row["source"],"id":row["id"],"title":row["title"][:160]}
            for row in list(chosen.values())[:5]
        ],
        **summarize(prices, at, asof, peers),
    )


@router.get("/cross-asset")
def cross(window: int = Query(120, ge=30, le=1440)):
    with connect() as db:
        rows = db.execute(
            """SELECT ts,symbol,c,closed FROM candles WHERE closed AND symbol IN (%s,%s) AND ts >=
            (SELECT max(ts) FROM candles WHERE closed AND symbol IN (%s,%s))-%s ORDER BY ts""",
            (PRIMARY_SYMBOL, SECONDARY_SYMBOL, PRIMARY_SYMBOL, SECONDARY_SYMBOL, MINUTE * (window + 120)),
        ).fetchall()
    return relationship(rows, window)


class Settings(BaseModel):
    equity: FiniteFloat = Field(gt=0, le=1e15)
    risk_pct: FiniteFloat = Field(gt=0, le=100)
    daily_pct: FiniteFloat = Field(gt=0, le=100)
    daily_loss: FiniteFloat = Field(ge=0, le=1e15)
    loss_streak: int | None = Field(default=None, ge=0, le=1000000)
    gross_cap: FiniteFloat | None = Field(default=None, gt=0, le=1e16)
    side_cap: FiniteFloat | None = Field(default=None, gt=0, le=1e16)
    streak_cap: int | None = Field(default=None, ge=1, le=1000000)
    cooldown_until: int | None = Field(default=None, ge=0)


class Position(BaseModel):
    symbol: MarketSymbol
    side: Literal["long", "short"]
    contracts: FiniteFloat = Field(gt=0, le=1e14)
    entry: FiniteFloat = Field(gt=0, le=1e12)
    stop: FiniteFloat = Field(gt=0, le=1e12)
    note: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def protective_stop(self):
        if (self.entry - self.stop) * (1 if self.side == "long" else -1) <= 0:
            raise ValueError("止损须位于风险方向")
        return self


def audit(db, action, record):
    db.execute(
        "INSERT INTO risk_audit(at,action,record) VALUES(%s,%s,%s)",
        (now(), action, Jsonb(record)),
    )


@router.put("/risk/settings")
def settings(s: Settings):
    with connect() as db:
        db.execute(
            """INSERT INTO risk_settings(id,equity,risk_pct,daily_pct,cooldown_until,daily_loss,discipline)
            VALUES(TRUE,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET equity=excluded.equity,risk_pct=excluded.risk_pct,
            daily_pct=excluded.daily_pct,cooldown_until=excluded.cooldown_until,daily_loss=excluded.daily_loss,loss_day=excluded.loss_day,
            discipline=risk_settings.discipline || excluded.discipline""",
            (
                s.equity,
                s.risk_pct,
                s.daily_pct,
                s.cooldown_until,
                s.daily_loss,
                Jsonb(
                    s.model_dump(
                        exclude_unset=True,
                        include={"loss_streak", "gross_cap", "side_cap", "streak_cap"},
                    )
                ),
            ),
        )
        audit(db, "settings", s.model_dump())
    return {"ok": True}


@router.put("/risk/positions/{key}")
def save_position(key: UUID, p: Position):
    from decimal import Decimal

    with connect() as db:
        row = db.execute(
            "SELECT payload FROM channels WHERE symbol=%s AND name='instruments'",
            (p.symbol,),
        ).fetchone()
        if not row or not row["payload"].get("lotSz"):
            raise HTTPException(409, "合约规格待更新")
        if Decimal(str(p.contracts)) % Decimal(row["payload"]["lotSz"]):
            raise HTTPException(422, "数量须为合约步长的整倍数")
        at = now()
        result = db.execute(
            """INSERT INTO position_notes VALUES(%s,%s,%s,%s,%s,%s,%s,%s,FALSE) ON CONFLICT(id) DO UPDATE
            SET symbol=excluded.symbol,side=excluded.side,contracts=excluded.contracts,entry=excluded.entry,stop=excluded.stop,
            note=excluded.note,updated=excluded.updated WHERE NOT position_notes.archived""",
            (key, p.symbol, p.side, p.contracts, p.entry, p.stop, p.note, at),
        )
        if not result.rowcount:
            raise HTTPException(409, "此记录已归档")
        audit(db, "position.save", dict(id=str(key), **p.model_dump()))
    return {"ok": True}


@router.delete("/risk/positions/{key}")
def archive(key: UUID):
    with connect() as db:
        row = db.execute(
            "UPDATE position_notes SET archived=TRUE,updated=%s WHERE id=%s AND NOT archived",
            (now(), key),
        )
        if row.rowcount:
            audit(db, "position.archive", {"id": str(key)})
    return {"ok": True}


@router.get("/risk")
def risk():
    with connect() as db:
        settings = db.execute(
            "SELECT *, (loss_day=(now() AT TIME ZONE 'UTC')::date) AS today FROM risk_settings"
        ).fetchone()
        if settings and not settings["today"]:
            settings["daily_loss"] = 0
        if settings:
            settings.update(settings.pop("discipline"))
        at = now()
        calendar = db.execute(
            """SELECT title,scheduled,url,author FROM event_items WHERE source='Calendar' AND scheduled BETWEEN %s AND %s ORDER BY scheduled LIMIT 30""",
            (at - 30 * MINUTE, at + 1440 * MINUTE),
        ).fetchall()
        positions = db.execute("""SELECT p.*,m.payload->>'markPx' AS mark,m.ts AS mark_at,
            i.payload->>'ctVal' AS multiplier,i.payload->>'ctValCcy' AS base FROM position_notes p
            LEFT JOIN channels m ON m.symbol=p.symbol AND m.name='mark-price'
            LEFT JOIN channels i ON i.symbol=p.symbol AND i.name='instruments' WHERE NOT archived ORDER BY p.updated DESC""").fetchall()
        history = db.execute(
            "SELECT * FROM risk_audit ORDER BY id DESC LIMIT 60"
        ).fetchall()
    for p in positions:
        p.update(pnl=None, exposure=None, at_risk=None)
        if p["multiplier"] and is_contract_base(p["symbol"], p["base"]):
            units = float(p["contracts"]) * float(p["multiplier"])
            entry, stop = float(p["entry"]), float(p["stop"])
            p["at_risk"] = units * abs(entry - stop)
            if p["mark"] and now() - p["mark_at"] < 30000:
                direction = 1 if p["side"] == "long" else -1
                p["exposure"] = units * float(p["mark"]) * direction
                p["pnl"] = units * (float(p["mark"]) - entry) * direction
    return {
        "settings": settings,
        "positions": positions,
        "history": history,
        "calendar": calendar,
        "asof": at,
    }
