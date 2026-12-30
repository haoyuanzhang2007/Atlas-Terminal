"""X filtered stream with transactional ingestion and low-latency Telegram delivery."""

import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import psycopg

from .language import localized_job, tr
from . import telegram_reader, wire_wakeup, x_review
from .event_ai import enqueue
from .integrations import DeliveryRejected, FloodWait, ReceiptUnknown, TelegramSender
from .market import now
from .store import connect
from .telegram_format import attachment_text, event_markup, event_pages, format_event
from .telegram_topics import configured_topics

STREAM = "https://api.x.com/2/tweets/search/stream"
PREFIX = "atlas-terminal-x:"
FIELDS = {
    "tweet.fields": "author_id,created_at,referenced_tweets,note_tweet,attachments",
    "expansions": "author_id,attachments.media_keys,referenced_tweets.id,referenced_tweets.id.author_id",
    "media.fields": "type,url",
    "user.fields": "username",
}


def secret(name):
    return (Path("/run/secrets") / name).read_text().strip()


def mark(component, state, detail):
    ts = now()
    with connect() as db:
        db.execute(
            """INSERT INTO x_service_health VALUES(%s,%s,%s,%s,%s)
            ON CONFLICT(component) DO UPDATE SET state=excluded.state,detail=excluded.detail,
            at=excluded.at,last_success=coalesce(excluded.last_success,x_service_health.last_success)""",
            (component, state, detail, ts, ts if state == "healthy" else None),
        )


def accounts():
    with connect() as db:
        return {r["handle"] for r in db.execute("SELECT handle FROM tracked_accounts")}


def reconcile(client, handles):
    url = STREAM + "/rules"
    existing = client.get(url).raise_for_status().json()
    if existing.get("errors"):
        raise ValueError("无法读取 X 规则")
    owned = [r for r in existing.get("data", []) if r.get("tag", "").startswith(PREFIX)]
    desired = {PREFIX + h: f"from:{h} -is:retweet -is:reply" for h in handles}
    stale = [r["id"] for r in owned if desired.get(r["tag"]) != r["value"]]
    matched = {r["tag"] for r in owned if r["id"] not in stale}
    add = [{"tag": k, "value": v} for k, v in desired.items() if k not in matched]
    for change in ([{"delete": {"ids": stale}}] if stale else []) + (
        [{"add": add}] if add else []
    ):
        result = client.post(url, json=change).raise_for_status().json()
        if result.get("errors") or result.get("meta", {}).get("summary", {}).get(
            "invalid"
        ):
            raise ValueError("X 拒绝订阅规则")


def post_from(data, users, allowed):
    handle = users.get(data.get("author_id"), "")
    if handle.lower() not in allowed or not re.fullmatch(r"[a-zA-Z0-9_]{1,15}", handle):
        return None
    if any(
        ref.get("type") in ("retweeted", "replied_to")
        for ref in data.get("referenced_tweets", [])
    ):
        return None
    post_id = data.get("id", "")
    text = (data.get("note_tweet", {}).get("text") or data.get("text") or "").strip()
    if not post_id.isascii() or not post_id.isdigit() or not text:
        return None
    published = int(
        datetime.fromisoformat(data["created_at"].replace("Z", "+00:00")).timestamp()
        * 1000
    )
    return (
        post_id,
        text,
        published,
        now(),
        f"https://x.com/{handle}/status/{post_id}",
        handle,
    )


def users_in(payload):
    return {
        u["id"]: u["username"]
        for u in payload.get("includes", {}).get("users", [])
        if u.get("username")
    }


def persist(post, data=None, payload=None, *, deliver=True):
    # Re-check membership in the same transaction; handling an old stream rule must
    # not enqueue new notifications after the account is removed.
    with connect() as db:
        row = db.execute(
            """INSERT INTO event_items(source,external_id,title,symbol,published,received,url,author)
            SELECT 'X',%s,%s,'SOCIAL',%s,%s,%s,%s WHERE EXISTS
            (SELECT 1 FROM tracked_accounts WHERE handle=lower(%s))
            ON CONFLICT(source,external_id) DO NOTHING RETURNING external_id""",
            (*post, post[-1]),
        ).fetchone()
        if row and deliver:
            review = x_review.curated("X", post[-1])
            detail = json.dumps(
                x_review.review_context(data or {}, payload or {}), ensure_ascii=False
            )
            enqueue(db, "X", post[0], post[3], detail, review=review)
    return bool(row)


