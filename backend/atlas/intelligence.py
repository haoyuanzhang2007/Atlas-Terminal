"""Time-bounded information desk. All event content is untrusted public data."""

from collections import defaultdict
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import (
    arrival_filters,
    digest_archive,
    news_watch,
    reader,
    trader_desk,
    wire_timing,
    x_navigation,
)
from .event_study import HORIZONS, effective_time, event_class, window
from .market import PRIMARY_SYMBOL, MINUTE, SYMBOLS, MarketSymbol, now
from .public_events import COLUMNS as _SELECT
from .public_events import annotate
from .reader import EventId, Source, available, owner
from .reader_pool import read as read_info
from .store import connect

router = APIRouter(prefix="/intelligence")
router.include_router(reader.router)
router.include_router(digest_archive.router)
router.include_router(trader_desk.router)
HOUR = 60 * MINUTE
MAX_STAMP = 4_102_444_800_000
Stamp = Annotated[int, Field(ge=0, le=MAX_STAMP)]
Direction = Literal["利好", "利空", "中性", "暂不明确"]
_RELATED = news_watch.LINKED
_DIRECT = "(e.source='X' AND e.external_id=ANY(%(direct_ids)s::text[]))"
_LINKS = f"(({_RELATED}) OR {_DIRECT})"
_MAJOR = news_watch.MAJOR
_PENDING = news_watch.PENDING
_ACTIVE = "e.source IN ('News','X','Official','Calendar')"
_FROM = " FROM event_items e LEFT JOIN event_ai a USING(source,external_id)"
# Never extract a.detail for X. It can hold non-public processing context.
SEARCH_TEXT = """concat_ws(E'\\n',e.title,e.author,a.result->>'summary',
    CASE WHEN e.source='News' THEN a.detail END,
    a.result->'quote'->>'text',
    CASE WHEN jsonb_typeof(a.result->'transcripts')='array' THEN
      (SELECT string_agg(transcript,E'\\n') FROM jsonb_array_elements_text(a.result->'transcripts') transcript) END)"""
_EXCERPT = """,CASE WHEN e.source='News' THEN a.detail END AS body,
                a.result->'transcripts' AS transcripts,a.result->'quote'->>'text' AS quote"""


class FeedQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field(default="", max_length=80)
    author: str = Field(default="", max_length=80)
    source: Source | None = None
    feed: arrival_filters.Provider | None = None
    lag: arrival_filters.Lag = "all"
    symbol: MarketSymbol | None = None
    direction: Direction | None = None
    priority: Literal[
        "all", "major", "linked", "direct", "pending", "uncertain", "image",
        "news_focus", "news_lowered", "news_unclear", "news_unverified",
    ] = "all"
    view: Literal["all", "saved", "following"] = "all"
    since: Stamp = 0
    asof: Stamp | None = None
    cursor: str = Field(default="", max_length=2200)
    limit: int = Field(default=40, ge=1, le=60)
    demo: bool = False

    @field_validator("q", "cursor", "author")
    @classmethod
    def clean(cls, value, info):
        if "\0" in value:
            raise ValueError("检索条件无效")
        if info.field_name != "cursor":
            value = value.strip()
        if info.field_name == "q" and len(value) == 1:
            raise ValueError("请至少输入 2 个字符")
        return value


def snapshot(db):
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    db.execute("SET LOCAL statement_timeout='3000ms'")


def cutoff(value):
    stamp = now()
    return stamp if value is None else min(value, stamp)


def excerpt(row, words):
    parts = [
        ("标题", row["title"]),
        ("来源", row.get("author")),
        ("摘要", (row["ai"] or {}).get("summary")),
        ("正文", row.pop("body", None)),
        ("引用", row.pop("quote", None)),
    ]
    parts.extend(
        (f"图片 {i}", x) for i, x in enumerate(row.pop("transcripts", None) or [], 1)
    )
    for label, text in parts:
        if not text or not isinstance(text, str):
            continue
        lower = text.lower()
        for word in words:
            position = lower.find(word.lower())
            if position < 0:
                continue
            lo, hi = max(0, position - 34), position + len(word) + 72
            return {
                "field": label,
                "text": ("…" if lo else "")
                + text[lo:hi]
                + ("…" if hi < len(text) else ""),
                "term": word,
            }
    return None


