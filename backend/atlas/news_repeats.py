"""Avoid a second interruption for an unchanged BlockBeats / Jin10 headline.

Every original and its independent review remain searchable. This operates only
at delivery time, after inference, not on ingestion or importance scores.
"""

import re
import unicodedata

WINDOW = 45 * 60_000
PREFIX = re.compile(
    r"^(?:blockbeats\s*消息\s*,\s*(?:[0-9]{1,2}\s*月\s*[0-9]{1,2}\s*日\s*,\s*)?"
    r"|金十数据\s*(?:[0-9]{1,2}\s*月\s*[0-9]{1,2}\s*日\s*)?讯\s*[,:\s]+)"
)
ENVELOPE = re.compile(r"^【([^【】]+)】$")


def headline(text):
    # Preserve order, signs, precision, units, negation and questions.
    text = unicodedata.normalize("NFKC", text).strip().casefold().rstrip("。")
    text = ENVELOPE.sub(r"\1", PREFIX.sub("", text))
    return " ".join(text.split())


def direction_map(result):
    links, impacts = result.get("links"), result.get("impacts", {})
    if not isinstance(links, dict) or not isinstance(impacts, dict):
        return None
    directions = {}
    for key in links:
        impact = impacts.get(key)
        if not isinstance(impact, dict) or not isinstance(impact.get("direction"), str):
            return None
        directions[key] = impact["direction"]
    return directions


def repetition(db, job, result, completed):
    ident = job["external_id"]
    if not ident.startswith(("blockbeats:", "jin10:", "move:wire:", "move:notice:", "equationnews:")):
        return None
    title = headline(job["title"])
    directions = direction_map(result)
    if directions is None or len(title) < 12 or len(title) > 512:
        return None
    # Keep independent third-party corroboration visible. Only compare
    # the new wires with one another, never collapse them into domestic feeds.
    other = {"blockbeats":["jin10"],"jin10":["blockbeats"],
             "move":["equationnews"],"equationnews":["move"]}[ident.split(":")[0]]
    # Serialise the very small, final release decision, never the model call.
    db.execute("SELECT pg_advisory_xact_lock(178220,22)")
    peers = db.execute(
        """SELECT e.external_id,e.title,a.detail,a.result,a.notify,q.state
           FROM event_items e JOIN event_ai a USING(source,external_id)
           LEFT JOIN news_forward_queue q ON q.post_id=e.external_id
           WHERE e.source='News' AND split_part(e.external_id,':',1)=ANY(%s)
             AND e.received BETWEEN %s AND %s
             AND e.published BETWEEN %s AND %s
             AND a.pipeline='openai' AND a.result IS NOT NULL AND a.completed IS NOT NULL
             AND NOT (a.result ?| ARRAY['notice_duplicate','notice_stale'])
           ORDER BY a.completed ASC,e.external_id LIMIT 180""",
        (
            other,
            completed - WINDOW,
            completed + 5_000,
            job["published"] - WINDOW,
            job["published"] + WINDOW,
        ),
    )
    for peer in peers:
        prior = peer["result"]
        if (
            not isinstance(prior, dict)
            or headline(peer["title"]) != title
            or type(prior.get("score")) is not int
            or prior["score"] < result["score"]
            or prior.get("news_kind") != result.get("news_kind")
            or direction_map(prior) != directions
        ):
            continue
        # If both articles carry additional facts, a matching headline alone
        # is not enough to silence an update or a correction.
        details = {
            headline(text) for text in (job.get("detail"), peer["detail"]) if text
        }
        if len(details - {title}) > 1:
            continue
        return {
            "id": peer["external_id"],
            "popup": prior["score"] >= 4 and result["score"] >= 4,
            "telegram": bool(
                peer["notify"]
                and peer["state"] in ("queued", "sending", "accepted", "unknown")
            ),
        }
    return None
