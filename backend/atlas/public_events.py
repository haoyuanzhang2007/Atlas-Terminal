"""Read-side contract for desktop reviews. Never edits stored model results."""

from . import event_labels, news_watch
from .market import SYMBOLS

COLUMNS = """e.source,e.external_id AS id,e.title,e.symbol,e.published,e.received,e.url,e.author,e.scheduled,
    a.result - 'transcripts' - 'quote' AS ai,
    (length(e.title)>480 OR coalesce(a.result ? 'quote',false)
     OR (e.source='X' AND a.result IS NULL AND a.detail IS NOT NULL)
     OR coalesce(jsonb_array_length(a.result->'transcripts'),0)>0
     OR (e.source='News' AND coalesce(a.detail,'') NOT IN ('',e.title))) AS has_detail,
    (a.pipeline IS NOT DISTINCT FROM 'openai' AND a.result IS NULL) AS ai_pending,
    (a.source IS NOT NULL AND a.pipeline IS NULL AND a.result IS NULL) AS ai_archived,
    (SELECT array_agg(entity ORDER BY entity) FROM event_entities x
     WHERE x.source=e.source AND x.external_id=e.external_id) AS entities"""


# Keep the descending publication index scan. Test membership against
# the indexed link set once, and consult the review table by primary key
# only for provisional candidates (including ties at the 100th timestamp).
RELATED = f"""
    WITH page AS MATERIALIZED (
        SELECT e.published,e.source,e.external_id FROM event_items e
        WHERE {news_watch.editorial()} AND (e.symbol=%(symbol)s
           OR (e.source='X' AND e.external_id=ANY(%(posts)s::text[]))
           OR (e.source,e.external_id) IN (
             SELECT source,external_id FROM event_ai WHERE result->'links' ? %(symbol)s)
           OR (e.published >= (SELECT min(published) FROM
                    (SELECT published FROM event_items ORDER BY published DESC LIMIT 100) recent)
               AND (SELECT a.result IS NOT NULL FROM event_ai a
                    WHERE a.source=e.source AND a.external_id=e.external_id) IS NOT TRUE))
        ORDER BY e.published DESC,e.source,e.external_id LIMIT 224
    ) SELECT {COLUMNS}
    FROM page p JOIN event_items e USING (source,external_id)
    LEFT JOIN event_ai a USING(source,external_id)
    ORDER BY p.published DESC,p.source,p.external_id"""


def review(value):
    if not value or not isinstance(value, dict):
        return None
    raw = value.get("links")
    if isinstance(raw, dict) and all(k in SYMBOLS for k in raw):
        return value
    # Some old reviews have only a rating. The desktop expects a mapping
    # even when no instrument was identified.
    links = (
        {k: v for k, v in raw.items() if k in SYMBOLS} if isinstance(raw, dict) else {}
    )
    return {**value, "links": links}


def annotate(events, catalog):
    for event in events:
        if "ai" in event:
            event["ai"] = review(event["ai"])
    event_labels.annotate(events, catalog)
    for event in events:
        if event["source"] == "X" and "x_refs" in event:
            # Direct chart links and model attribution are distinct. In
            # particular, a navigation-only mention has no impact direction.
            explicit = ["binance:" + s for s in event["x_refs"]]
            rated = ["binance:" + s for s in (event.get("ai") or {}).get("links", {})]
            event["related_instruments"] = list(dict.fromkeys(explicit + rated))
