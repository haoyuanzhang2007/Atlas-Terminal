"""Evidence for X navigation shared by story filters and chart markers.

Keys include both PostgreSQL row revisions. The small cache holds public marker
fields only. It is never used to infer an impact or mutate a stored review.
"""

from collections import OrderedDict
from threading import Lock

from . import trader_desk
from .trader_evidence import text

CACHE_SIZE = 4096
cache_lock = Lock()
cache = OrderedDict()


def project(row):
    item, _, _ = trader_desk.project(row)
    return _markers(row, item)


def index_post(row):
    """Return the owner projection and seed only the public marker fields."""
    entry = trader_desk.project(row)
    _remember({_key(row): _markers(row, entry[0])})
    return entry


def _markers(row, item):
    ai = row.get("ai") if isinstance(row.get("ai"), dict) else {}
    impacts = ai.get("impacts") or {}
    links = ai.get("links")
    result = {}
    for symbol, proof in item["links"].items():
        origin = proof.get("source") or "正文"
        note = next((n for n in item["notes"] if n["symbol"] == symbol), None)
        evidence = origin + "提及"
        if note:
            evidence = " · ".join(
                k for k in (origin, note["actor"], note["action"], note["side"]) if k
            )
            if note.get("opposed"):
                evidence += " · 多空记录并存"
        elif proof["basis"] == "prior":
            evidence = origin + "标的"
        impact = (
            impacts.get(symbol)
            if isinstance(impacts, dict) and isinstance(links, dict) and symbol in links
            else None
        )
        result[symbol] = {
            "id": item["id"],
            "label": item["title"][:420],
            "kind": "event",
            "source": "X",
            "ts": item["published"],
            "received": item.get("received"),
            "url": item.get("url"),
            "author": item["author"],
            "score": item["score"],
            "pending": item["pending"],
            "basis": evidence,
            "assessment": item["summary"][:240] or None,
            "impact": impact_value(impact),
        }
    return result


def impact_value(impact):
    if not isinstance(impact, dict):
        return None
    direction = impact.get("direction")
    if direction not in ("利好", "利空", "中性", "暂不明确"):
        return None
    return {"direction": direction, "reason": text(impact.get("reason"), 240)}


_X_VERSION = """e.external_id AS id, e.tableoid::text AS table_rev, e.published,
               e.xmin::text AS post_rev,a.xmin::text AS review_rev"""


def _key(row):
    return tuple(
        row[k] for k in ("table_rev", "id", "published", "post_rev", "review_rev")
    )


def _remember(fresh):
    with cache_lock:
        cache.update(fresh)
        while len(cache) > CACHE_SIZE:
            cache.popitem(last=False)


def _resolve(db, versions):
    # Do not retain raw posts, image context or pending job details. Revise
    # immediately when the post or its model review has been replaced.
    keys = [_key(row) for row in versions]
    with cache_lock:
        found = {k: cache[k] for k in keys if k in cache}
        for k in found:
            cache.move_to_end(k)
    ids = [k[1] for k in keys if k not in found]
    if ids:
        rows = db.execute(
            f"""SELECT {_X_VERSION},e.title,e.author,e.received,e.url,a.result AS ai,
            CASE WHEN a.result IS NULL THEN a.detail END AS context,
            (a.pipeline IS NOT DISTINCT FROM 'openai' AND a.result IS NULL) AS pending
            FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
            WHERE e.source='X' AND e.external_id=ANY(%s)""",
            (ids,),
        ).fetchall()
        fresh = {_key(row): project(row) for row in rows}
        _remember(fresh)
        found.update(fresh)
        # A review committed between the two reads. Serve the newer version
        # under its own transaction key, never cache it against the old one.
        by_id = {k[1]: k for k in fresh}
        keys = [by_id.get(k[1], k) for k in keys]
    return [(key[1], found[key]) for key in keys if key in found]


def read_range(db, start, end, limit):
    versions = db.execute(
        f"""SELECT {_X_VERSION}
        FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
        WHERE e.source='X' AND e.published BETWEEN %s AND %s
        ORDER BY e.published DESC,e.external_id LIMIT %s""",
        (start, end, limit + 1),
    ).fetchall()
    return _resolve(db, versions[:limit]), len(versions) > limit


def basis(rows):
    return {s: m["basis"] for s, m in rows.items()}


def direct(db, *, ids=None, since=0, until=4102444800000):
    if ids is not None and not ids:
        return {}
    clause = (
        "e.external_id=ANY(%s)"
        if ids is not None
        else "e.received>%s AND e.received<=%s"
    )
    args = (list(ids),) if ids is not None else (since, until)
    versions = db.execute(
        f"""SELECT {_X_VERSION}
        FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
        WHERE e.source='X' AND {clause}""",
        args,
    )
    result = {}
    while batch := versions.fetchmany(256):
        for key, rows in _resolve(db, batch):
            if rows:
                result[key] = basis(rows)
    return result


def attach(db, items, *, refs=None):
    selected = [e for e in items if e["source"] == "X"]
    if not selected:
        return
    if refs is None:
        refs = direct(db, ids=[e["id"] for e in selected])
    for item in selected:
        item["x_refs"] = refs.get(item["id"], {})


def matching(index, symbols=None):
    if symbols is None:
        return list(index)
    wanted = set(symbols)
    return [key for key, refs in index.items() if not wanted.isdisjoint(refs)]
