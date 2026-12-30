"""Classify pending events and commit the Telegram decision with the analysis."""

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import psycopg
from psycopg.types.json import Jsonb

from . import news_repeats, wire_wakeup, x_review
from .event_ai import TABLES, classify, client_for
from .market import now
from .store import connect
from .x_stream import mark


def safe_failure(exc):
    # Do not expose an upstream response, URL, account or prompt in status.
    labels = {
        "invalid editorial decision": "订阅分类无效",
        "invalid photo transcripts": "附图与转录未对应",
        "invalid explanation": "评级依据为空或过长",
        "invalid rating": "评级或置信度越界",
        "unknown or repeated instrument": "未知或重复合约",
        "invalid contract direction": "影响方向无效",
        "unexpected review model": "审核模型不匹配",
        "invalid links": "合约列表无效",
    }
    return (
        labels.get(str(exc), type(exc).__name__)
        if isinstance(exc, ValueError)
        else type(exc).__name__
    )


# A failed process releases work after 10 minutes. During an external model call
# no row lock, database connection or transaction stays open.
LEASE_MS = 10 * 60_000
# An ordinary empty claim finishes in one database round trip. Only look
# for a second row if the first worker is still occupied after this delay.
FOLLOW_AFTER = 0.16


# The existing "openai" queue key is shared with deployed ingest and archive
# readers. It is not an authentication choice. Each new result records its provider.
SINCE = int(os.getenv("ATLAS_LOCAL_SINCE_MS", "0"))


def claim(ts, review, source=None):
    history = source == "backlog"
    cutoff = max(SINCE, ts - 3_600_000)
    if history:
        source = None
    with connect() as db:
        return db.execute(
            """WITH picked AS (
                SELECT a.source,a.external_id,e.title,e.author,e.published,e.received,e.symbol
                FROM event_ai a JOIN event_items e USING(source,external_id)
                WHERE a.pipeline='openai' AND a.result IS NULL AND a.due<=%s
                AND a.source=COALESCE(%s,a.source)
                AND (e.received < %s)=%s
                AND (%s OR (e.source='X' AND lower(coalesce(e.author,''))=%s)=%s)
                AND (NOT %s OR NOT EXISTS (
                    SELECT FROM event_ai fresh JOIN event_items item USING(source,external_id)
                    WHERE fresh.result IS NULL AND fresh.pipeline='openai'
                      AND item.received >= %s AND (fresh.due<=%s OR fresh.due>%s)
                ))
                ORDER BY a.due,a.external_id
                LIMIT 1 FOR UPDATE OF a SKIP LOCKED
            )
            UPDATE event_ai a SET due=%s,attempts=a.attempts+1 FROM picked p
            WHERE a.source=p.source AND a.external_id=p.external_id
            RETURNING p.*,a.attempts,a.detail,a.due""",
            (ts, source, cutoff, history, history, x_review.HANDLE, review,
             history, cutoff, ts, ts + 120_000, ts + LEASE_MS),
        ).fetchone()


def process_one(client, threshold, *, review=False, source=None):
    started = now()
    job = claim(started, review, source)
    if not job:
        return None
    if source == "backlog":
        review = x_review.curated(job["source"], job["author"])
    key = (job["source"], job["external_id"], job["attempts"], job["due"])
    try:
        result = classify(client, job)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError) as exc:
        status = (
            exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        )
        delay = min(900, 5 * 2 ** min(job["attempts"] - 1, 8))
        if status == 429:
            retry = exc.response.headers.get("Retry-After", "")
            if retry.isascii() and retry.isdigit() and len(retry) <= 8:
                delay = max(delay, int(retry))
        provider = "Codex · X" if review else "Codex"
        error = f"{provider} HTTP {status}" if status else safe_failure(exc)
        with connect() as db:
            db.execute(
                """UPDATE event_ai SET due=%s,error=%s
                   WHERE source=%s AND external_id=%s AND attempts=%s AND due=%s
                     AND pipeline='openai' AND result IS NULL""",
                (now() + delay * 1000, error, *key),
            )
        pause = max(30, delay) if status in (401, 402, 403, 429) else 1
        if status in (502, 503, 504) or isinstance(exc, httpx.TransportError):
            pause = 30
        return "degraded", error + " · 等待重试", pause

    if job["source"] == "News" and job["external_id"].startswith("move:") and job["symbol"] != "MACRO":
        # Direct observation, independent of whether the analyst sees an impact.
        symbol = job["symbol"]
        result["links"].setdefault(symbol, "市场监测直接记录的标的，关联由系统确定")
        result["impacts"].setdefault(symbol, {"direction":"暂不明确", "reason":"观测值不代表未来价格方向"})
    completed = now()
    result.setdefault("timing", {}).update(
        queue_ms=max(0, started - job["received"]),
        model_ms=max(0, completed - started),
    )
    if review:
        required = None
        send = result["category"] in x_review.SEND
    else:
        required = 1 if job["source"] == "X" else threshold
        send = result["score"] >= required
    result["provider"] = "codex_chatgpt"
    historical = source == "backlog" or completed - job["received"] >= 3_600_000
    if historical:
        send = False
        result.update(notice_stale=True, backfill="workstation")

    with connect() as db:
        if not historical and job["source"] == "News" and (send or result["score"] >= 4):
            if job["external_id"].startswith(("blockbeats:", "move:")) and completed - job["published"] > 3_600_000:
                # After an outage, keep the archive but do not announce old news as live.
                result["notice_stale"] = True
                send = False
            elif duplicate := news_repeats.repetition(db, job, result, completed):
                if duplicate["popup"] or duplicate["telegram"]:
                    result["notice_duplicate"] = duplicate
                    send = send and not duplicate["telegram"]
        # A corrected story or a newer claim invalidates the old answer. Both
        # saving the result and releasing a message require this same lease.
        saved = db.execute(
            """UPDATE event_ai a SET result=%s,completed=%s,threshold=%s,notify=%s,
                error=NULL,detail=CASE WHEN a.source='X' THEN '' ELSE a.detail END
               FROM event_items e
               WHERE a.source=%s AND a.external_id=%s AND a.attempts=%s AND a.due=%s
                 AND a.pipeline='openai' AND a.result IS NULL
                 AND e.source=a.source AND e.external_id=a.external_id
                 AND e.title=%s AND e.author IS NOT DISTINCT FROM %s
                 AND e.published=%s AND e.received=%s AND a.detail=%s
               RETURNING a.source""",
            (
                Jsonb(result),
                completed,
                required,
                send,
                *key,
                job["title"],
                job["author"],
                job["published"],
                job["received"],
                job["detail"],
            ),
        ).fetchone()
        if not saved:
            return "healthy", "原文或任务状态已变化，跳过过期结果", 0
        if historical and job["source"] == "X":
            db.execute("UPDATE x_forward_queue SET needs_ai_edit=false WHERE post_id=%s", (key[1],))
        if send:
            db.execute(
                f"""INSERT INTO {TABLES[job["source"]]}(post_id,due,updated)
                       VALUES(%s,%s,%s) ON CONFLICT DO NOTHING""",
                (key[1], completed, completed),
            )
        return "healthy", "评级与合约关联已保存", 0


