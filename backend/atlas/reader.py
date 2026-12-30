"""Private, versioned reading preferences for the single-owner event desk."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .market import MarketSymbol, now
from .status import MODE
from .reader_pool import read as read_info
from .store import connect

router = APIRouter()
Source = Literal["News", "X", "Official", "Calendar"]
EventId = Annotated[str, Field(min_length=1, max_length=2048, pattern=r"^[^\x00]+$")]
Term = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[^\x00]+$")]
Version = Annotated[int, Field(strict=True, ge=0, le=9_007_199_254_740_990)]


def available(demo):
    if MODE != "binance" and not (demo and MODE == "fixture"):
        raise HTTPException(404, "请在已连接的事件中心打开")


def owner(req):
    if req.headers.get("sec-fetch-site") != "same-origin":
        raise HTTPException(403, "请从本地终端打开阅读记录")


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: Version
    checkpoint: int = Field(strict=True, ge=0, le=4_102_444_800_000)
    terms: list[Term] = Field(max_length=12)
    authors: list[Term] = Field(max_length=24)
    symbols: list[MarketSymbol] = Field(max_length=32)

    @field_validator("terms", "authors", "symbols")
    @classmethod
    def normalized(cls, values, info):
        result = {}
        for raw in values:
            clean = raw.strip()
            if info.field_name == "authors":
                clean = clean.lstrip("@").strip()
            if not clean or (info.field_name == "terms" and len(clean) < 2):
                raise ValueError("每个关键词至少 2 个字符，不能留空")
            result.setdefault(clean.casefold(), clean)
        return list(result.values())


class Bookmark(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Source
    event_id: EventId
    revision: Version
    saved: bool = Field(strict=True)
    note: str = Field(max_length=1200, pattern=r"^[^\x00]*$")


def profile_row(db):
    return db.execute(
        "SELECT revision,checkpoint,terms,authors,symbols FROM reader_profile WHERE singleton"
    ).fetchone()


@router.get("/profile")
def profile(request: Request, demo: bool = False):
    available(demo)
    owner(request)
    with read_info(connect) as db:
        return profile_row(db)


def conflict():
    return HTTPException(409, "另一个窗口已更新，已保留本地草稿。请先核对最新版本。")


@router.put("/profile")
def update_profile(request: Request, change: Profile, demo: bool = False):
    available(demo)
    owner(request)
    if change.checkpoint > now():
        raise HTTPException(422, "阅读进度不能指向未来")
    with connect() as db:
        result = db.execute(
            """UPDATE reader_profile SET revision=revision+1, checkpoint=%s,terms=%s,authors=%s,symbols=%s
               WHERE singleton AND revision=%s
               RETURNING revision,checkpoint,terms,authors,symbols""",
            (
                change.checkpoint,
                change.terms,
                change.authors,
                change.symbols,
                change.revision,
            ),
        ).fetchone()
        if not result:
            raise conflict()
        return result


@router.get("/mark")
def mark(request: Request, source: Source, event_id: EventId, demo: bool = False):
    available(demo)
    owner(request)
    with read_info(connect) as db:
        return db.execute(
            """SELECT revision,saved,note,updated FROM reader_marks
               WHERE source=%s AND external_id=%s""",
            (source, event_id),
        ).fetchone() or {"revision": 0, "saved": False, "note": "", "updated": None}


@router.put("/mark")
def save_mark(request: Request, change: Bookmark, demo: bool = False):
    available(demo)
    owner(request)
    note = change.note.strip()
    if note and not change.saved:
        raise HTTPException(422, "请先保存笔记或明确清空后移除")
    with connect() as db:
        key = (change.source, change.event_id)
        if not db.execute(
            "SELECT 1 FROM event_items WHERE source=%s AND external_id=%s FOR KEY SHARE",
            key,
        ).fetchone():
            raise HTTPException(404, "原消息已不在存档中")
        args = (change.saved, note, now(), *key)
        if change.revision == 0:
            row = db.execute(
                """INSERT INTO reader_marks(saved,note,updated,source,external_id,revision)
                   VALUES (%s,%s,%s,%s,%s,1) ON CONFLICT DO NOTHING
                   RETURNING revision,saved,note,updated""",
                args,
            ).fetchone()
        else:
            row = db.execute(
                """UPDATE reader_marks SET saved=%s,note=%s,updated=%s,revision=revision+1
                   WHERE source=%s AND external_id=%s AND revision=%s
                   RETURNING revision,saved,note,updated""",
                (*args, change.revision),
            ).fetchone()
        if not row:
            raise conflict()
        return row
