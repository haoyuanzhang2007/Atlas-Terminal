"""Push public information updates to desktop sessions without per-reader polling."""

import asyncio
import json
import logging
from contextlib import aclosing

import psycopg

from .public_events import annotate, review
from .desktop_delivery import Bell
from .market import now
from .store import connection_options
from .wire_cache import PublicWire
from .x_attachment import public_attachment
from . import x_navigation
from .trader_evidence import link_evidence

HOUR = 3_600_000
FRESH = 60_000
MAX_ITEMS = 60
MAX_CHARS = 14_000
LOG = logging.getLogger(__name__)


def text_mentions(title):
    """Provisional navigation only. An account name, URL, or casual 'link' isn't a trade."""
    return list(link_evidence(title,None,[],[],{}))


def read(db, stamp):
    """The whole window is rechecked. Concurrent commits and identical clocks are safe."""
    rows = db.execute(
        """SELECT e.external_id AS id,e.source,e.published,e.received,e.author,e.title,e.url,e.symbol,e.scheduled,
          a.completed, a.result AS ai,
          CASE WHEN e.source='News' THEN a.detail END AS body,
          CASE WHEN e.source='X' THEN a.detail END AS x_context,
          (a.pipeline IS NOT DISTINCT FROM 'openai' AND a.result IS NULL) AS ai_pending
           FROM event_items e LEFT JOIN event_ai a USING(source,external_id)
           WHERE e.received BETWEEN %s AND %s
             AND e.source=ANY(ARRAY['X','News','Official','Calendar'])
           ORDER BY e.received DESC,e.source DESC,e.external_id DESC LIMIT 512""",
        (stamp - HOUR, stamp + 5000),
    ).fetchall()
    # Signature includes ordinary headlines. They wake the active desk independently
    # of the smaller set of messages entitled to take over the screen.
    identity = [
        (
            r["source"],
            r["id"],
            r["received"],
            r["published"],
            r["completed"],
            r["scheduled"],
            r["title"],
        )
        for r in rows
    ]
    official = [r for r in rows if r["source"] in ("Official", "Calendar")]
    if official:
        catalog = db.execute(
            "SELECT * FROM event_entity_registry ORDER BY id"
        ).fetchall()
        annotate(official, catalog)
    return identity, select(rows, stamp)


def select(rows, stamp):
    cards = []
    for row in rows:
        source = row["source"]
        ai = review(row.get("ai")) or {}
        # Discovery time for X is receipt. A later image review updates the card
        # in place. News becomes eligible only when its editorial score is ready.
        if source == "News":
            if ai.get("score", 0) < 4 or not row.get("completed"):
                continue
            if ai.get("notice_stale") or (ai.get("notice_duplicate") or {}).get("popup"):
                continue
            at = max(row["received"], row["completed"])
        elif (
            source == "X"
            or source in ("Official", "Calendar")
            and row.get("importance", 0) >= 4
        ):
            at = row["received"]
        else:
            continue
        if row.get("scheduled") or not (stamp - HOUR <= at <= stamp + 5000):
            continue
        if source != "X" and not (
            stamp - 24 * HOUR <= row["published"] <= stamp + FRESH
        ):
            continue
        # Only public source material, never the queued X fetch context, account,
        # trigger or Telegram routing data. Large sources use the same detail path.
        card = {
            k: row.get(k)
            for k in (
                "source",
                "id",
                "author",
                "title",
                "url",
                "symbol",
                "published",
                "received",
                "importance",
                "topic_label",
                "related_instruments",
                "ai_pending",
                "completed",
            )
        }
        card["announce_at"] = at
        card["ai"] = {
            k: ai[k]
            for k in (
                "score",
                "confidence",
                "reason",
                "links",
                "impacts",
                "summary",
                "category",
                "observations",
                "chart_sources",
                "news_kind",
                "summary_basis",
                "quality",
                "impact_model",
                "evidence",
                "model",
                "reviewed",
            )
            if k in ai
        } or None
        if source == "News":
            card["body"] = row.get("body")
        elif source == "X":
            card["quote"], card["photo_count"] = public_attachment(
                row.get("x_context"), ai.get("quote")
            )
            card["transcripts"] = ai.get("transcripts")
            card["x_refs"] = x_navigation.basis(
                x_navigation.project({**row, "context": row.get("x_context")})
            )
            if not ai:
                card["mentions"] = text_mentions(row["title"])
        if len(json.dumps(card, ensure_ascii=False)) > MAX_CHARS:
            card.update(title=card["title"][:480], has_detail=True)
            for key in ("body", "quote", "transcripts"):
                card.pop(key, None)
        cards.append(card)
    cards.sort(
        key=lambda row: (row["announce_at"], row["source"], row["id"]), reverse=True
    )
    return cards[:MAX_ITEMS]


