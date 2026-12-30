"""Point-in-time evidence for the two US market briefs. Times in UTC ms in storage."""

from datetime import datetime
from zoneinfo import ZoneInfo

from .market import MINUTE, SYMBOLS

NY = ZoneInfo("America/New_York")
BJ = ZoneInfo("Asia/Shanghai")
HOUR = 60 * MINUTE


def clock(ms, zone=NY):
    return datetime.fromtimestamp(ms / 1000, zone).strftime("%m-%d %H:%M")


def pct(a, b):
    return round(100 * (a / b - 1), 3) if a is not None and b else None


def market_rows(db, cutoff, start):
    # Use only already received, fully closed minutes. Endpoint tolerances are
    # deliberately small so late or newly listed contracts do not lead rankings.
    end = cutoff // MINUTE * MINUTE
    rows = db.execute(
        """
        SELECT symbol,ts,o,c,vol FROM candles WHERE closed AND ts >= %s AND ts < %s
        AND received <= %s AND symbol=ANY(%s) ORDER BY symbol,ts
    """,
        (min(start, end - 2 * HOUR), end, cutoff, list(SYMBOLS)),
    ).fetchall()
    by_symbol = {s: [] for s in SYMBOLS}
    for row in rows:
        by_symbol[row["symbol"]].append(row)
    metrics = []
    for symbol, rows in by_symbol.items():
        window = [r for r in rows if r["ts"] >= start]
        first, last = (window[0], window[-1]) if window else (None, None)
        recent = [r for r in window if r["ts"] >= end - HOUR]
        previous = [r for r in rows if end - 2 * HOUR <= r["ts"] < end - HOUR]
        fresh = bool(last and last["ts"] >= end - 3 * MINUTE)
        aligned = fresh and first["ts"] < start + 3 * MINUTE
        hour = recent and recent[0]["ts"] < end - HOUR + 3 * MINUTE
        v0 = sum(r["vol"] for r in previous)
        volume = (
            round(sum(r["vol"] for r in recent) / v0, 2)
            if fresh and v0 and min(len(previous), len(recent)) >= 58
            else None
        )
        metrics.append(
            {
                "symbol": symbol,
                "price": last["c"] if last else None,
                "asof": clock(last["ts"] + MINUTE) if last else None,
                "fresh": fresh,
                "change": pct(last["c"], first["o"]) if aligned else None,
                "hour": pct(last["c"], recent[0]["o"]) if fresh and hour else None,
                "vol_ratio": volume,
            }
        )
    # One round trip for both hour edges and all contracts. The table uses
    # exchange observation time, so never include an observation on/after the edge.
    rows = db.execute(
        """
        SELECT targets.symbol,edges.edge,x.oi
        FROM unnest(%s::text[]) targets(symbol)
        CROSS JOIN unnest(%s::bigint[]) edges(edge)
        LEFT JOIN LATERAL (
          SELECT (d.payload->>'oi')::float8 AS oi
          FROM derivative_minutes d
          WHERE d.symbol=targets.symbol AND d.name='open-interest'
            AND d.bucket >= edges.edge-%s AND d.bucket < edges.edge AND d.ts < edges.edge
          ORDER BY d.bucket DESC LIMIT 1
        ) x ON TRUE""",
        (list(SYMBOLS), [end - HOUR, end], 3 * MINUTE),
    ).fetchall()
    points = {(row["symbol"], row["edge"]): row["oi"] for row in rows}
    for item in metrics:
        symbol = item["symbol"]
        item["oi_hour"] = pct(
            points.get((symbol, end)), points.get((symbol, end - HOUR))
        )
    return sorted(
        metrics, key=lambda m: -abs(m["change"]) if m["change"] is not None else 1
    )


