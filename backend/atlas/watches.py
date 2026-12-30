"""Server-side watch preferences used by the contract terminal and alert worker."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .market import SYMBOLS, now
from .store import connect

router = APIRouter(prefix="/watches")
FIELDS = "symbol,intent,level,started,until_ms,revision"


class Watch(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    intent: Literal["up", "down", "either"]
    level: float | None = Field(default=None, gt=0)
    until_ms: int | None = None
    expected_revision: int | None = Field(default=None,ge=0,le=2**63-1)


def known(symbol):
    if symbol not in SYMBOLS:
        raise HTTPException(404, "未知合约")


@router.get("/{symbol}")
def read_watch(symbol: str):
    known(symbol)
    with connect() as db:
        row = db.execute(
            f"SELECT {FIELDS} FROM monitored_markets WHERE symbol=%s AND (until_ms IS NULL OR until_ms>%s)",
            (symbol, now()),
        ).fetchone()
        latest = (
            db.execute(
                """SELECT p.at,p.detail,q.state FROM previews p LEFT JOIN telegram_queue q ON q.event_id=p.id
            WHERE p.symbol=%s AND p.features ? 'watch_revision' AND p.features->>'watch_revision'=%s ORDER BY p.at DESC LIMIT 1""",
                (symbol, str(row["revision"])),
            ).fetchone()
            if row
            else None
        )
    return {"watch": row, "latest": latest}


@router.put("/{symbol}")
def save_watch(symbol: str, body: Watch):
    known(symbol)
    ts = now()
    if body.until_ms is not None and not ts < body.until_ms <= 253402300799000:
        raise HTTPException(422, "结束时间须在未来")
    with connect() as db:
        if body.expected_revision:
            current = db.execute(
                """SELECT revision FROM monitored_markets WHERE symbol=%s
                AND (until_ms IS NULL OR until_ms>%s) FOR UPDATE""",
                (symbol,ts),
            ).fetchone()
            if not current or current["revision"] != body.expected_revision:
                raise HTTPException(409, "监控已变化，请刷新后确认")
        row = db.execute(
            f"""INSERT INTO monitored_markets(symbol,intent,level,started,until_ms) VALUES(%s,%s,%s,%s,%s)
            ON CONFLICT(symbol) DO UPDATE SET intent=excluded.intent,level=excluded.level,started=excluded.started,
            until_ms=excluded.until_ms,revision=excluded.revision,episodes='{{}}'
            WHERE (%s::bigint IS DISTINCT FROM 0 OR monitored_markets.until_ms <= %s)
            AND (monitored_markets.intent,monitored_markets.level,monitored_markets.until_ms) IS DISTINCT FROM
                  (excluded.intent,excluded.level,excluded.until_ms)
            RETURNING {FIELDS}""",
            (symbol, body.intent, body.level, ts, body.until_ms, body.expected_revision,ts),
        ).fetchone()
        if not row:
            if body.expected_revision == 0:
                raise HTTPException(409, "已有重点监控，请刷新后确认")
            row = db.execute(
                f"SELECT {FIELDS} FROM monitored_markets WHERE symbol=%s", (symbol,)
            ).fetchone()
    return {"watch": row}


@router.delete("/{symbol}")
def stop_watch(symbol: str, revision: int | None = None):
    known(symbol)
    if revision is not None and not 0 < revision <= 2**63-1:
        raise HTTPException(422, "监控版本无效")
    with connect() as db:
        deleted = db.execute(
            "DELETE FROM monitored_markets WHERE symbol=%s AND (%s::bigint IS NULL OR revision=%s::bigint)",
            (symbol,revision,revision),
        )
        if revision is not None and not deleted.rowcount:
            raise HTTPException(409, "监控已变化，请刷新后确认")
    return {"watch": None}