def enrich(db, items, words=(), *, refs=None):
    if not items:
        return items
    catalog = db.execute("SELECT * FROM event_entity_registry ORDER BY id").fetchall()
    for e in items:
        if words:
            e["match"] = excerpt(e, words)
    # Group only a bounded page. The same publication URL or matching title
    # does not count as independent corroboration.
    x_navigation.attach(db, items, refs=refs)
    annotate(items, catalog)
    for e in items:
        e["category"] = event_class(e)
        if len(e["title"]) > 480:
            e["title"] = e["title"][:479].rstrip() + "…"
        for report in e["reports"]:
            if len(report["title"]) > 240:
                report["title"] = report["title"][:239].rstrip() + "…"
    return items


def filter_sql(options, profile, until, direct=None):
    where = [_ACTIVE, news_watch.editorial(), "e.received>%(since)s AND e.received<=%(until)s"]
    where.extend(arrival_filters.where(options))
    args = {"since": options.since, "until": until, "take": options.limit + 1}
    direct = direct or {}
    args["direct_ids"] = x_navigation.matching(direct, [options.symbol] if options.symbol else None)
    joins = _FROM
    words = []
    if options.view == "saved":
        joins += " JOIN reader_marks m USING(source,external_id)"
        where.append("m.saved")
    if options.view == "following":
        args.update(
            terms=[s.lower() for s in profile["terms"]],
            authors=[a.lower() for a in profile["authors"]],
            symbols=profile["symbols"],
            followed_post_ids=x_navigation.matching(direct, profile["symbols"]),
        )
        words = profile["terms"]
        tests = [
            "lower(e.author)=ANY(%(authors)s::text[])",
            "e.symbol=ANY(%(symbols)s::text[])",
            "a.result->'links' ?| %(symbols)s::text[]",
            "(e.source='X' AND e.external_id=ANY(%(followed_post_ids)s::text[]))",
        ]
        if words:
            # Construct the searchable text once per row, not per keyword.
            tests.append(f"""EXISTS (SELECT 1 FROM unnest(ARRAY[lower({SEARCH_TEXT})]) haystack,
                               unnest(%(terms)s::text[]) term WHERE strpos(haystack,term)>0)""")
        where.append(
            "(" + " OR ".join(tests) + ")"
            if any(profile[k] for k in ["terms", "authors", "symbols"])
            else "false"
        )
    if options.source:
        args["source"] = options.source
        where.append("e.source=%(source)s")
    if options.author:
        args["author"] = options.author.lstrip("@")
        where.append("lower(e.author)=lower(%(author)s)")
    if options.symbol:
        args["symbol"] = options.symbol
        where.append(f"(a.result->'links' ? %(symbol)s OR e.symbol=%(symbol)s OR {_DIRECT})")
    if options.direction:
        args["direction"] = options.direction
        if options.symbol:
            where.append(
                "(a.result->'links' ? %(symbol)s AND a.result->'impacts'->(%(symbol)s::text)->>'direction'=%(direction)s)"
            )
        else:
            where.append("""EXISTS(SELECT 1 FROM jsonb_each(a.result->'impacts') d
                          WHERE d.value->>'direction'=%(direction)s AND a.result->'links' ? d.key)""")
    if options.priority != "all":
        where.append(
            {
                "major": _MAJOR,
                "linked": _LINKS,
                "direct": _DIRECT,
                "pending": _PENDING,
                "uncertain": "(a.result->'quality'->>'uncertain')::int>0",
                "image": "jsonb_array_length(a.result->'transcripts')>0",
                **news_watch.ARCHIVE,
            }[options.priority]
        )
    if options.q:
        args["q"] = options.q
        words = [options.q]
        where.append(f"strpos(lower({SEARCH_TEXT}),lower(%(q)s))>0")
    return joins + " WHERE " + " AND ".join(where), args, words


def parse_cursor(token, since, until):
    try:
        raw, source, identity = token.split(":", 2)
        stamp = int(raw)
    except (ValueError, TypeError):
        raise HTTPException(422, "无效的分页位置") from None
    if not (
        since < stamp <= until
        and source in ("News", "X", "Official", "Calendar")
        and identity
    ):
        raise HTTPException(422, "分页位置超出时间段")
    return stamp, source, identity