def run(client, threshold, review, *, stopping=None):
    """Up to two independent rows per feed, one idle poll and one SQL lease per row."""
    component = "Codex · X" if review else "Codex"
    sources = ("X",) if review else ("News", "X")
    if not review and SINCE:
        sources += ("backlog",)
    stop = stopping or threading.Event()
    ready = threading.Event()
    pending = {source: threading.Event() for source in sources}
    heartbeat = 0
    states = {}
    blocked_until = 0.0
    retry_at = dict.fromkeys(sources, 0.0)
    due = dict.fromkeys(sources, 0.0)
    jobs = {}
    subscription = wire_wakeup.subscribe(*(pending[key] for key in sources if key != "backlog"), ready)

    def process(source):
        try:
            return process_one(client, threshold, review=review, source=source)
        except psycopg.Error:
            return "degraded", "AI 事件数据库暂时不可用", 3

    try:
        with ThreadPoolExecutor(max_workers=len(sources) * 2) as pool:
            while not stop.is_set():
                ready.clear()
                t = time.monotonic()
                changed = False
                for future, (source, _) in list(jobs.items()):
                    if not future.done():
                        continue
                    del jobs[future]
                    result = future.result()
                    if result is None:
                        due[source] = t + 1
                        continue
                    state, detail, delay = result
                    changed = True
                    # A concurrent success must not cancel an earlier backoff.
                    if delay or t >= retry_at[source]:
                        states[source] = state, detail
                    if delay >= 30:
                        # An account-wide limit applies to both feeds. Notifications
                        # cannot shorten this backoff or a failed row's due time.
                        blocked_until = max(blocked_until, t + delay)
                    retry_at[source] = max(retry_at[source], t + delay)
                    due[source] = t + (1 if source == "backlog" else 0)
                if changed or t >= heartbeat:
                    status = next(
                        (x for x in states.values() if x[0] == "degraded"),
                        (
                            "healthy",
                            "评级与合约关联已保存" if states else "等待新闻或 X 新帖",
                        ),
                    )
                    try:
                        mark(component, *status)
                        heartbeat = t + 30
                    except psycopg.Error:
                        logging.getLogger(__name__).warning("AI 服务状态暂时无法写入")
                        heartbeat = t + 3
                next_check = heartbeat
                for source, event in pending.items():
                    busy = [at for key, at in jobs.values() if key == source]
                    if source == "backlog" and (jobs or any(pending[k].is_set() for k in ("X", "News"))):
                        continue
                    if len(busy) >= 2:
                        continue
                    earliest = max(
                        blocked_until,
                        retry_at[source],
                        busy[0] + FOLLOW_AFTER if busy else 0,
                        0 if event.is_set() else due[source],
                    )
                    if t < earliest:
                        next_check = min(next_check, earliest)
                        continue
                    event.clear()
                    if stop.is_set():
                        break
                    future = pool.submit(process, source)
                    jobs[future] = source, time.monotonic()
                    if not busy:
                        next_check = min(next_check, jobs[future][1] + FOLLOW_AFTER)
                    future.add_done_callback(lambda _: ready.set())
                ready.wait(max(0, min(1, next_check - time.monotonic())))
    finally:
        subscription.set()


def main():
    threshold = int(os.environ.get("ATLAS_AI_MIN_SCORE", "4"))
    if not 1 <= threshold <= 5:
        raise ValueError("invalid notification threshold")
    with client_for() as client:
        run(client, threshold, os.getenv("ATLAS_X_REVIEW") == "1")


if __name__ == "__main__":
    main()
