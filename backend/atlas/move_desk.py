"""Scoped, read-only feed for desktop chart navigation."""

from .market import SYMBOLS
from .move_events import LABELS

# Restrict the news join to the requested time span. Keep observations separate
# from all editorial tables, including pending and archived model work.
_FEED = """SELECT e.external_id AS id,e.title,e.published,e.received,e.author,e.symbol,e.url,
        CASE WHEN starts_with(e.external_id,'equationnews:') THEN 'wire'
          ELSE split_part(e.external_id,':',2) END AS kind,
        a.result->'score' AS score,a.result->>'reason' AS reason,
        coalesce(a.result->'links','{}'::jsonb) AS links,a.detail
        FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
        WHERE e.source='News' AND e.published BETWEEN %(start)s AND %(end)s
          AND (starts_with(e.external_id,'move:') OR starts_with(e.external_id,'equationnews:'))
        UNION ALL
        SELECT id,title,published,received,author,symbol,url,split_part(id,':',2),
               NULL,NULL,'{}'::jsonb,detail FROM market_observations
        WHERE published BETWEEN %(start)s AND %(end)s"""


def overview(db, args):
    groups = {symbol: {"count": 0, "last": 0} for symbol in SYMBOLS}
    general = 0
    for row in db.execute(
        f"""SELECT contract,count(*) AS n,max(published) AS last FROM ({_FEED}) f
        LEFT JOIN LATERAL (
            SELECT unnest(ARRAY[symbol]) AS contract WHERE symbol=ANY(%(symbols)s)
            UNION SELECT key FROM jsonb_object_keys(links) AS key WHERE key=ANY(%(symbols)s)
        ) m ON true GROUP BY contract""",
        args,
    ):
        if row["contract"]:
            groups[row["contract"]] = {"count": row["n"], "last": row["last"]}
        else:
            general = row["n"]
    return groups, general


def read(db, stamp, hours, category, symbol, scope="all"):
    statuses = {
        r["name"]: r
        for r in db.execute(
            """SELECT name,success,error,next_run FROM provider_runs WHERE starts_with(name,'Moves/') OR name='EquationNews'"""
        )
    }
    sources = []
    for key, label in {**LABELS, "eq": "方程式主频道"}.items():
        item = statuses.get("EquationNews" if key == "eq" else "Moves/" + key)
        error = (
            "等待启用"
            if not item
            else item["error"] or ("连接超时" if item["next_run"] < stamp else None)
        )
        sources.append(
            {
                "key": key,
                "label": label,
                "success": item["success"] if item else None,
                "error": error,
            }
        )
    start = stamp - hours * 3_600_000
    args = {
        "start": start,
        "end": stamp,
        "symbols": list(SYMBOLS),
        "category": category,
    }
    extra = {}
    if scope != "all":
        groups, general = overview(db, args)
        if scope == "chart" and not symbol:
            symbol = max(groups, key=lambda s: (groups[s]["count"], groups[s]["last"]))
        if scope == "general":
            symbol = None
        extra = {"contracts": groups, "general": general, "selected": symbol}
    limit = 500 if scope == "chart" else 100
    args.update(symbol=symbol, general=scope == "general", limit=limit)
    rows = db.execute(
        f"""WITH items AS MATERIALIZED (
        SELECT * FROM ({_FEED}) f
        WHERE (%(symbol)s::text IS NULL OR symbol=%(symbol)s OR links ? %(symbol)s)
          AND (NOT %(general)s OR (NOT (symbol=ANY(%(symbols)s))
               AND NOT (links ?| %(symbols)s)))
        ), totals AS (SELECT kind,count(*) AS n FROM items GROUP BY kind)
        SELECT t.kind,t.n,r.* FROM totals t LEFT JOIN LATERAL (
         SELECT id,title,published,received,author,symbol,url,score,reason,links,detail FROM items i
         WHERE i.kind=t.kind AND (%(category)s='all' OR i.kind=%(category)s)
         ORDER BY published DESC,id LIMIT %(limit)s) r ON true
         ORDER BY published DESC NULLS LAST,id""",
        args,
    )
    counts = {}
    items = []
    for row in rows:
        counts[row["kind"]] = row.pop("n")
        if not row["id"] or len(items) >= limit:
            continue
        direct = row.pop("symbol")
        links = row.pop("links")
        row["symbols"] = [s for s in SYMBOLS if s == direct or s in links]
        items.append(row)
    return {**extra, "at": stamp, "sources": sources, "counts": counts, "items": items}