def news_items(db, start, cutoff):
    # Window is half open on knowledge time. A late publication missed by
    # 03:25 ET is included in the next edition and identified as late.
    rows = db.execute(
        """
        WITH candidates AS (
          SELECT e.source,e.external_id,e.author,e.url,e.published,e.received,v.title,
            greatest(e.received,e.published) AS visible,
            CASE WHEN a.completed<=%(end)s AND e.title=v.title THEN a.result END AS ai
          FROM event_items e
          JOIN LATERAL (SELECT title,scheduled FROM event_versions WHERE source=e.source
            AND external_id=e.external_id AND seen<=%(end)s ORDER BY seen DESC LIMIT 1) v ON true
          LEFT JOIN event_ai a USING(source,external_id)
          WHERE e.source IN ('News','X','Official','Calendar')
            AND (e.published>%(start)s OR e.received>%(start)s)
            AND e.published<=%(end)s AND e.received<=%(end)s
            AND (v.scheduled IS NULL OR v.scheduled<=%(end)s)
        ), ranked AS (
          SELECT source,external_id,author,url,published,received,visible,title,
            ai->>'summary' AS summary, (ai->>'score')::int AS importance,
            coalesce(ai->>'news_kind', ai->>'category') AS kind,
            row_number() OVER (PARTITION BY source,coalesce(author,source),visible/7200000
              ORDER BY (ai->>'score')::int DESC NULLS LAST,visible DESC,external_id) AS rank
          FROM candidates WHERE NOT (source='X' AND coalesce(ai->>'category','') IN ('noise','promotion'))
        ) SELECT * FROM ranked WHERE rank<=4 OR importance>=4
          ORDER BY coalesce(importance>=4,false) DESC,rank,importance DESC NULLS LAST,visible DESC,external_id
          LIMIT 160
        """,
        {"start": start, "end": cutoff},
    ).fetchall()
    return [
        {
            "id": i,
            "time": clock(r["published"]),
            "published": r["published"],
            "available": clock(r["visible"]),
            "late": r["published"] <= start
            or r["received"] - r["published"] >= 5 * MINUTE,
            "source": r["author"] or r["source"],
            "channel": r["source"],
            "external_id": r["external_id"],
            "kind": r["kind"],
            "url": r["url"],
            "title": r["title"][:600],
            "ai_summary": r["summary"],
            "importance": r["importance"],
        }
        for i, r in enumerate(rows, 1)
    ]


def agenda(db, cutoff):
    """Separate known, upcoming dates from already released news."""
    rows = db.execute(
        """
        SELECT e.source,e.author,v.title,v.scheduled FROM event_items e
        JOIN LATERAL (SELECT title,scheduled FROM event_versions
                      WHERE source=e.source AND external_id=e.external_id AND seen<=%s
                      ORDER BY seen DESC LIMIT 1) v ON true
        WHERE e.source IN ('Official','Calendar') AND e.received<=%s
          AND v.scheduled>%s AND v.scheduled<=%s
        ORDER BY v.scheduled,e.source,e.external_id LIMIT 8
        """,
        (cutoff, cutoff, cutoff, cutoff + 24 * HOUR),
    ).fetchall()
    return [
        {
            "title": r["title"][:160],
            "time": clock(r["scheduled"]),
            "scheduled": r["scheduled"],
            "source": r["author"] or r["source"],
        }
        for r in rows
    ]


def candle_tracks(db, stars, cutoff):
    # Preserve the time axis: a missing minute invalidates its whole aggregate.
    tracks = {}
    for symbol in stars:
        rows = db.execute(
            """SELECT ts,o,h,l,c,vol FROM candles WHERE symbol=%s AND closed
            AND ts >= %s AND ts < %s AND received <= %s ORDER BY ts""",
            (
                symbol,
                cutoff // HOUR * HOUR - 24 * HOUR,
                cutoff // MINUTE * MINUTE,
                cutoff,
            ),
        ).fetchall()
        tracks[symbol] = {
            frame: aggregate(rows, cutoff, minutes, count)
            for frame, minutes, count in [("5m", 5, 36), ("1h", 60, 24)]
        }
    return tracks


def aggregate(rows, cutoff, minutes, count):
    width = minutes * MINUTE
    end = cutoff // width * width
    start = end - count * width
    groups = [[] for _ in range(count)]
    for r in rows:
        if start <= r["ts"] < end:
            groups[(r["ts"] - start) // width].append(r)
    bars = []
    for i, group in enumerate(groups):
        ts = start + i * width
        if len(group) != minutes:
            bars.append(None)
            continue
        bars.append(
            {
                "time": clock(ts),
                "o": group[0]["o"],
                "h": max(r["h"] for r in group),
                "l": min(r["l"] for r in group),
                "c": group[-1]["c"],
                "vol": round(sum(r["vol"] for r in group), 4),
            }
        )
    return bars
