"""Receipt-window timings for the public desk. No outgoing messages or live provider calls."""

import math
from collections import defaultdict

from . import blockbeats_budget

HOUR = 3_600_000
STAGES = {
    "X": ("photos_ms", "post_ms"),
    "News": ("decision_ms", "importance_ms", "impact_ms", "verification_ms"),
}
FEEDS = (
    ("X", "X 订阅", "X"),
    ("BlockBeats", "律动 BlockBeats", "News"),
    ("Moves", "市场异动与快报", "News"),
    ("Jin10", "金十快讯", "News"),
    ("Jin10/news", "金十资讯", "News"),
    ("EquationNews", "方程式新闻", "News"),
    ("Federal Reserve", "美联储公告", "Official"),
    ("ECB Press", "欧洲央行公告", "Official"),
    ("Treasury Auctions", "美债拍卖日历", "Calendar"),
)


def provider(record):
    source = record["source"]
    if source == "News":
        key = record["id"]
        if key.startswith("jin10:news:"):
            return "Jin10/news"
        if key.startswith("jin10:"):
            return "Jin10"
        if key.startswith("blockbeats:"):
            return "BlockBeats"
        if key.startswith("move:"):
            return "Moves"
        if key.startswith("equationnews:"):
            return "EquationNews"
    if source == "Official" and record["author"] in ("Federal Reserve", "ECB Press"):
        return record["author"]
    if source == "X":
        return "X"
    if source == "Calendar" and record["author"] == "TreasuryDirect":
        return "Treasury Auctions"
    return "other"


