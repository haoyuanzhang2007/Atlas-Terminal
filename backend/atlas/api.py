import asyncio
from hashlib import sha256
import json
import logging
import redis.asyncio as redis
from redis.exceptions import RedisError
from . import bulletins, display, fast_book, fast_tape, momentum, screen_cache
from . import desktop_delivery as delivery
from . import desktop_quotes
from . import chart_context, news_watch, reader_pool, trader_desk, x_navigation
import time
from typing import Literal
from collections import Counter, defaultdict
from contextlib import asynccontextmanager

from fastapi import (
    APIRouter,
    Query,
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
import psycopg
from psycopg_pool import ConnectionPool

from .subscriptions import router as subscriptions_router
from .language import router as language_router
from .personal import router as personal
from .assistant import router as assistant
from .availability import archive, timeline
from .layouts import router as layouts
from .favorites import router as favorites
from .intelligence import SEARCH_TEXT, router as intelligence
from .price_alerts import router as price_alerts
from .watches import router as watches
from .relations import router as relations
from .desks import router as desks
from .chart_study import technical_series
from .event_study import event_class
from .public_events import COLUMNS, RELATED, annotate
from .events import SOURCES
from .market import PRIMARY_SYMBOL, MarketSymbol, SYMBOLS, aggregate, indicators, extended_indicators, now
from .status import MODE, Monitor
from .store import bars, connect, connection_options
from .market_stream import market_view, market_trails, quote_delta, candle_delta

LOG = logging.getLogger(__name__)
FRAME_MINUTES = {
    "1s": 1 / 60,
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "1h": 60,
    "4h": 240,
    "1d": 1440,
}


def market_pool():
    # Reserve a small read-only pool for hot quote and candle reads. Other work
    # (including writes and long research queries) never uses these sessions.
    pool = ConnectionPool(
        kwargs=connection_options()
        | {
            "options": "-c default_transaction_read_only=on -c statement_timeout=2500",
            "application_name": "atlas_market_read",
        },
        min_size=0,
        max_size=4,
        max_idle=60,
        timeout=2,
        open=False,
    )
    pool.open()
    return pool


def market_connection():
    pool = getattr(app.state, "market_pool", None)
    return pool.connection() if pool is not None else connect()


async def open_trader_index(state):
    """Bounded, read-only startup hint. No network collection or AI requests."""
    token = reader_pool.current.set(state.readers)
    try:
        await asyncio.to_thread(state.trader_archive.load, state.bulletins.wire)
    except (psycopg.Error, OSError, ValueError, TypeError, KeyError) as exc:
        # The first interactive read can retry against a fresh transaction.
        LOG.warning("Trader index not ready: %s", type(exc).__name__)
    finally:
        reader_pool.current.reset(token)


@asynccontextmanager
async def lifespan(app):
    app.state.monitor = Monitor()
    app.state.http_counts = {code: 0 for code in ("2xx", "3xx", "4xx", "5xx")}
    app.state.cache = {}
    app.state.refresh_jobs = {}
    app.state.refresh_errors = 0
    app.state.desktop_delivery = Counter()
    app.state.market_pool = market_pool() if MODE == "binance" else None
    app.state.readers = reader_pool.open_readers(connection_options()) if MODE == "binance" else None
    app.state.books = redis.from_url("redis://redis")
    app.state.screen = screen_cache.ScreenCache(app.state.books) if MODE == "binance" else None
    app.state.cache_locks = defaultdict(asyncio.Lock)
    task = asyncio.create_task(app.state.monitor.run())
    archive_task = asyncio.create_task(archive())
    app.state.bulletins = bulletins.Hub(market_connection, public_feed)
    app.state.display = display.LiveDisplay()
    tasks = [task, archive_task]
    if MODE == "binance":
        app.state.trader_archive = trader_desk.Archive(project_row=x_navigation.index_post)
        tasks.append(asyncio.create_task(app.state.bulletins.run()))
        tasks.append(asyncio.create_task(app.state.display.run()))
        tasks.append(asyncio.create_task(open_trader_index(app.state)))
    try:
        yield
    finally:
        tasks.extend(app.state.refresh_jobs.values())
        for background in tasks:
            background.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if app.state.screen:
            await app.state.screen.close()
            app.state.screen = None
        await app.state.books.aclose()
        if app.state.market_pool is not None:
            await asyncio.to_thread(app.state.market_pool.close)
            app.state.market_pool = None
        if app.state.readers is not None:
            await asyncio.to_thread(app.state.readers.close)
            app.state.readers = None


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def count_api_requests(req: Request, call_next):
    if not req.url.path.startswith("/api/v1/"):
        return await call_next(req)
    code = 500
    state = req.app.state
    token = reader_pool.current.set(
        getattr(state, "readers", None) if req.method == "GET" else None
    )
    try:
        response = await call_next(req)
        code = response.status_code
        return response
    finally:
        reader_pool.current.reset(token)
        band = f"{code // 100}xx"
        if band in state.http_counts:
            state.http_counts[band] += 1


def same_origin(conn):
    origin = conn.headers.get("origin", "")
    return origin in (
        "http://" + conn.headers["host"],
        "https://" + conn.headers["host"],
    )


def require_same_origin_for_write(req: Request):
    if req.method not in {"GET", "HEAD", "OPTIONS"} and not same_origin(req):
        raise HTTPException(403, "来源无效")


@app.exception_handler(psycopg.OperationalError)
async def database_error(req, exc):
    return JSONResponse({"detail": "数据库暂不可用"}, status_code=503)


@app.get("/health/live")
def live():
    return {"live": True}


@app.get("/health/ready")
def ready():
    monitor = app.state.monitor
    ok = now() - monitor.at < 30000 and all(
        any(r["component"] == k and r["state"] == "healthy" for r in monitor.rows)
        for k in ("postgres", "nats", "redis", "web", "market-worker")
    )
    return JSONResponse({"ready": ok}, status_code=200 if ok else 503)


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    snap = app.state.monitor.snapshot()
    lines = [
        f"atlas_display_refresh_jobs {len(getattr(app.state, 'refresh_jobs', {}))}",
        f"atlas_display_refresh_errors_total {getattr(app.state, 'refresh_errors', 0)}",
    ]
    if snap["disk_free_gb"] is not None:
        lines.append(f"atlas_disk_free_bytes {int(snap['disk_free_gb'] * 1e9)}")
    for code, count in app.state.http_counts.items():
        lines.append(f'atlas_api_requests_total{{status="{code}"}} {count}')
    for key, value in app.state.monitor.stats.copy().items():
        lines.append(f"atlas_{key} {value}")
    flow = getattr(app.state, "desktop_delivery", Counter()).copy()
    pool = getattr(app.state, "readers", None)
    if pool is not None:
        values = pool.get_stats()
        for name in ("pool_size", "pool_available", "requests_queued", "requests_errors", "connections_errors"):
            lines.append(f"atlas_info_read_{name} {values.get(name, 0)}")
    for name in (*delivery.COUNTERS, *desktop_quotes.METRICS):
        lines.append(f"atlas_delivery_{name}_total {flow[name]}")
    if snap["backlog"] is not None:
        lines.append(f"atlas_queue_pending {snap['backlog']}")
    fanout = getattr(app.state, "display", None)
    if fanout and fanout.latest:
        lines.append(f"atlas_display_frame_age_ms {max(0,now()-fanout.latest)}")
        lines.append(f"atlas_display_rejected_total {fanout.rejected}")
    screen = getattr(app.state, "screen", None)
    if screen:
        lines.append(f"atlas_screen_instruments {len(screen.windows)}")
        counts = screen.counters.copy()
        for name in ("hits", "fallback", "seeds", "updates", "reconnects"):
            lines.append(f"atlas_screen_{name}_total {counts[name]}")
    hub = getattr(app.state, "bulletins", None)
    if hub and hasattr(hub, "wire"):
        lines.extend([
            f"atlas_wire_listening {int(hub.wire.listening)}",
            f"atlas_wire_cache_hits_total {hub.wire.hits}",
            f"atlas_related_hits_total {sum(p.hits for p in hub.wire.contracts.values())}",
            f"atlas_related_reads_total {sum(p.reads for p in hub.wire.contracts.values())}",
            f"atlas_related_discards_total {sum(p.discarded for p in hub.wire.contracts.values())}",
            f"atlas_wire_reads_total {hub.wire.reads}",
            f"atlas_wire_discards_total {hub.wire.discarded}",
            f"atlas_wire_updates_total {hub.wire.builds}",
            f"atlas_wire_full_reads_total {hub.wire.full}",
            f"atlas_wire_update_errors_total {hub.wire.warm_errors}",
            f"atlas_wire_sent_total {hub.wire.sent}",
        ])
    for r in snap["checks"] if now() - snap["at"] <= 30_000 else []:
        lines.append(
            f'atlas_component_state{{component="{r["component"]}",state="{r["state"]}"}} 1'
        )
        if "/" in r["component"] and r["last_success"]:
            lines.append(
                f'atlas_data_age_seconds{{component="{r["component"]}"}} {(now() - r["last_success"]) / 1000:.3f}'
            )
    return "\n".join(lines) + "\n"


v1 = APIRouter(prefix="/api/v1", dependencies=[Depends(require_same_origin_for_write)])


@v1.get("/status")
def status():
    return app.state.monitor.snapshot()


@v1.get("/status/availability")
def availability(period: Literal["24h", "7d", "90d"] = "24h"):
    return timeline(period, now())


@v1.get("/status/history")
def history(hours: int = Query(24, ge=1, le=720), component: str | None = None):
    with connect() as db:
        sql = "SELECT * FROM status_events WHERE at >= %s"
        params = [now() - hours * 3600000]
        if component:
            sql += " AND component=%s"
            params.append(component)
        return db.execute(
            sql + " ORDER BY at DESC,id DESC LIMIT 500", params
        ).fetchall()


@v1.get("/status/incidents")
def incidents(hours: int = Query(24, ge=1, le=720), component: str | None = None):
    with connect() as db:
        return db.execute(
            """WITH changes AS (
                SELECT *,lag(state) OVER(PARTITION BY component ORDER BY at,id) AS previous FROM status_events
            ), edges AS (
                SELECT *, (state IN ('stale','down','degraded')) AS failed FROM changes
                WHERE (state IN ('stale','down','degraded')) IS DISTINCT FROM
                      (previous IN ('stale','down','degraded'))
            ), periods AS (
                SELECT *,lead(at) OVER(PARTITION BY component ORDER BY at,id) AS ended_at,
                       lead(state) OVER(PARTITION BY component ORDER BY at,id) AS next_state FROM edges
            ) SELECT component, at AS started_at, ended_at, state, detail, next_state FROM periods
            WHERE failed AND (ended_at IS NULL OR ended_at >= %s) AND (%s::text IS NULL OR component=%s) ORDER BY at DESC LIMIT 500""",
            (now() - hours * 3600000, component, component),
        ).fetchall()


def instrument(instrument_id):
    symbol = instrument_id.removeprefix("binance:")
    if symbol not in SYMBOLS:
        raise HTTPException(404, "未知合约")
    return symbol


def overview():
    with market_connection() as db:
        return market_view(db, MODE)


v1.get("/market/overview")(overview)


def read_trails():
    with market_connection() as db:
        return market_trails(db)


def read_quotes(trails):
    with market_connection() as db:
        return market_view(db, MODE, trails)


def momentum_snapshot():
    with market_connection() as db:
        return momentum.read(db, now())


@v1.get("/market/momentum")
async def market_momentum():
    return await shared_read("momentum", 4, momentum_snapshot)


@v1.get("/instruments")
def instruments():
    return overview()["instruments"]


@v1.get("/market/candles")
def candles(
    instrument_id: str, timeframe: str = "1m", limit: int = Query(128, ge=1, le=500)
):
    symbol = instrument(instrument_id)
    if timeframe not in FRAME_MINUTES:
        raise HTTPException(422, "未知周期")
    return series_snapshot(symbol, timeframe, limit)


def series_bucket(timeframe):
    step = FRAME_MINUTES[timeframe]
    if step <= 1:
        return None
    size = step * 60000
    return now() // size * size


def series_base(symbol, timeframe, limit, bucket):
    """Read the durable base independently of the current raw-candle revision."""
    step = FRAME_MINUTES[timeframe]
    with market_connection() as db:
        rows = []
        minutes = []
        if timeframe == "1s" or (MODE == "binance" and step > 1):
            native = db.execute(
                "SELECT ts,payload FROM interval_bars WHERE symbol=%s AND frame=%s ORDER BY ts DESC LIMIT %s",
                (symbol, timeframe, limit + 61),
            ).fetchall()
            rows = [dict(ts=r["ts"], **r["payload"]) for r in reversed(native)]
            if rows and step > 1:
                minutes = db.execute(
                    "SELECT * FROM candles WHERE symbol=%s AND ts>=%s AND ts<%s ORDER BY ts",
                    (symbol, bucket, bucket + step * 60000),
                ).fetchall()
        if not rows and timeframe != "1s":
            minutes = bars(db, symbol, min(20000, (limit + 61) * step))
    # A unique token invalidates derived series on history repair without
    # including any historical rows in the cache key or the wire response.
    return object(), rows, minutes, bucket


def render_series(symbol, timeframe, limit, base, updates):
    _, native, minutes, bucket = base
    step = FRAME_MINUTES[timeframe]
    if timeframe == "1s":
        rows = display.merged(native, updates)
    elif not native:
        rows = aggregate(display.merged(minutes, updates), step)
    else:
        rows = list(native)
        live = display.merged(
            minutes, [r for r in updates if bucket <= r["ts"] < bucket + step * 60000]
        )
        if (
            live
            and live[0]["ts"] == bucket
            and live[-1]["ts"] - bucket == (len(live) - 1) * 60000
        ):
            current = aggregate(live, step)[0]
            if rows[-1]["ts"] == bucket and not rows[-1]["closed"]:
                rows[-1] = current
            elif rows[-1]["ts"] < bucket:
                rows.append(current)
    return dict(
        symbol=symbol,
        timeframe=timeframe,
        bars=rows[-limit:],
        indicators={**indicators(rows, step), **extended_indicators(rows, step)},
        mode=MODE,
    )


def series_snapshot(symbol, timeframe, limit, updates=()):
    base = series_base(symbol, timeframe, limit, series_bucket(timeframe))
    return render_series(symbol, timeframe, limit, base, updates)


@v1.get("/market/history")
def candle_history(
    symbol: str, frame: str, before: int = Query(gt=0, le=4102444800000),
    limit: int = Query(500, ge=1, le=500),
):
    symbol = instrument(symbol)
    if frame not in FRAME_MINUTES:
        raise HTTPException(422, "未知周期")
    step = FRAME_MINUTES[frame]
    with connect() as db:
        if frame == "1s" or (MODE == "binance" and step > 1):
            records = db.execute(
                """SELECT ts,payload FROM interval_bars WHERE symbol=%s AND frame=%s
                   AND ts<%s ORDER BY ts DESC LIMIT %s""",
                (symbol, frame, before, limit + 1),
            ).fetchall()
            rows = [dict(ts=r["ts"], **r["payload"]) for r in reversed(records)]
        else:
            span = int(step * 60000)
            end = ((before - 1) // span + 1) * span
            if step == 1:
                records = db.execute(
                    """SELECT * FROM candles WHERE symbol=%s AND ts<%s
                       ORDER BY ts DESC LIMIT %s""",
                    (symbol, end, limit + 1),
                ).fetchall()
                rows = aggregate(reversed(records), step)
            else:
                records = db.execute(
                    """WITH buckets AS (
                         SELECT DISTINCT ts / %s::bigint AS bucket FROM candles
                         WHERE symbol=%s AND ts<%s ORDER BY bucket DESC LIMIT %s)
                       SELECT * FROM candles WHERE symbol=%s AND ts<%s
                       AND ts>=(SELECT min(bucket) FROM buckets)*%s ORDER BY ts""",
                    (span, symbol, end, limit + 1, symbol, end, span),
                ).fetchall()
                rows = aggregate(records, step)
    return dict(bars=rows[-limit:], has_more=len(rows) > limit)


@v1.get("/market/indicators")
def technical_indicators(
    symbol: MarketSymbol,
    frame: str = "15m",
    period: int = Query(20, ge=2, le=100),
    limit: int = Query(1, ge=1, le=60),
    at_ms: int | None = Query(None, ge=1, le=4102444800000),
):
    if frame not in FRAME_MINUTES:
        raise HTTPException(422, "未知周期")
    at = now() if at_ms is None else at_ms
    if at_ms is not None and at_ms > now():
        raise HTTPException(422, "截止时间须为当前或历史时刻")
    step = FRAME_MINUTES[frame]
    span = int(step * 60000)
    boundary = at // span * span
    rows = candle_history(symbol, frame, boundary, 180 + limit)["bars"]
    series = technical_series(rows, step, period)
    points = [p for p, row in zip(series, rows) if row["closed"]][-limit:]
    latest = points[-1] if points else {}
    closed_at = latest["ts"] + span if latest else None
    status = "ok"
    if not latest or latest.get("sma20") is None:
        status = "insufficient"
    elif closed_at != boundary:
        status = "stale"
    return dict(
        symbol=symbol,
        frame=frame,
        mode=MODE,
        at_ms=at,
        last_close_ms=closed_at,
        status=status,
        period=period,
        points=points,
    )


@v1.get("/market/window")
def historical_window(
    symbol: str, at: int = Query(ge=1, le=4102444800000), frame: str = "1m"
):
    symbol = instrument(symbol)
    if frame not in FRAME_MINUTES:
        raise HTTPException(422, "未知周期")
    step = FRAME_MINUTES[frame]
    span = int(step * 60000)
    bucket = at // span * span
    first = bucket - 60 * span
    last = bucket + 60 * span
    with connect() as db:
        if frame == "1s" or (MODE == "binance" and step > 1):
            rows = [
                dict(ts=r["ts"], **r["payload"])
                for r in db.execute(
                    "SELECT ts,payload FROM interval_bars WHERE symbol=%s AND frame=%s AND ts BETWEEN %s AND %s ORDER BY ts",
                    (symbol, frame, first, last),
                )
            ]
        else:
            rows = aggregate(
                db.execute(
                    "SELECT * FROM candles WHERE symbol=%s AND ts BETWEEN %s AND %s ORDER BY ts",
                    (symbol, first, last + span - 60000),
                ).fetchall(),
                step,
            )
    settled = [r for r in rows if r["ts"] + span <= at]
    latest = (
        settled[-1]
        if settled and settled[-1]["ts"] == bucket - span and settled[-1]["closed"]
        else None
    )
    input_rows = settled if latest else []
    return dict(
        symbol=symbol,
        timeframe=frame,
        bars=rows,
        indicator_asof=latest["ts"] + span if latest else None,
        indicators={
            **indicators(input_rows, step),
            **extended_indicators(input_rows, step),
        },
    )


def chart_origin(req: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    if req.headers.get("sec-fetch-site") != "same-origin":
        raise HTTPException(403, "请从本地终端打开图表标记")


@v1.get("/market/markers", dependencies=[Depends(chart_origin)])
def chart_markers(symbol: str, frame: str, start: int, end: int):
    symbol = instrument(symbol)
    if frame not in FRAME_MINUTES:
        raise HTTPException(422, "未知周期")
    span = round(FRAME_MINUTES[frame] * 60000)
    if not 0 < start <= end <= 4102444800000 or end - start >= 2048 * span:
        raise HTTPException(422, "请选择至多 2048 个时段")
    last = min(end, now())
    if start > last:
        raise HTTPException(422, "起点尚未到达")
    with reader_pool.read(connect) as db:
        context = chart_context.read(db, symbol, start, last)
    return dict(**context, symbol=symbol, timeframe=frame)


@v1.get("/market/studies")
def chart_studies(
    symbol: str,
    frame: str = "1m",
    period: int = Query(20, ge=2, le=100),
    at: int | None = Query(None, gt=0, le=4102444800000),
    markers_only: bool = False,
    request: Request = None,
    response: Response = None,
):
    # Non-browser consumers predate the X evidence. Preserve their public
    # indicator contract without fetching personal subscriptions.
    subscriptions = request is None or request.headers.get("sec-fetch-site") == "same-origin"
    if request is not None and response is not None:
        if markers_only or "sec-fetch-site" in request.headers:
            chart_origin(request, response)
        else:
            response.headers["Cache-Control"] = "private, no-store"
    symbol = instrument(symbol)
    if frame not in FRAME_MINUTES:
        raise HTTPException(422, "未知周期")
    step = FRAME_MINUTES[frame]
    span = int(step * 60000)
    end = (at // span + 60) * span if at else now() // span * span
    start = end - 239 * span
    with reader_pool.read(connect) as db:
        if not markers_only:
            if frame == "1s" or (MODE == "binance" and step > 1):
                rows = [
                    dict(ts=r["ts"], **r["payload"])
                    for r in db.execute(
                        "SELECT ts,payload FROM interval_bars WHERE symbol=%s AND frame=%s AND ts BETWEEN %s AND %s ORDER BY ts",
                        (symbol, frame, start, end),
                    )
                ]
            else:
                raw = db.execute(
                    "SELECT * FROM candles WHERE symbol=%s AND ts BETWEEN %s AND %s ORDER BY ts",
                    (symbol, start, end + span - 60000),
                ).fetchall()
                rows = aggregate(raw, step)
        first = end - (120 if at else 127) * span
        context = chart_context.read(
            db, symbol, first, min(now(), end + span - 1), subscriptions=subscriptions
        )
    lines = [] if markers_only else [p for p in technical_series(rows, step, period) if p["ts"] >= first]
    return dict(
        points=lines,
        **context,
        symbol=symbol,
        timeframe=frame,
    )


def public_feed():
    return _event_feed(False, None, "", None, None, market_connection)


@v1.get("/events")
def events(demo: bool = False, symbol: str | None = None, q: str = "",
           request: Request = None, response: Response = None):
    if MODE == "binance" and not (demo or q) and request is not None and response is not None:
        cache = getattr(getattr(app.state, "bulletins", None), "wire", None)
        if cache and cache.listening:
            if symbol is not None:
                market = instrument(symbol)
                return cache.respond(
                    lambda: _event_feed(False, market, "", None, None, lambda: reader_pool.read(connect)),
                    request.headers.get("if-none-match"),
                    symbol=market,
                )
            return cache.respond(
                public_feed,
                request.headers.get("if-none-match"),
            )
    return _event_feed(demo, symbol, q, request, response, lambda: reader_pool.read(connect))


def _event_feed(demo, symbol, q, request, response, connection):
    q = q.strip()
    if q and (len(q) < 2 or len(q) > 80 or symbol or "\x00" in q):
        raise HTTPException(422, "请单独输入 2 至 80 个检索字符")
    if symbol is not None:
        symbol = instrument(symbol)
    items = []
    if MODE == "binance" or (demo and MODE == "fixture"):
        with connection() as db:
            if q:
                db.execute("SET LOCAL statement_timeout='2200ms'")
                # Literal matching, independent of punctuation and SQL wildcards.
                candidates = f"""
                SELECT e.* FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
                WHERE e.source IN ('News','X','Official','Calendar') AND {news_watch.editorial()} AND
                      strpos(lower({SEARCH_TEXT}),lower(%s))>0
                ORDER BY e.published DESC,e.source,e.external_id LIMIT 24"""
                args = [q]
            elif symbol:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                direct = x_navigation.direct(db)
                post_ids = x_navigation.matching(direct, [symbol])
                items = db.execute(RELATED, {"posts": post_ids, "symbol": symbol}).fetchall()
            else:
                candidates = f"""
                SELECT e.* FROM (VALUES ('News'),('X'),('Official'),('Calendar')) AS s(src)
                CROSS JOIN LATERAL (
                  SELECT * FROM event_items e WHERE source=s.src AND {news_watch.editorial()}
                  ORDER BY published DESC,external_id LIMIT 45
                ) e
                UNION
                (SELECT e.* FROM event_items e JOIN event_ai a USING(source,external_id)
                 WHERE e.published BETWEEN %s AND %s AND {news_watch.editorial()} AND {news_watch.MAJOR}
                 ORDER BY e.published DESC,e.source,e.external_id LIMIT 20)
                UNION
                (SELECT e.* FROM event_items e JOIN event_ai a USING(source,external_id)
                 WHERE e.published BETWEEN %s AND %s AND {news_watch.editorial()} AND a.result->>'score'='3'
                 ORDER BY e.published DESC,e.source,e.external_id LIMIT 20)
                UNION
                (SELECT * FROM event_items e WHERE received BETWEEN %s AND %s AND {news_watch.editorial()}
                 AND source IN ('News','X','Official','Calendar')
                 ORDER BY received DESC,published DESC,source,external_id LIMIT 24)"""
                instant = now()
                args = [instant - 86400000, instant] * 2 + [instant - 3600000, instant]
            if symbol:
                x_navigation.attach(db, items, refs=direct)
            else:
                items = db.execute(
                    "WITH candidates AS (" + candidates + ") SELECT " + COLUMNS + """
                    FROM candidates e LEFT JOIN event_ai a USING(source,external_id)
                    ORDER BY e.published DESC,e.source,e.external_id LIMIT 224""",
                    args,
                ).fetchall()
                x_navigation.attach(db, items)
            catalog = db.execute(
                "SELECT * FROM event_entity_registry ORDER BY id"
            ).fetchall()
            if request is not None and response is not None and not (q or symbol):
                # Without a healthy listener query the database on each request.
                # Still avoid annotation when an individual browser has this version.
                digest = sha256(json.dumps(
                    ["wire-1", MODE, items, catalog], ensure_ascii=False,
                    separators=(",", ":")
                ).encode()).hexdigest()
                tag = f'W/"{digest}"'
                response.headers["ETag"] = tag
                if request.headers.get("if-none-match") == tag:
                    return Response(status_code=304, headers={"ETag": tag})
            annotate(items, catalog)
            if symbol:
                items = [item for item in items if item["symbol"] == symbol
                         or "binance:" + symbol in item["related_instruments"]]
            items = items[:100] if symbol else items
    for item in items:
        item["category"] = event_class(item)
        if len(item["title"]) > 480:
            item["title"] = item["title"][:479].rstrip() + "…"
    return dict(
        sources=SOURCES,
        state="active" if items and MODE == "binance" else "not_configured",
        items=items,
    )


_BACKFILL = "a.result->>'provider'='codex_chatgpt' AND a.result ? 'backfill'"
_HIGH_ATTENTION = "a.result->>'score' IN ('3','4','5')"
_LINKED = "jsonb_typeof(a.result->'links')='object' AND a.result->'links' <> '{}'::jsonb"
_DISPUTED = "(a.result->'quality'->>'uncertain') ~ '^[+]?[0-9]*[1-9][0-9]*$'"
_REVIEW_PREDICATES = {"major": _HIGH_ATTENTION, "linked": _LINKED, "disputed": _DISPUTED}
_BACKFILL_ROWS = f"FROM event_ai a WHERE a.source='News' AND {news_watch.editorial('a')} AND {_BACKFILL}"
_REVIEW_COUNTS = "SELECT " + ", ".join(
    f"(SELECT count(*) {_BACKFILL_ROWS} AND {predicate}) AS {name}"
    for name, predicate in {"total": "true", **_REVIEW_PREDICATES}.items()
)


@v1.get("/events/backfill")
def backfill_summary(demo: bool = False):
    """Whole-archive counts by *event*. Run separately from cursor navigation."""
    if MODE != "binance" and not (demo and MODE == "fixture"):
        return dict(total=0, major=0, linked=0, disputed=0)
    with reader_pool.read(connect) as db:
        db.execute("SET LOCAL statement_timeout = '3s'")
        return db.execute(_REVIEW_COUNTS).fetchone()


@v1.get("/events/archive")
def archived_news(
    q: str = "",
    symbol: str | None = None,
    rating: Literal["all", "major", "backfill", "rated"] = "all",
    before: int | None = None,
    after_id: str = "",
    demo: bool = False,
    review: Literal["all", "major", "linked", "disputed"] = "all",
    impact: Literal["", "利好", "利空", "中性", "暂不明确"] = "",
):
    """Keyset paging through stored News. Do not load screenshots into the feed."""
    if MODE != "binance" and not (demo and MODE == "fixture"):
        return {"items": [], "next": None}
    if len(q) > 100 or len(after_id) > 600 or bool(after_id) != (before is not None):
        raise HTTPException(422, "档案查询过长或游标无效")
    if symbol:
        symbol = instrument(symbol)
    where = ["e.source='News'", news_watch.editorial()]
    params = []
    if q.strip():
        where.append("strpos(lower(concat_ws(' ',e.author,e.title,a.detail)),lower(%s))>0")
        params.append(q.strip())
    if symbol:
        where.append("(a.result->'links' ? %s OR e.symbol=%s)")
        params.extend([symbol, symbol])
    if impact:
        if symbol:
            where.append("a.result->'impacts'->(%s::text)->>'direction'=%s")
            params.extend([symbol, impact])
        else:
            where.append("""EXISTS (SELECT FROM jsonb_each(
                       CASE WHEN jsonb_typeof(a.result->'impacts')='object'
                            THEN a.result->'impacts' END) AS t(k,v)
                            WHERE v->>'direction'=%s)""")
            params.append(impact)
    if review != "all" and rating != "backfill":
        raise HTTPException(422, "补评条件仅适用于历史补评")
    page_only = rating == "backfill" and not (q.strip() or symbol or impact)
    if rating == "major":
        where.append(_HIGH_ATTENTION)
    elif rating == "backfill":
        predicate = _REVIEW_PREDICATES[review] if review != "all" else "true"
        if page_only:
            # The subquery is scoped to News just like the outer candidate.
            # Keep a hashed membership filter on the narrow chronological index.
            where.append(f"(e.external_id IN (SELECT a.external_id {_BACKFILL_ROWS} AND {predicate})) IS TRUE")
        else:
            where.extend([_BACKFILL, predicate])
    elif rating == "rated":
        where.append("a.result IS NOT NULL")
    if before is not None:
        if not 0 < before <= 4102444800000:
            raise HTTPException(422, "无效的档案时间")
        where.append("(e.published<%s OR (e.published=%s AND e.external_id>%s))")
        params.extend([before, before, after_id])
    page_start = ""
    page_join = ""
    if page_only:
        page_start = (
            "WITH page AS MATERIALIZED (SELECT e.external_id FROM event_items e WHERE "
            + " AND ".join(where)
            + " ORDER BY e.published DESC,e.external_id LIMIT 61) "
        )
        page_join = " JOIN page p ON p.external_id=e.external_id"
        where = ["e.source='News'"]
    query = (
        page_start
        + """SELECT e.source,e.external_id AS id,e.title,e.symbol,e.published,e.received,
               e.url,e.author,e.scheduled,a.result AS ai,
               (length(e.title)>480 OR coalesce(a.detail,'') NOT IN ('',e.title)) AS has_detail,
               (a.pipeline IS NOT DISTINCT FROM 'openai' AND a.result IS NULL) AS ai_pending,
               (a.source IS NOT NULL AND a.pipeline IS NULL AND a.result IS NULL) AS ai_archived,
               (SELECT array_agg(entity ORDER BY entity) FROM event_entities x
                WHERE x.source=e.source AND x.external_id=e.external_id) AS entities
               FROM event_items e LEFT JOIN event_ai a USING(source,external_id)"""
        + page_join + " WHERE "
        + " AND ".join(where)
        + " ORDER BY e.published DESC,e.external_id LIMIT 61"
    )
    with reader_pool.read(connect) as db:
        db.execute("SET LOCAL statement_timeout = '3s'")
        rows = db.execute(query, tuple(params)).fetchall()
        registry = db.execute("SELECT * FROM event_entity_registry ORDER BY id").fetchall()
    page = rows[:60]
    annotate(page, registry)
    for item in page:
        item["category"] = event_class(item)
        if len(item["title"]) > 480:
            item["title"] = item["title"][:479].rstrip() + "…"
    cursor = (
        {"before": page[-1]["published"], "after_id": page[-1]["id"]} if len(rows) > 60 else None
    )
    return {"items": page, "next": cursor}


@v1.get("/events/detail")
def event_detail(source: str, event_id: str, demo: bool = False):
    if MODE != "binance" and not (demo and MODE == "fixture"):
        raise HTTPException(404, "事件不可用")
    with reader_pool.read(connect) as db:
        row = db.execute(
            """SELECT e.title, CASE WHEN e.source='News' AND a.detail IS DISTINCT FROM e.title
                    THEN nullif(a.detail,'') END AS body,
                    CASE WHEN e.source='X' THEN a.detail END AS x_context,
                    a.result->'quote' AS quote, a.result->'transcripts' AS transcripts
               FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
               WHERE e.source=%s AND e.external_id=%s""",
            (source, event_id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "事件已不在存档中")
    context = row.pop("x_context", None)
    if source == "X":
        row["quote"], row["photo_count"] = bulletins.public_attachment(context, row.get("quote"))
    return row


@v1.get("/events/versions")
def event_versions(source: str, event_id: str):
    with reader_pool.read(connect) as db:
        rows = db.execute(
            """WITH history AS (
        SELECT seen,title,scheduled,row_number() OVER w AS n,lag(title) OVER w AS prev_title,lag(scheduled) OVER w AS prev_time
        FROM event_versions WHERE source=%s AND external_id=%s WINDOW w AS (ORDER BY seen))
        SELECT seen,title,scheduled FROM history WHERE n=1 OR title IS DISTINCT FROM prev_title OR scheduled IS DISTINCT FROM prev_time
        ORDER BY seen DESC LIMIT 30""",
            (source, event_id),
        ).fetchall()
    return rows


class TrackedAccount(BaseModel):
    handle: str = Field(pattern=r"^[A-Za-z0-9_]{1,15}$")
    daily_budget: int | None = Field(default=None, ge=1, le=10000)


@v1.get("/social/accounts")
def accounts():
    with connect() as db:
        return db.execute("SELECT * FROM tracked_accounts ORDER BY handle").fetchall()


@v1.put("/social/accounts")
def save_account(account: TrackedAccount):
    with connect() as db:
        handle = account.handle.lower()
        ts = now()
        db.execute(
            """INSERT INTO tracked_accounts VALUES(%s,%s,%s) ON CONFLICT(handle)
            DO UPDATE SET daily_budget=excluded.daily_budget,updated=excluded.updated""",
            (handle, account.daily_budget, ts),
        )
        db.execute(
            "INSERT INTO integration_audit(action,object_id,at) VALUES('account.save',%s,%s)",
            (handle, ts),
        )
    return {"ok": True}


@v1.delete("/social/accounts/{handle}")
def delete_account(handle: str):
    with connect() as db:
        result = db.execute(
            "DELETE FROM tracked_accounts WHERE handle=%s", (handle.lower(),)
        )
        if result.rowcount:
            db.execute(
                "INSERT INTO integration_audit(action,object_id,at) VALUES('account.delete',%s,%s)",
                (handle.lower(), now()),
            )
    return {"ok": True}


@v1.get("/alerts")
def alerts():
    with connect() as db:
        return db.execute(
            """SELECT p.*, COALESCE(d.state,'unknown') AS delivery_state, coalesce(p.features->'related_event_ids','[]'::jsonb) AS related_event_ids,
            d.grouped_into,(SELECT count(*) FROM deliveries m WHERE m.grouped_into=p.id) AS grouped_count,
            q.state AS telegram_state,q.message_id AS telegram_message_id, q.processed_at AS telegram_processed_at,
            CASE WHEN p.acknowledged_at IS NOT NULL THEN 'acknowledged'
                 WHEN p.at+360000 < %s AND p.lifecycle IN ('confirmed','watching') THEN 'expired' ELSE p.lifecycle END AS lifecycle,
            (SELECT jsonb_agg(jsonb_build_object('state',h.state,'at',h.at,'reason',h.reason) ORDER BY h.at)
             FROM signal_history h WHERE h.event_id=p.id) AS transitions
            FROM previews p LEFT JOIN deliveries d ON p.id=d.event_id LEFT JOIN telegram_queue q ON q.event_id=p.id ORDER BY p.at DESC LIMIT 80""",
            (now(),),
        ).fetchall()


@v1.post("/alerts/{alert_id}/ack")
def acknowledge(alert_id: str):
    with connect() as db:
        result = db.execute(
            "UPDATE previews SET acknowledged_at=coalesce(acknowledged_at,%s) WHERE id=%s RETURNING id",
            (now(), alert_id),
        )
        if not result.fetchone():
            raise HTTPException(404, "未知告警")
        db.execute(
            "INSERT INTO signal_history VALUES(%s,'acknowledged',%s,'用户已读') ON CONFLICT DO NOTHING",
            (alert_id, now()),
        )
    return {"ok": True}


v1.include_router(language_router)
v1.include_router(personal)
v1.include_router(assistant)
v1.include_router(relations)
v1.include_router(layouts)
v1.include_router(favorites)
v1.include_router(intelligence)
v1.include_router(watches)
v1.include_router(price_alerts)
v1.include_router(desks)
@v1.get("/intelligence/bulletins")
def live_bulletins(response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    instant = now()
    hub = getattr(app.state, "bulletins", None)
    if MODE != "binance":
        return {"at":instant, "items":[], "server_at":instant}
    if not hub or not hub.packet or instant - hub.last_success > 30000:
        raise HTTPException(503, "信息同步正在恢复")
    return {**hub.packet, "server_at":instant}


v1.include_router(subscriptions_router)
app.include_router(v1)


async def refresh_read(jobs, key, ttl, fn, args, revision):
    try:
        await shared_read(key, ttl, fn, *args, revision=revision)
    except Exception as exc:  # noqa: BLE001 - inactive clients will not await this refresh
        # An expired entry must be fetched synchronously on the next read.
        app.state.refresh_errors += 1
        LOG.warning("Display refresh failed: %s", type(exc).__name__)
    finally:
        jobs.pop(key, None)


async def shared_read(key, ttl, fn, *args, revision=None, grace=0):
    entry = app.state.cache.get(key)
    if entry is not None and entry[2] == revision:
        age = time.monotonic() - entry[0]
        if age < ttl:
            return entry[1]
        jobs = getattr(app.state, "refresh_jobs", None)
        if grace and age < ttl + grace and jobs is not None:
            if key not in jobs:
                jobs[key] = asyncio.create_task(refresh_read(jobs, key, ttl, fn, args, revision))
            return entry[1]
    async with app.state.cache_locks[key]:
        entry = app.state.cache.get(key)
        if entry is None or time.monotonic() - entry[0] >= ttl or entry[2] != revision:
            value = await asyncio.to_thread(fn, *args)
            entry = time.monotonic(), value, revision
            app.state.cache[key] = entry
        return entry[1]


async def stream_series(symbol, frame, fanout, fast):
    key = (symbol, frame)
    revision, updates = fanout.sample(symbol, frame) if fanout else (None, ())
    if not fast or not updates:
        return await shared_read(
            key, 0.19 if frame == "1s" else 0.29,
            series_snapshot, symbol, frame, 128, updates, revision=revision,
        )
    bucket = series_bucket(frame)
    base = await shared_read(
        ("base", *key), desktop_quotes.BASE_TTL, series_base, symbol, frame, 128, bucket,
        revision=bucket, grace=0.7,
    )
    # Sample only after the DB wait. A new exchange revision must never wait
    # on the TTL of an older in-memory rendering of the same durable base.
    revision, updates = fanout.sample(symbol, frame)
    return await rendered(symbol, frame, base, updates, (base[0], revision))


async def rendered(symbol, frame, base, updates, revision):
    return await shared_read(
        (symbol, frame), 1.5, render_series, symbol, frame, 128, base, updates,
        revision=revision,
    )


async def cached_frame(last_market, symbol, frame, hot):
    return last_market, await rendered(symbol, frame, *hot)


async def book_and_tape(cache, symbol, cursor):
    try:
        async with asyncio.timeout(0.04):
            book, trades = await cache.mget(
                [fast_book.PREFIX + symbol, fast_tape.PREFIX + symbol]
            )
    except (TimeoutError, OSError, RedisError, ValueError, TypeError):
        return None, None
    return fast_book.from_payload(book, symbol), fast_tape.from_payload(trades, symbol, cursor)


def clock_echo(msg):
    if isinstance(msg, dict) and msg.get("version") == 3:
        seq = msg.get("probe")
        if type(seq) is int and 1 <= seq < 2**31:
            return {"seq": seq, "received": now()}
    return None


async def frame_view(symbol, frame, with_chart, fanout):
    """Read history and metadata without holding up a live trade or news update."""
    fast = fanout and now() - fanout.latest < 1200
    trails = await shared_read(
        "market-trails", 1.0, read_trails, grace=0.65 if fast else 0
    )
    data = await shared_read(
        "market", 0.48 if fast else 0.08, read_quotes, trails,
        grace=0.4 if fast else 0,
    )
    current = await stream_series(symbol, frame, fanout, fast) if with_chart else None
    return data, current


def quote_fallback(symbol, with_chart, with_news, last_news, with_tape, last_trade):
    """When only SQL can supply quotes, avoid delaying a finished read by a whole frame."""
    changes = []
    if with_news:
        hub = getattr(app.state, "bulletins", None)
        if isinstance(hub, bulletins.Hub):
            if hub.packet is not last_news:
                return None
            changes.append(hub.updates.upcoming())
        elif hub is not None:
            return None
    if with_tape:
        screen = getattr(app.state, "screen", None)
        if not isinstance(screen, screen_cache.ScreenCache):
            return None
        window = screen.windows.get(symbol)
        if not window or not window.ready or time.monotonic() - window.updated > screen_cache.QUIET:
            return None
        if window.tape and (last_trade is None or fast_tape.key(window.tape["items"][0]) > last_trade):
            return None
        changes.append(window.trades.upcoming())
    return (0.055 if with_tape else 0.08 if with_chart else 0.14, changes)


@app.websocket("/ws")
async def stream(ws: WebSocket):
    if not same_origin(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    symbol, frame = PRIMARY_SYMBOL, "1m"
    last_series = None
    version, with_chart = 1, True
    last_market = None
    last_status = 0
    last_depth = 0
    with_tape, last_trade = False, None
    with_news, last_news, news_delta = False, None, False
    with_wire, sent_wire = False, None
    joined = now()
    echo = None
    desk = desktop_quotes.Desktop(getattr(app.state, "desktop_delivery", None))
    try:
        while True:
            started = time.monotonic()
            modern = version == 3 and MODE == "binance"
            alarms = []
            # Skip ranking the same monitor generation on price-only frames.
            monitor = app.state.monitor
            status = (
                None if modern and last_status and getattr(monitor, "at", None) == last_status
                else monitor.snapshot()
            )
            patch = quotes = None
            try:
                # Reuse the sparklines across clients and quote ticks. Full resync uses
                # fresh channels and the immutable per-second trail snapshot.
                fanout = getattr(app.state, "display", None) if MODE == "binance" else None
                args = symbol, frame, with_chart, fanout
                if modern:
                    fallback = None
                    if not echo and not (fanout and now() - fanout.latest < 1200):
                        fallback = quote_fallback(
                            symbol, with_chart, with_news, last_news, with_tape, last_trade
                        )
                    warm = None
                    if desk.can_render and with_chart and last_series and fanout:
                        hot = desktop_quotes.warm_candles(
                            app.state.cache, symbol, frame, fanout, last_series, series_bucket(frame)
                        )
                        if hot:
                            warm = cached_frame, last_market, symbol, frame, hot
                    state = await desk.snapshot(frame_view, *args, fallback=fallback, warm=warm)
                else:
                    state = await frame_view(*args)
                if state is None:
                    # A heartbeat with an empty quote delta retains the last confirmed
                    # chart. Never advance the timestamp of a prior sample or republish
                    # historical bars as if they were newly fetched.
                    data = series = None
                    if desk.expired:
                        last_market = last_series = None
                    elif last_market and fanout and now() - fanout.latest < 1200:
                        # The read-only NATS display can advance real tickers even
                        # while a slow history read is still preparing the chart.
                        data = fanout.market(last_market)
                        quotes = quote_delta(last_market, data)
                        last_market = data
                    else:
                        quotes = []
                else:
                    data, current = state
                    if fanout:
                        data = fanout.market(data)
                    series = current if current is not last_series else None
                    if modern and series and series == last_series:
                        series = None
                        desk.counters["unchanged_series"] += 1
                    if version >= 2:
                        patch = candle_delta(last_series, series)
                        if patch is not None:
                            series = None
                    if version == 3:
                        quotes = quote_delta(last_market, data)
                    last_series, last_market = current, data
            except psycopg.Error:
                data = series = last_market = last_series = None
            depth = tape = None
            mirrored = None
            window = None
            if version == 3 and with_chart and MODE == "binance":
                screen = getattr(app.state, "screen", None)
                if screen:
                    mirrored = screen.read(symbol, last_trade, with_tape)
                if mirrored is not None:
                    candidate, tape = mirrored
                elif desk.finish:
                    # A mirror can expire after the midpoint decision. Let
                    # the next regular frame own the Redis fallback.
                    candidate = None
                elif with_tape:
                    candidate, tape = await book_and_tape(app.state.books, symbol, last_trade)
                else:
                    candidate = await fast_book.latest(app.state.books, symbol)
                if isinstance(screen, screen_cache.ScreenCache):
                    window = screen.windows.get(symbol)
                    if with_tape and isinstance(window, screen_cache.Window):
                        alarms.append(window.trades.upcoming())
                if tape:
                    last_trade = fast_tape.key(tape["items"][0])
                if candidate and candidate["book"]["ts"] > last_depth:
                    depth = candidate
                    last_depth = depth["book"]["ts"]
            extra = {}
            if echo:
                extra["clock_echo"], echo = echo, None
            if with_news:
                hub = getattr(app.state, "bulletins", None)
                if isinstance(hub, bulletins.Hub):
                    alarms.append(hub.updates.upcoming())
                if with_wire and hub and hub.packet and now()-hub.last_success<=30000:
                    change = hub.wire.watch(hub.refreshed)
                    if change is not None and sent_wire != hub.refreshed:
                        extra["wire_update"] = change
                        sent_wire = hub.refreshed
                        hub.wire.sent += 1
                if hub and hub.packet and hub.packet is not last_news and now()-hub.last_success<=30000:
                    if news_delta and last_news and last_news["items"] is hub.packet["items"]:
                        extra["wire_revision"] = hub.packet["at"]
                    else:
                        extra["bulletins"] = {**hub.packet, "joined":joined}
                    last_news=hub.packet
            desk.check_receive()
            await ws.send_json(
                dict(
                    type="snapshot",
                    **extra,
                    depth=depth,
                    **({"tape": tape} if tape else {}),
                    market=None if quotes is not None else data,
                    quotes=quotes,
                    series=series,
                    patch=patch,
                    status=status if status and (last_status != status["at"] or version == 1) else None,
                    at=now(),
                )
            )
            if status:
                last_status = status["at"]
            cadence = 0.07 if mirrored is not None else 0.095 if with_chart else 0.16
            remaining = max(0.015, cadence - (time.monotonic() - started))
            msg = await desk.until_update(
                ws, remaining, alarms,
                fanout=fanout if modern else None, market=last_market, chart=with_chart,
                window=window if mirrored is not None else None, after=last_depth, frame=frame,
            )
            if msg is delivery.DUE or msg is delivery.WAKE:
                continue
            echo = clock_echo(msg)
            if echo and version == 3 and msg.get("type") == "clock":
                # A timing probe must not change chart, cursor or bulletin state.
                continue
            if (
                not isinstance(msg, dict)
                or msg.get("symbol") not in SYMBOLS
                or msg.get("frame") not in FRAME_MINUTES
            ):
                await ws.close(code=1008)
                return
            await desk.reset()
            version = msg.get("version") if msg.get("version") in (2, 3) else 1
            with_chart = version != 3 or msg.get("chart") is not False
            with_tape = version == 3 and with_chart and msg.get("tape") is True
            with_news = version == 3 and MODE == "binance" and msg.get("news") is True
            news_delta = with_news and msg.get("news_delta") is True
            requested = news_delta and msg.get("news_patch") is True
            if requested and not with_wire:
                # The initial HTTP response supplies the base, including after a reconnect.
                sent_wire = getattr(getattr(app.state, "bulletins", None), "refreshed", None)
            with_wire = requested
            if not with_news:
                last_news = None
            last_trade = None
            last_market = None
            last_depth = 0
            symbol, frame = msg["symbol"], msg["frame"]
            last_series = None
    except (WebSocketDisconnect, OSError, ValueError):
        pass
    finally:
        await desk.close()
