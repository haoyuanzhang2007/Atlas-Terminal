"""Bounded news desk. Review disagreement never raises the delivery score."""

from typing import Literal

Group = Literal[
    "focus", "major", "lowered", "linked", "unclear", "unverified", "pending", "all"
]


# Before the chart-only cutover these trades were stored as News with
# automatic contract links. Exclude them before counting or paging, while
# retaining move:notice and move:wire, even for stories about whales.
def editorial(alias: Literal["a", "e"] = "e"):
    return f"""({alias}.source<>'News' OR {alias}.external_id !~ '^move:(activity|liquidation|whale):')"""


LIMIT = 40
MAJOR = "a.result->>'score' IN ('4','5')"
LINKED = "jsonb_typeof(a.result->'links')='object' AND a.result->'links'<>'{}'::jsonb"
PENDING = "a.pipeline='openai' AND a.result IS NULL"
# A grade here is the final grade. Some old reviews contain no first grade.
# Never infer a prior review from confidence, sentiment or a missing link.
LOWERED = """a.result->>'score' IN ('1','2','3') AND (
   (jsonb_typeof(a.result#>'{quality,scores}')='array'
      AND jsonb_typeof(a.result#>'{quality,scores,0}')='number'
      AND jsonb_typeof(a.result#>'{quality,scores,1}')='number'
      AND a.result#>>'{quality,scores,0}' IN ('4','5')
      AND a.result#>>'{quality,scores,1}' IN ('1','2','3','4','5'))
   OR (jsonb_typeof(a.result#>'{quality,capped}')='string'
       AND btrim(a.result#>>'{quality,capped}')<>'')
)"""
UNVERIFIED = "a.result->>'news_kind'='待核实'"
UNCLEAR = """EXISTS (
    SELECT 1 FROM jsonb_each(
        CASE WHEN jsonb_typeof(a.result->'impacts')='object'
        THEN a.result->'impacts' ELSE '{}'::jsonb END
    ) d
    WHERE d.value->>'direction'='暂不明确' AND a.result->'links' ? d.key
)"""
FLAGS = {
    "major": MAJOR,
    "lowered": LOWERED,
    "linked": LINKED,
    "unclear": f"({LINKED}) AND ({UNCLEAR})",
    "unverified": UNVERIFIED,
    "pending": PENDING,
}
# Static clauses only. Archive filters also work without a separate source
# parameter but must never match X posts, government releases or calendars.
ARCHIVE = {
    "news_focus": f"({MAJOR}) OR ({LOWERED}) OR ({LINKED})",
    "news_lowered": LOWERED,
    "news_unclear": FLAGS["unclear"],
    "news_unverified": UNVERIFIED,
}
ARCHIVE = {k: f"(e.source='News' AND ({q}))" for k, q in ARCHIVE.items()}
GROUPS = ("focus", *FLAGS, "all")
_FIELDS = ", ".join(f'({q}) AS "{k}"' for k, q in FLAGS.items())
_TOTALS = ", ".join(f'count(*) FILTER (WHERE "{k}") AS "{k}"' for k in GROUPS)
_WINDOW = f"""WITH ratings AS (
    SELECT e.external_id,e.received,{_FIELDS}
    FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
    WHERE e.source='News' AND {editorial()} AND e.received>%(since)s AND e.received<=%(until)s
), ranked AS MATERIALIZED (
    SELECT *,("major" OR "lowered" OR "linked") AS "focus",TRUE AS "all" FROM ratings
) SELECT {_TOTALS},ARRAY(
    SELECT external_id FROM ranked WHERE "{{group}}"
    ORDER BY received DESC,external_id DESC LIMIT %(limit)s
) AS ids FROM ranked"""


def read(db, since, until, group, columns):
    if group not in GROUPS:
        raise ValueError("Invalid news group")
    row = db.execute(
        _WINDOW.replace("{group}", group),
        {"since": since, "until": until, "limit": LIMIT},
    ).fetchone()
    ids = row.pop("ids")
    items = []
    if ids:
        items = db.execute(
            "SELECT "
            + columns
            + """ FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
            WHERE e.source='News' AND e.external_id=ANY(%s::text[])
            ORDER BY e.received DESC,e.external_id DESC""",
            (ids,),
        ).fetchall()
    return {
        "since": since,
        "asof": until,
        "group": group,
        "totals": row,
        "limit": LIMIT,
        "items": items,
    }