@router.get("/stream")
def stream(request: Request, options: Annotated[FeedQuery, Query()]):
    available(options.demo)
    if options.view != "all":
        owner(request)
    until = cutoff(options.asof)
    if options.since > until or (options.cursor and not options.asof):
        raise HTTPException(422, "请检查检索起止时间与分页位置")
    with read_info(connect) as db:
        snapshot(db)
        profile = reader.profile_row(db) if options.view == "following" else None
        needs_refs = options.source in (None, "X") and options.feed in (None, "X") and (
            options.symbol or options.priority in ("linked", "direct")
            or (profile and profile["symbols"])
        )
        refs = x_navigation.direct(db, since=options.since, until=until) if needs_refs else {}
        conditions, args, words = filter_sql(options, profile, until, refs)
        total = None
        if options.cursor:
            stamp, channel, ident = parse_cursor(options.cursor, options.since, until)
            conditions += " AND (e.received,e.source,e.external_id)<(%(at)s,%(channel)s,%(ident)s)"
            args.update(at=stamp, channel=channel, ident=ident)
        select = _SELECT + (_EXCERPT if words else "")
        if options.cursor:
            rows = db.execute(
                "SELECT "
                + select
                + conditions
                + " ORDER BY e.received DESC,e.source DESC,e.external_id DESC LIMIT %(take)s",
                args,
            ).fetchall()
        else:
            # Share one scan between exact counts and the first page. Only
            # fetch wide text, excerpts and entity metadata for visible keys.
            rows = db.execute(
                "WITH page AS (SELECT e.received,e.source,e.external_id,count(*) OVER() AS hits"
                + conditions
                + " ORDER BY e.received DESC,e.source DESC,e.external_id DESC LIMIT %(take)s)"
                + " SELECT p.hits,"
                + select
                + """ FROM page p JOIN event_items e USING(source,external_id)
                    LEFT JOIN event_ai a USING(source,external_id)
                    ORDER BY e.received DESC,e.source DESC,e.external_id DESC""",
                args,
            ).fetchall()
            total = rows[0]["hits"] if rows else 0
            for row in rows:
                del row["hits"]
        items = enrich(db, rows[: options.limit], words, refs=refs if needs_refs else None)
    cursor = None
    if len(rows) > len(items):
        last = items[-1]
        cursor = f"{last['received']}:{last['source']}:{last['id']}"
    return {
        "items": items,
        "since": options.since,
        "asof": until,
        "total": total,
        "next": cursor,
    }