class Hub:
    """One listener and one immutable public snapshot per API process."""

    def __init__(self, connection, public_feed=None):
        self.connection = connection
        self.public_feed = public_feed
        self.wake_feed = asyncio.Event()
        self.changed = asyncio.Event()
        self.updates = Bell()
        self.packet = None
        self.identity = None
        self.last_success = 0
        self.wire = PublicWire()
        self.refreshed = -1

    def fetch(self):
        stamp = now()
        with self.connection() as db:
            return read(db, stamp)

    async def warm(self):
        """Prepare only a requested public list, independently of urgent alerts."""
        while True:
            await self.wake_feed.wait()
            await asyncio.sleep(0.007)
            self.wake_feed.clear()
            if not self.wire.requested():
                continue
            try:
                await asyncio.to_thread(self.wire.respond, self.public_feed)
            except Exception as exc:
                # Optimization failure cannot stop LISTEN or delay the popup.
                self.wire.warm_errors += 1
                LOG.warning("Public wire preparation failed: %s", type(exc).__name__)

    async def refresh(self):
        while True:
            self.changed.clear()
            revision = self.wire.revision
            try:
                identity, items = await asyncio.to_thread(self.fetch)
            except (psycopg.Error, OSError, ValueError, TypeError, KeyError) as exc:
                LOG.warning("Public news refresh failed: %s", type(exc).__name__)
                await asyncio.sleep(1)
                continue
            self.last_success = now()
            if (
                self.packet is None
                or identity != self.identity
                or revision != self.refreshed
                or items != self.packet["items"]
            ):
                if self.packet and items == self.packet["items"]:
                    # Ordinary stories advance the wire but don't retransmit
                    # long posts and image transcripts to modern readers.
                    items = self.packet["items"]
                self.identity = identity
                self.refreshed = revision
                version = max(self.last_success, (self.packet or {}).get("at", 0) + 1)
                self.packet = {"at": version, "items": items}
                self.updates.ring()
            try:
                await asyncio.wait_for(self.changed.wait(), timeout=10)
                # Paired updates and a burst of incoming articles yield one query.
                await asyncio.sleep(0.025)
            except TimeoutError:
                pass

    async def listen(self):
        while True:
            try:
                opts = connection_options() | {"application_name": "atlas_bulletins"}
                async with await psycopg.AsyncConnection.connect(
                    **opts, autocommit=True
                ) as db:
                    await db.execute("LISTEN atlas_wire")
                    self.wire.connected(True)
                    self.changed.set()
                    async with aclosing(db.notifies()) as stream:
                        async for _ in stream:
                            self.wire.invalidate()
                            self.changed.set()
                            if self.public_feed and self.wire.requested():
                                self.wake_feed.set()
            except (OSError, psycopg.Error) as exc:
                LOG.warning("Public news listener reconnecting: %s", type(exc).__name__)
            finally:
                self.wire.connected(False)
            await asyncio.sleep(3)

    async def run(self):
        async with asyncio.TaskGroup() as group:
            group.create_task(self.listen())
            group.create_task(self.refresh())
            if self.public_feed:
                group.create_task(self.warm())
