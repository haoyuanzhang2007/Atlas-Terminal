"""Single-owner workspace presets. The main router applies same-origin write checks."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StringConstraints

from .market import MarketSymbol
from .store import connect

router = APIRouter(prefix="/workspace/layouts")
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)
]


Overlay = Literal[
    "custom_ema",
    "custom_sma",
    "vwap20",
    "boll",
    "custom_wma",
    "donchian",
    "keltner",
    "ma_stack",
    "bbi",
    "envelope",
    "sar",
]
Oscillator = Literal[
    "rsi14",
    "macd",
    "atr14",
    "adx14",
    "stoch",
    "cci20",
    "rvol20",
    "roc",
    "vol",
    "kdj",
    "wr",
    "mfi",
    "dmi",
    "mom",
    "obv",
    "adl",
    "bias",
    "bbw",
    "percent_b",
    "stoch_rsi",
]
Period = Annotated[int, Field(ge=2, le=100, strict=True)]
Curve = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,29}$")]


class Stroke(BaseModel):
    color: str = Field(pattern="^#[0-9a-fA-F]{6}$")
    width: Literal[1, 2, 3]
    pattern: Literal["solid", "dash", "dot"]
    hidden: bool = False


class ChartOptions(BaseModel):
    period: int = Field(default=20, ge=2, le=100)
    overlay: Overlay | Literal[""] = ""
    moreOverlays: list[Overlay] = Field(default_factory=list, max_length=5)
    oscillator: Oscillator | Literal[""] = ""
    moreOscillators: list[Oscillator] = Field(default_factory=list, max_length=5)
    markers: bool = False
    signals: bool = False
    ma: bool = True
    maPeriods: tuple[Period, Period, Period] = (5, 10, 20)
    volume: bool = True
    volumeOpacity: int = Field(default=50, ge=10, le=100, strict=True)
    styles: dict[Curve, Stroke] = Field(default_factory=dict, max_length=96)


class Layout(BaseModel):
    name: Name
    page: Literal["overview", "chart", "events", "cross", "risk", "status"]
    symbol: MarketSymbol
    frame: Literal["1s", "1m", "5m", "15m", "1h", "4h", "1d"]
    width: int = Field(ge=200, le=600)
    side: bool
    light: bool
    study: ChartOptions = Field(default_factory=ChartOptions)
    split: Literal["columns", "rows"] = "columns"


def list_rows(db):
    return [
        dict(
            r["config"],
            page="risk" if r["config"]["page"] == "replay" else r["config"]["page"],
            is_default=r["is_default"],
        )
        for r in db.execute(
            "SELECT config,is_default FROM workspace_layouts WHERE NOT removed ORDER BY name"
        )
    ]


@router.get("")
def layouts():
    with connect() as db:
        return list_rows(db)


@router.put("")
def put(layout: Layout):
    with connect() as db:
        db.execute(
            """INSERT INTO workspace_layouts(name,config) VALUES(%s,%s) ON CONFLICT(name) DO UPDATE
                SET config=excluded.config, removed=false""",
            (layout.name, Jsonb(layout.model_dump())),
        )
        return list_rows(db)


@router.post("/import")
def import_old(layouts: list[Layout]):
    with connect() as db, db.cursor() as cur:
        cur.executemany(
            "INSERT INTO workspace_layouts(name,config) VALUES(%s,%s) ON CONFLICT DO NOTHING",
            [(l.name, Jsonb(l.model_dump())) for l in layouts],
        )
        return list_rows(db)


@router.delete("")
def remove(name: Name):
    with connect() as db:
        db.execute(
            "UPDATE workspace_layouts SET removed=true,is_default=false WHERE name=%s",
            (name,),
        )
        return list_rows(db)


@router.put("/default")
def default(name: str | None = Query(None, min_length=1, max_length=40)):
    with connect() as db:
        db.execute("LOCK TABLE workspace_layouts IN SHARE ROW EXCLUSIVE MODE")
        db.execute("UPDATE workspace_layouts SET is_default=false WHERE is_default")
        if (
            name
            and not db.execute(
                "UPDATE workspace_layouts SET is_default=true WHERE name=%s AND NOT removed",
                (name,),
            ).rowcount
        ):
            raise HTTPException(404, "布局不存在")
        return list_rows(db)