def period_moves(db, since, until):
    # Expand the leading partial minute only for the event study. Session
    # moves instead use complete one-minute bars wholly inside the window.
    first = ((since + MINUTE - 1) // MINUTE) * MINUTE
    end = until // MINUTE * MINUTE
    need = max(0, (end - first) // MINUTE)
    by = {}
    if need:
        by = {
            r["symbol"]: r
            for r in db.execute(
                """
            SELECT symbol,count(*) AS bars,
                   max(o) FILTER (WHERE ts=%(start)s) AS first,
                   max(c) FILTER (WHERE ts=%(last)s) AS last,min(l) AS low,max(h) AS high
            FROM candles WHERE symbol=ANY(%(symbols)s::text[])
            AND ts>=%(start)s AND ts<=%(last)s AND ts %% 60000=0 AND closed
            AND c>0 AND o>0 AND l>0 AND h>0
            GROUP BY symbol""",
                {"symbols": list(SYMBOLS), "start": first, "last": end - MINUTE},
            )
        }
    rows = []
    for symbol in SYMBOLS:
        row = by.get(symbol) or {}
        complete = bool(
            need and row.get("bars") == need and row.get("first") and row.get("last")
        )
        rows.append(
            {
                "symbol": symbol,
                "state": "complete" if complete else "missing" if need else "pending",
                "bars": row.get("bars", 0),
                "change": 100 * (row["last"] / row["first"] - 1) if complete else None,
                "high": row["high"] if complete else None,
                "low": row["low"] if complete else None,
                "first": row["first"] if complete else None,
                "last": row["last"] if complete else None,
            }
        )
    return {"start": first, "end": end, "expected": need, "items": rows}


def briefing(db, start, end):
    direct = x_navigation.direct(db, since=start, until=end)
    args = {
        "direct_ids": list(direct),
        "start": start,
        "end": end,
        "expiry": end + 7 * 24 * HOUR,
        "symbols": list(SYMBOLS),
    }
    where = (
        _FROM
        + f""" WHERE e.source IN ('News','X','Official') AND {news_watch.editorial()} AND
           e.received>%(start)s AND e.received<=%(end)s AND e.scheduled IS NULL"""
    )
    sources = db.execute(
        f"""SELECT e.source,e.author,count(*) AS total,
        count(*) FILTER (WHERE {_MAJOR}) AS major, count(*) FILTER (WHERE {_LINKS}) AS linked,
        count(*) FILTER (WHERE {_PENDING}) AS pending,
        count(*) FILTER (WHERE jsonb_array_length(a.result->'transcripts')>0) AS images,
        max(e.received) AS latest"""
        + where
        + " GROUP BY e.source,e.author ORDER BY total DESC,e.source,e.author",
        args,
    ).fetchall()
    totals = {
        k: sum(x[k] for x in sources)
        for k in ("total", "major", "linked", "pending", "images")
    }
    links = db.execute(
        """SELECT symbol_id AS symbol,count(*) AS total,
            count(*) FILTER (WHERE a.result->'links' ? symbol_id AND a.result->'impacts'->symbol_id->>'direction'='利好') AS positive,
            count(*) FILTER (WHERE a.result->'links' ? symbol_id AND a.result->'impacts'->symbol_id->>'direction'='利空') AS negative
        """
        + where.replace(
            " WHERE ",
            """ CROSS JOIN LATERAL jsonb_object_keys(
                CASE WHEN jsonb_typeof(a.result->'links')='object' THEN a.result->'links' ELSE '{}'::jsonb END
                || CASE WHEN e.source='X' THEN coalesce(%(direct_map)s::jsonb->e.external_id,'{}'::jsonb)
                   ELSE '{}'::jsonb END) symbol_id WHERE """,
        )
        + " AND symbol_id=ANY(%(symbols)s::text[]) GROUP BY symbol_id ORDER BY total DESC,symbol_id",
        {**args, "direct_map": Jsonb({key:dict.fromkeys(refs,True) for key,refs in direct.items()})},
    ).fetchall()
    # Reserve space for X and official sources even on news-heavy days.
    rows = db.execute(
        f"""WITH ranked AS (
        SELECT e.source,e.external_id,e.received,
            CASE WHEN {_MAJOR} THEN 50
                 WHEN e.source='Official' THEN 35
                 WHEN a.result->>'score'='3' THEN 30
                 WHEN {_LINKS} THEN 25 WHEN e.source='X' THEN 20 ELSE 10 END AS tier,
            coalesce((a.result->>'score')::int,0) AS score
        {where}
    ), ranked_source AS (
        SELECT *, row_number() OVER (PARTITION BY source ORDER BY tier DESC,score DESC,received DESC,external_id) AS rn FROM ranked
    ), picked AS (
        SELECT * FROM ranked_source
        ORDER BY (rn<=3) DESC,tier DESC,score DESC,received DESC,source,external_id LIMIT 18
    ) SELECT {_SELECT}
      FROM picked p JOIN event_items e USING(source,external_id) LEFT JOIN event_ai a USING(source,external_id)
      ORDER BY p.tier DESC,p.score DESC,e.received DESC,e.source,e.external_id""",
        args,
    ).fetchall()
    upcoming = db.execute(
        "SELECT "
        + _SELECT
        + _FROM
        + """
        WHERE e.source='Calendar' AND e.scheduled>%(end)s AND e.scheduled<=%(expiry)s
        AND e.received<=%(end)s ORDER BY e.scheduled,e.external_id LIMIT 48""",
        args,
    ).fetchall()
    return {
        "since": start,
        "asof": end,
        "totals": totals,
        "sources": sources,
        "links": links,
        "items": enrich(db, rows, refs=direct),
        "upcoming": enrich(db, upcoming),
        "moves": period_moves(db, start, end),
    }


@router.get("/brief")
def brief(
    since: Stamp | None = None,
    hours: Annotated[int, Query(ge=1, le=168)] = 8,
    asof: Stamp | None = None,
    demo: bool = False,
):
    available(demo)
    end = cutoff(asof)
    start = end - hours * HOUR if since is None else since
    if start < 0 or not 0 <= end - start <= 168 * HOUR:
        raise HTTPException(422, "回顾时间最多为 7 天，更早内容请使用全库检索")
    with read_info(connect) as db:
        snapshot(db)
        return briefing(db, start, end)


@router.get("/story")
def story(source: Source, event_id: EventId, demo: bool = False):
    available(demo)
    with read_info(connect) as db:
        snapshot(db)
        row = db.execute(
            "SELECT " + _SELECT + _FROM + " WHERE e.source=%s AND e.external_id=%s",
            (source, event_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "原消息已不在存档中")
        return enrich(db, [row])[0]


@router.get("/news-watch")
def news_tracking(
    request: Request, response: Response, hours: int = 24,
    group: news_watch.Group = "focus", demo: bool = False,
):
    available(demo)
    owner(request)
    if hours not in (6, 24, 72, 168):
        raise HTTPException(422, "请选择 6、24、72 或 168 小时")
    response.headers["Cache-Control"] = "private, no-store"
    stamp = now()
    with read_info(connect) as db:
        snapshot(db)
        result = news_watch.read(db, stamp-hours*HOUR, stamp, group, _SELECT)
        result["items"] = enrich(db, result["items"])
        return result


@router.get("/timing")
def timing(request: Request, response: Response, hours: int = 24, demo: bool = False):
    available(demo)
    owner(request)
    if hours not in (1, 6, 24):
        raise HTTPException(422, "请选择 1、6 或 24 小时")
    response.headers["Cache-Control"] = "private, no-store"
    with read_info(connect) as db:
        snapshot(db)
        return wire_timing.read(db, now(), hours)


@router.get("/reaction")
def reaction(
    source: Source,
    event_id: EventId,
    demo: bool = False,
    anchor: Literal["published", "received"] = "published",
):
    available(demo)
    with read_info(connect) as db:
        snapshot(db)
        stamp = now()
        event = db.execute(
            """SELECT e.published,e.received,e.scheduled,a.result->'links' AS links
                       FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
                       WHERE e.source=%s AND e.external_id=%s""",
            (source, event_id),
        ).fetchone()
        if not event:
            raise HTTPException(404, "原消息已不在存档中")
        refs = x_navigation.direct(db, ids=[event_id]).get(event_id, {}) if source=="X" else {}
        at = effective_time(event)
        start = at // MINUTE * MINUTE
        first = start - 16 * MINUTE
        lead = 0
        published_start = start
        if anchor == "received":
            at = event["received"]
            if (
                source == "Calendar"
                or event["scheduled"]
                or not event["published"] <= at <= stamp
            ):
                raise HTTPException(422, "这条信息没有可比较的收录时间")
            # Never include any part of the minute before the reader could know.
            start = (at + MINUTE - 1) // MINUTE * MINUTE
            first = start - 16 * MINUTE
            elapsed = (at // MINUTE * MINUTE - published_start) // MINUTE
            if 0 < elapsed <= max(HORIZONS):
                lead = elapsed
                first = min(first, published_start - MINUTE)
        history = defaultdict(dict)
        if first < stamp:
            for row in db.execute(
                """SELECT symbol,ts,c FROM candles WHERE closed
                AND symbol=ANY(%s::text[]) AND ts >= %s AND ts < %s""",
                (
                    list(SYMBOLS),
                    first,
                    min(start + max(HORIZONS) * MINUTE, stamp // MINUTE * MINUTE),
                ),
            ):
                history[row["symbol"]][row["ts"]] = row["c"]
    rows = []
    for symbol in SYMBOLS:
        prices = history[symbol]
        rows.append(
            {
                "symbol": symbol,
                "linked": symbol in (event["links"] or {}) or symbol in refs,
                **({"basis":refs[symbol]} if symbol in refs else {}),
                "before": window(prices, start - 15 * MINUTE, 15, stamp),
                "lead": window(prices, published_start, lead, stamp) if lead else None,
                "after": [window(prices, start, m, stamp) for m in HORIZONS],
            }
        )
    baseline = next(r for r in rows if r["symbol"] == PRIMARY_SYMBOL)
    for row in rows:
        for value, btc in zip(row["after"], baseline["after"], strict=True):
            if value["state"] == btc["state"] == "complete":
                value["vs_btc"] = value["change"] - btc["change"]
    return {
        "at": at,
        "start": start,
        "asof": stamp,
        "minutes": HORIZONS,
        "anchor": anchor,
        "lead_minutes": lead,
        "items": rows,
    }

@router.get("/moves")
def market_moves(
    request: Request, response: Response, hours: int = 24,
    category: Literal["all","activity","liquidation","whale","wire","notice"]="all",
    symbol: MarketSymbol | None = None, demo: bool=False,
    scope: Literal["all", "chart", "general"] = "all",
):
    from . import move_desk
    available(demo)
    owner(request)
    if hours not in (1,6,24):
        raise HTTPException(422, "请选择 1、6 或 24 小时")
    response.headers["Cache-Control"]="private, no-store"
    with read_info(connect) as db:
        snapshot(db)
        return move_desk.read(db,now(),hours,category,symbol,scope)