@localized_job
def _legacy_delivery(sender, event, topic):
    """Keep previously queued reviews compatible with the original paging callbacks."""
    text, entities = format_event(event, topic)
    symbols = (event["ai"] or {}).get("links", {})
    pages = event_pages(text, entities)
    if (
        len(pages) > 1
        and topic == "x"
        and ((event["ai"] or {}).get("summary") or event["ai_pending"])
    ):
        text, entities = pages[0]
        mid = sender.send_text(
            text,
            entities=entities,
            topic=topic,
            markup=event_markup(sender, symbols, 0, len(pages)),
        )
    elif len(pages) > 1:
        mid = sender.send_text_document(
            attachment_text(text, entities),
            caption=attachment_text(text, entities)[:460].rstrip() + tr("…\n\n完整原文见附件", "…\n\nFull text attached"),
            filename=tr("X 原文.txt", "X.txt") if topic == "x" else "News.txt",
            topic=topic,
            symbols=symbols,
        )
    else:
        mid = sender.send_text(text, entities=entities, topic=topic, symbols=symbols)
    return mid


def deliver_one(sender, topic="x"):
    table, source = {
        "x": ("x_forward_queue", "X"),
        "news": ("news_forward_queue", "News"),
    }[topic]
    ts = now()
    with connect() as db:
        db.execute(
            f"""UPDATE {table} SET state='unknown',error='中断后回执未知',updated=%s
            WHERE state='sending' AND updated<%s""",
            (ts, ts - 60000),
        )
        if db.execute(
            "SELECT 1 FROM alert_delivery_gates WHERE destination=%s AND dedupe_key='*' AND allow_after>%s",
            (sender.destination_ref, ts),
        ).fetchone():
            return None
        event = db.execute(
            f"""SELECT q.post_id,q.attempts,e.title,e.author,e.url,e.published,e.received,a.result AS ai,
            CASE WHEN e.source='News' THEN a.detail END AS body,
            a.source IS NOT NULL AND a.result IS NULL AS ai_pending
            FROM {table} q JOIN event_items e ON e.source=%s AND e.external_id=q.post_id
            LEFT JOIN event_ai a ON a.source=e.source AND a.external_id=e.external_id
            WHERE q.state='queued' AND q.due<=%s AND (e.source<>'X' OR
            (lower(e.author) IS DISTINCT FROM %s AND
             (a.source IS NULL OR a.result IS NOT NULL OR e.received<=%s OR
              (e.received<=%s AND length(regexp_replace(e.title,'https?://[^ ]+|[[:space:]]','','g'))>=24)))
            OR (a.notify AND a.result->>'category' = ANY(%s)
            AND (a.result ? 'transcripts' OR length(a.result->>'summary')>0))) ORDER BY q.due,e.published
            LIMIT 1 FOR UPDATE OF q SKIP LOCKED""",
            (source, ts, x_review.HANDLE, ts - 45000, ts - 8000, list(x_review.SEND)),
        ).fetchone()
        if not event:
            return None
        db.execute(
            f"UPDATE {table} SET state='sending',attempts=attempts+1,updated=%s WHERE post_id=%s",
            (ts, event["post_id"]),
        )
    mid = None
    state, error, due = "accepted", None, ts
    try:
        if telegram_reader.supported(event, topic):
            mid = telegram_reader.deliver(sender, event, topic)
        else:
            mid = _legacy_delivery(sender, event, topic)
    except FloodWait as exc:
        state, error, due = "queued", "Telegram 限流", now() + 1000 * exc.seconds
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
        state, error, due = (
            "queued",
            type(exc).__name__,
            now() + 1000 * 2 ** min(6, event["attempts"]),
        )
    except DeliveryRejected:
        state, error = "failed", f"Telegram 拒绝向 {source} 话题投递"
    except (ReceiptUnknown, httpx.RequestError):
        state, error = "unknown", "Telegram 投递回执未知"
    with connect() as db:
        if error == "Telegram 限流":
            db.execute(
                """INSERT INTO alert_delivery_gates VALUES(%s,'*',%s,%s) ON CONFLICT(destination,dedupe_key)
                DO UPDATE SET allow_after=greatest(alert_delivery_gates.allow_after,excluded.allow_after)""",
                (sender.destination_ref, event["post_id"], due),
            )
        db.execute(
            f"""UPDATE {table} SET state=%s,error=%s,due=%s,updated=%s,message_id=%s
            WHERE post_id=%s AND state='sending'""",
            (state, error, due, now(), mid, event["post_id"]),
        )
        if topic == "x" and state == "accepted" and event["ai_pending"]:
            db.execute(
                "UPDATE x_forward_queue SET needs_ai_edit=true WHERE post_id=%s",
                (event["post_id"],),
            )
    return state, error


