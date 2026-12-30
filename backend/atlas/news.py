"""Shared ingestion, checkpoints and Telegram relay for the News topic."""

import os
import threading

from .event_ai import enqueue
from .market import now
from .store import connect


def collect_pages(page_request, floor, parse, *, head_since=None, clock=None):
    cursor = None
    cursors = set()
    events = {}
    while True:
        page = page_request(cursor)
        rows = [parse(item) for item in page["items"]]
        if cursor is None and clock is not None:
            clock.page(rows)
        # A source can publish out of order. Reconsider only rows already
        # received on this head page. Keep the original paging boundary,
        # never extend into a backlog or re-open pre-launch history.
        minimum = floor
        if cursor is None and head_since is not None:
            minimum = min(floor, max(head_since, floor - 900_000, now() - 1_800_000))
        for row in rows:
            if row[2] >= minimum:
                events[row[0]] = row
        if not page["has_more"] or any(row[2] < floor for row in rows):
            return sorted(events.values(), key=lambda row: (row[2], row[0]))
        cursor = page["next_cursor"]
        if not isinstance(cursor, str) or not cursor or cursor in cursors or not rows:
            raise ValueError("新闻分页未推进")
        cursors.add(cursor)


def sync_news(connection, cursor_key, author, since, collect_rows, *, clock=None):
    with connection() as db:
        checkpoint = db.execute(
            "SELECT cursor_value FROM source_cursors WHERE source=%s", (cursor_key,)
        ).fetchone()
    floor = max(since, int(checkpoint["cursor_value"]) if checkpoint else since)
    rows = collect_rows(floor)
    if not rows:
        if clock is not None:
            clock.committed([], now())
        return
    inserted = []
    with connection() as db:
        received = now()
        known = set()
        if len(rows) > 1:
            known = {
                r["external_id"]
                for r in db.execute(
                    "SELECT external_id FROM event_items WHERE source='News' AND external_id=ANY(%s)",
                    ([r[0] for r in rows],),
                )
            }
        for ident, title, published, url, detail in rows:
            if ident in known:
                continue
            added = db.execute(
                """INSERT INTO event_items(source,external_id,title,symbol,published,received,url,author)
                VALUES('News',%s,%s,'MACRO',%s,%s,%s,%s)
                ON CONFLICT(source,external_id) DO NOTHING RETURNING external_id""",
                (ident, title, published, received, url, author),
            ).fetchone()
            if added:
                enqueue(db, "News", ident, received, detail)
                inserted.append(ident)
        newest = max(row[2] for row in rows)
        if not checkpoint or newest > int(checkpoint["cursor_value"]):
            db.execute(
                """INSERT INTO source_cursors VALUES(%s,%s) ON CONFLICT(source)
                           DO UPDATE SET cursor_value=greatest(source_cursors.cursor_value::bigint,
                           excluded.cursor_value::bigint)::text""",
                (cursor_key, str(newest)),
            )
    if clock is not None:
        clock.committed(inserted, received)


def report(provider, error, delay, *, clock=None):
    ts = now()
    with connect() as db:
        db.execute(
            """INSERT INTO provider_runs VALUES(%s,%s,%s,%s,%s)
                   ON CONFLICT(name) DO UPDATE SET attempted=excluded.attempted,
                   success=coalesce(excluded.success,provider_runs.success),error=excluded.error,
                   next_run=excluded.next_run""",
            (provider, ts, ts if error is None else None, error, ts + delay * 1000),
        )
        if clock is not None and not error and clock.pending:
            db.commit()
            clock.store(db, ts)


def main():
    import httpx

    from .integrations import TelegramSender
    from .telegram_topics import configured_topics
    from .x_stream import forward_loop, secret

    chat = secret("telegram_chat")
    topics = configured_topics(chat, os.environ["ATLAS_TELEGRAM_TOPICS"])
    if "news" not in topics:
        raise ValueError("缺少 News 投递话题")
    with httpx.Client() as client:
        sender = TelegramSender(secret("telegram_token"), chat, client, topics=topics)
        forward_loop(sender, threading.Event(), "news")


if __name__ == "__main__":
    main()
