"""Short chart markers, grouped by the time of the source and a specific contract.

Return the same public X evidence as the trader desk. Full text, quote context and
image transcription stay on the authenticated story route, outside chart responses.
"""

from . import x_navigation

LIMIT = 150
X_SCAN = 1200


def _traders(db, symbol, start, end):
    rows, limited = x_navigation.read_range(db, start, end, X_SCAN)
    matches = [
        marks[symbol]
        for _, marks in rows
        if symbol in marks and start <= marks[symbol]["ts"] <= end
    ]
    return matches[:LIMIT], limited or len(matches) > LIMIT


def read(db, symbol, first, last, *, subscriptions=True):
    # Limits are independent. A busy signal stream cannot crowd out an X post
    # or a release. Return explicit coverage rather than suggesting completeness.
    events = db.execute(
        """SELECT CASE WHEN starts_with(e.external_id,'move:activity:') THEN published-1
            ELSE coalesce(scheduled,published) END AS ts,left(title,420) AS label,'event' AS kind,
        e.external_id AS id,e.source,e.author,e.url,e.received,e.scheduled,a.result->'score' AS score,
        left(a.result->>'reason',240) AS assessment, a.result->'impacts'->(%s::text) AS impact,
        (a.pipeline IS NOT DISTINCT FROM 'openai' AND a.result IS NULL) AS pending
        FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
        WHERE e.source <> 'X' AND (CASE WHEN a.result IS NOT NULL THEN coalesce(a.result->'links' ? %s,false)
               ELSE e.symbol=%s OR (e.symbol='MACRO' AND e.source IN ('Official','Calendar')) END)
        AND coalesce(scheduled,published) BETWEEN %s AND %s
        AND CASE WHEN starts_with(e.external_id,'move:activity:') THEN published-1
            ELSE coalesce(scheduled,published) END BETWEEN %s AND %s
        ORDER BY ts DESC,e.source,e.external_id LIMIT %s""",
        (symbol, symbol, symbol, first, last + 1, first, last, LIMIT + 1),
    ).fetchall()
    observations = db.execute(
        """SELECT CASE WHEN starts_with(id,'move:activity:') THEN published-1 ELSE published END AS ts,
        title AS label,'event' AS kind,id,'市场异动' AS source,
        author,url,received,detail AS assessment FROM market_observations
        WHERE symbol=%s AND published BETWEEN %s AND %s
        AND CASE WHEN starts_with(id,'move:activity:') THEN published-1 ELSE published END BETWEEN %s AND %s
        ORDER BY ts DESC,id LIMIT %s""",
        (symbol, first, last + 1, first, last, LIMIT + 1),
    ).fetchall()
    for event in events:
        event["impact"] = x_navigation.impact_value(event["impact"])
    posts, x_limited = (
        _traders(db, symbol, first, last) if subscriptions else ([], False)
    )
    signals = db.execute(
        """SELECT p.at AS ts,p.rule AS label,'signal' AS kind,p.id,left(p.detail,520) AS detail,
        p.severity,p.lifecycle,p.invalidation_price,
        COALESCE(p.features->>'direction', CASE WHEN p.rule='rvol20:v1' AND c.closed THEN
            CASE WHEN c.c>c.o THEN 'bar_up' WHEN c.c<c.o THEN 'bar_down' ELSE 'bar_flat' END END) AS direction
        FROM previews p LEFT JOIN candles c ON c.symbol=p.symbol AND c.ts=p.at
        WHERE p.symbol=%s AND p.at BETWEEN %s AND %s
        AND (p.rule IS DISTINCT FROM 'rvol20:v1' OR p.features ? 'body_atr')
        ORDER BY p.at DESC,p.id LIMIT %s""",
        (symbol, first, last, LIMIT + 1),
    ).fetchall()
    marks = sorted(
        events[:LIMIT] + observations[:LIMIT] + posts + signals[:LIMIT],
        key=lambda m: m["ts"],
    )
    return {
        "markers": marks,
        "coverage": {
            "start": first,
            "end": last,
            "events": len(events) > LIMIT or len(observations) > LIMIT,
            "posts": x_limited,
            "signals": len(signals) > LIMIT,
        },
    }