def forward_loop(sender, wake, topic="x"):
    wire_wakeup.subscribe(wake)
    label = {"x": "X", "news": "News"}[topic]
    component = "Telegram" if topic == "x" else "Telegram/News"
    next_health = 0
    state, detail = "healthy", f"{label} 专用投递队列就绪"
    while True:
        try:
            wake.clear()
            result = deliver_one(sender, topic)
            if result:
                status, error = result
                state, detail = (
                    ("degraded", error)
                    if error
                    else ("healthy", f"{label} 话题最近投递已获回执")
                )
            if result or time.monotonic() >= next_health:
                mark(component, state, detail)
                next_health = time.monotonic() + 30
            if not result:
                wake.wait(2)
        except psycopg.Error:
            time.sleep(2)


def connected(handles):
    # Atomically remember the uncovered interval before advancing the stream heartbeat.
    ts = now()
    since = int(os.environ["ATLAS_X_SINCE_MS"])
    with connect() as db:
        row = db.execute(
            "SELECT last_success FROM x_service_health WHERE component='X'"
        ).fetchone()
        start = max(
            since,
            (row["last_success"] - 10000) if row and row["last_success"] else since,
        )
        for account in db.execute("SELECT handle,updated FROM tracked_accounts"):
            begin = max(start, account["updated"])
            if account["handle"] in handles and ts - begin >= 1000:
                db.execute(
                    "INSERT INTO x_stream_gaps(handle,starts,ends,due) VALUES(%s,%s,%s,%s)",
                    (account["handle"], begin, ts, ts + 20000),
                )
        db.execute(
            """INSERT INTO x_service_health VALUES('X','healthy',%s,%s,%s)
            ON CONFLICT(component) DO UPDATE SET state='healthy',detail=excluded.detail,
            at=excluded.at,last_success=excluded.last_success""",
            (f"实时流已连接 · {len(handles)} 个账号", ts, ts),
        )


def gap_page(client, wake):
    ts = now()
    with connect() as db:
        row = db.execute(
            "SELECT * FROM x_stream_gaps WHERE due<=%s ORDER BY due,id LIMIT 1", (ts,)
        ).fetchone()
    if not row:
        return False

    def date(ms):
        return datetime.fromtimestamp(ms // 1000, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    params = {
        **FIELDS,
        "query": f"from:{row['handle']} -is:retweet -is:reply",
        "start_time": date(max(row["starts"], ts - 7 * 86400000 + 60000)),
        "end_time": date(row["ends"]),
        "max_results": 100,
    }
    if row["page"]:
        params["next_token"] = row["page"]
    page = None
    try:
        if params["start_time"] < params["end_time"] and row["handle"] in accounts():
            result = (
                client.get("https://api.x.com/2/tweets/search/recent", params=params)
                .raise_for_status()
                .json()
            )
            if result.get("errors") and not result.get("data"):
                raise ValueError("X 缺口查询失败")
            users = users_in(result)
            for data in reversed(result.get("data", [])):
                post = post_from(data, users, {row["handle"]})
                if post and row["starts"] <= post[2] <= row["ends"] and persist(
                    post, data, result
                ):
                    wake.set()
            page = result.get("meta", {}).get("next_token")
        with connect() as db:
            if page:
                db.execute(
                    "UPDATE x_stream_gaps SET page=%s,error=NULL WHERE id=%s",
                    (page, row["id"]),
                )
            else:
                db.execute("DELETE FROM x_stream_gaps WHERE id=%s", (row["id"],))
    except (httpx.HTTPError, ValueError) as exc:
        status = (
            exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        )
        retry = 900 if status in (400, 401, 402, 403, 429) else 30
        with connect() as db:
            db.execute(
                "UPDATE x_stream_gaps SET due=%s,error=%s WHERE id=%s",
                (
                    ts + retry * 1000,
                    f"X HTTP {status}" if status else type(exc).__name__,
                    row["id"],
                ),
            )
    return True