def stats(samples):
    ordered = sorted(ms for ms in samples if type(ms) is int and ms >= 0)
    if not ordered:
        return {"n": 0, "median": None, "p95": None}
    n = len(ordered)
    return {
        "n": n,
        "median": (ordered[(n - 1) // 2] + ordered[n // 2]) // 2,
        "p95": ordered[math.ceil(0.95 * n) - 1],
    }


def health(run, stamp):
    if not run:
        return "unknown"
    if run["error"]:
        return "degraded"
    if stamp > run["deadline"]:
        return "stale"
    return "healthy" if run["success"] else "unknown"


def acquisition(item):
    """One first page for a newly seen story. No estimates for older or paged rows."""
    start, end, prior = (item.get(key) for key in ("opened", "finished", "prior"))
    published, received = item["published"], item["received"]
    if (
        item["source"] != "News"
        or type(start) is not int
        or type(end) is not int
        or not 0 < start <= end <= received
    ):
        return {}
    # Request duration includes the MCP quota reservation and response parsing.
    result = {"request": end - start, "ingest": received - end}
    if type(prior) is int and 0 < prior <= start:
        result["interval"] = end - prior
        if 0 < published <= prior:
            result["absent"] = prior - published
    return result


def summarize(name, label, source, records, run, stamp):
    seen, reviewed, queued, models, sent = [], [], [], [], []
    parts = defaultdict(list)
    access = defaultdict(list)
    buckets = [0, 0, 0, 0]
    late, invalid, pending, unconfirmed, scheduled = 0, 0, 0, 0, 0
    samples = []
    for item in records:
        stages = {}
        fetch = acquisition(item)
        for key, ms in fetch.items():
            access[key].append(ms)
        received = item["received"]
        lag = completed = accepted = None
        if item["scheduled"] is not None or item["source"] == "Calendar":
            scheduled += 1
        elif 0 < item["published"] <= received:
            lag = received - item["published"]
            late += lag >= 300000
            seen.append(lag)
            buckets[sum(lag >= edge for edge in (10000, 60000, 300000))] += 1
        else:
            invalid += 1
        if item["new_pipeline"]:
            pending += bool(item["pending"])
            if (
                not item["pending"]
                and item["completed"]
                and received <= item["completed"] <= stamp
            ):
                completed = item["completed"] - received
                reviewed.append(completed)
                timing = item["timing"]
                if isinstance(timing, dict):
                    queued.append(timing.get("queue_ms"))
                    models.append(timing.get("model_ms"))
                    for key in STAGES.get(item["source"], ()):
                        value = timing.get(key)
                        if type(value) is int and 0 <= value <= completed + 2:
                            parts[key].append(value)
                            stages[key] = value
        if item["delivery"] == "accepted" and received <= item["forwarded"] <= stamp:
            accepted = item["forwarded"] - received
            sent.append(accepted)
        elif item["delivery"] in ("unknown", "failed"):
            unconfirmed += 1
        if len(samples) < 8:
            samples.append(
                {
                    "id": item["id"],
                    "source": item["source"],
                    "title": item["title"],
                    "published": item["published"],
                    "received": received,
                    "scheduled": item["scheduled"],
                    "ingress": lag,
                    "review": completed,
                    "fetch": fetch,
                    "stages": stages,
                    "delivered": accepted,
                }
            )
    return {
        "id": name,
        "label": label,
        "source": source,
        "state": health(run, stamp),
        "limited": bool(run and run.get("limited")),
        "success": run["success"] if run else None,
        "count": len(records),
        "last": records[0]["received"] if records else None,
        "ingress": stats(seen),
        "distribution": buckets,
        "review": stats(reviewed),
        "queue": stats(queued),
        "fetch": {key: stats(values) for key, values in access.items()},
        "model": stats(models),
        "stages": {key: stats(values) for key, values in parts.items()},
        "delivered": stats(sent),
        "unconfirmed": unconfirmed,
        "late": late,
        "invalid": invalid,
        "pending": pending,
        "scheduled": scheduled,
        "recent": samples,
    }


def read(db, stamp, hours):
    # Query by receipt so delayed stories remain visible. Keep the provider's
    # publication clock separate from actual collection, review and API receipt.
    rows = db.execute(
        """SELECT e.source, e.external_id AS id, e.author, left(e.title,150) AS title,
                e.published,e.received,e.scheduled, a.completed, c.opened,c.finished,c.prior,
                (a.pipeline IS NOT DISTINCT FROM 'openai') AS new_pipeline,
                (a.result IS NULL) AS pending, a.result->'timing' AS timing,
                coalesce(x.state,n.state) AS delivery,coalesce(x.updated,n.updated) AS forwarded
             FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
             LEFT JOIN x_forward_queue x ON e.source='X' AND x.post_id=e.external_id
             LEFT JOIN news_forward_queue n ON e.source='News' AND n.post_id=e.external_id
             LEFT JOIN news_fetch_clock c ON e.source='News' AND c.post_id=e.external_id AND c.received=e.received
             WHERE e.received > %s AND e.received <= %s AND e.source=ANY(ARRAY['X','News','Official','Calendar'])
             ORDER BY e.received DESC,e.source,e.external_id""",
        (stamp - hours * HOUR, stamp),
    )
    grouped = defaultdict(list)
    for row in rows:
        grouped[provider(row)].append(row)
    runs = {
        row["name"]: row
        for row in db.execute(
            """SELECT name,success,next_run + 180000 AS deadline,
                      error IS NOT NULL AS error,
                      (error LIKE '%% HTTP 429' OR error='BlockBeats 接口限流') AS limited
               FROM provider_runs WHERE name=ANY(%s)
               UNION ALL
               SELECT 'X',last_success,at+100000,state<>'healthy',
                      state='degraded' AND detail='X HTTP 429'
                 FROM x_service_health WHERE component='X'""",
            ([k for k, _, _ in FEEDS if k != "X"],),
        )
    }
    gap = db.execute("SELECT count(*) AS n FROM x_stream_gaps").fetchone()["n"]
    feeds = [entry for entry in FEEDS if entry[0] not in (blockbeats_budget.PROVIDER,"Moves")
             or entry[0] in runs or entry[0] in grouped]
    if grouped.get("other"):
        feeds.append(("other", "其他来源", "other"))
    summary = [
        summarize(key,label,src,grouped[key],runs.get(key),stamp)
        for key,label,src in feeds
    ]
    for feed in summary:
        if feed["id"] == blockbeats_budget.PROVIDER and feed["id"] in runs:
            try:
                feed["budget"] = blockbeats_budget.display(db)
            except ValueError:
                # A corrupt local counter must not obscure the other feeds.
                feed["state"] = "degraded"
    return {
        "at": stamp,
        "hours": hours,
        "x_gaps": gap,
        "feeds": summary,
    }