def recover_loop(client, wake):
    while True:
        try:
            if gap_page(client, wake):
                continue
        except psycopg.Error:
            pass
        time.sleep(5)


def stream_loop(client, wake):
    delay = 5
    while True:
        try:
            handles = accounts()
            reconcile(client, handles)
            if not handles:
                mark("X", "maintenance", "订阅名单为空")
                time.sleep(15)
                continue
            with client.stream(
                "GET", STREAM, params=FIELDS, timeout=httpx.Timeout(90, connect=12)
            ) as stream:
                stream.raise_for_status()
                connected(handles)
                check_at = time.monotonic() + 15
                for line in stream.iter_lines():
                    delay = 5
                    if line.strip():
                        payload = json.loads(line)
                        if payload.get("errors") and not payload.get("data"):
                            raise ValueError("X 流中断")
                        allowed = {
                            r["tag"][len(PREFIX) :]
                            for r in payload.get("matching_rules", [])
                            if r.get("tag", "").startswith(PREFIX)
                        } & handles
                        post = post_from(
                            payload.get("data") or {}, users_in(payload), allowed
                        )
                        if post and persist(post, payload["data"], payload):
                            wake.set()
                    if time.monotonic() >= check_at:
                        updated = accounts()
                        if updated != handles:
                            reconcile(client, updated)
                            handles = updated
                            if not handles:
                                break
                        mark("X", "healthy", f"实时流已连接 · {len(handles)} 个账号")
                        check_at = time.monotonic() + 15
            reason = "X 关闭了实时连接"
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            reason = f"X HTTP {code}"
            if code in (401, 402, 403):
                reason += " · 请检查应用权限或账户额度"
                delay = max(delay, 60)
            if code == 429:
                reset = exc.response.headers.get("x-rate-limit-reset", "")
                retry = exc.response.headers.get("retry-after", "")
                delay = max(
                    delay,
                    int(retry) if retry.isdigit() else 60,
                    int(reset) - int(time.time()) if reset.isdigit() else 0,
                )
        except (httpx.RequestError, ValueError, KeyError, psycopg.Error) as exc:
            reason = "实时流暂不可用 · " + type(exc).__name__
        logging.warning("%s; reconnect in %ds", reason, delay)
        try:
            mark("X", "degraded", reason)
        except psycopg.Error:
            pass
        time.sleep(delay)
        delay = min(60, delay * 2)


def main():
    wake = threading.Event()
    chat = secret("telegram_chat")
    topics = configured_topics(chat, os.environ["ATLAS_TELEGRAM_TOPICS"])
    with (
        httpx.Client() as tg,
        httpx.Client(
            headers={"Authorization": "Bearer " + secret("x_bearer_token")}, timeout=15
        ) as x,
    ):
        sender = TelegramSender(secret("telegram_token"), chat, tg, topics=topics)
        threading.Thread(target=forward_loop, args=(sender, wake), daemon=True).start()
        threading.Thread(target=recover_loop, args=(x, wake), daemon=True).start()
        stream_loop(x, wake)


if __name__ == "__main__":
    main()
