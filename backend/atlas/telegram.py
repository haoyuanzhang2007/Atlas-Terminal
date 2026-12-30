"""Explicitly enabled only after the owner configures and authorizes a destination."""

import os
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from .language import worker_language
from .alerts import grouped_leader, reserve_notification
from .general_trends import DELIVERY_MS, RULES
from .integrations import DeliveryRejected, FloodWait, ReceiptUnknown, TelegramSender
from .market import now
from .store import connect
from .telegram_cards import market_card
from .telegram_topics import configured_topics


def prepare(db, since):
    ts = now()
    db.execute(
        """INSERT INTO telegram_queue(event_id,available_at)
        SELECT id,%s FROM previews WHERE rule=ANY(%s) AND at BETWEEN %s AND %s
        AND acknowledged_at IS NULL AND lifecycle='confirmed' ON CONFLICT DO NOTHING""",
        (ts, list(RULES), max(since, ts - DELIVERY_MS + 1), ts),
    )


def minute_chart(db, symbol):
    from .candle_export import CandlesUnavailable, render

    try:
        return render(db, symbol, "1m")
    except CandlesUnavailable:
        return None, "当前缺少最新的 1 分钟 K 线"


def send_market_alert(sender, topic, detail, chart):
    image, caption = chart
    text,entities = market_card(detail, caption)
    if image is None or len(text.encode("utf-16-le"))>2048:
        return sender.send_text(text, topic=topic,entities=entities)
    return sender.send_photo(image, text, topic=topic,entities=entities)


def deliver(db, sender, watched_only=False, since=0):
    ts = now()
    if not watched_only:
        db.execute(
            """UPDATE telegram_queue q SET state='expired',processed_at=%s FROM previews p
               WHERE q.event_id=p.id AND q.state='queued' AND NOT (p.features ? 'watch_revision')
               AND (p.rule<>ALL(%s) OR p.at<%s)""",
            (ts, list(RULES), max(since, ts - DELIVERY_MS + 1)),
        )
    db.execute(
        """UPDATE telegram_queue q SET state='expired',processed_at=%s FROM previews p
        WHERE q.event_id=p.id AND q.state='queued' AND (p.features ? 'watch_revision')=%s AND (p.expires_at<=%s OR p.acknowledged_at IS NOT NULL OR p.lifecycle IN ('expired','invalidated'))""",
        (ts, watched_only, ts),
    )
    db.execute(
        "UPDATE telegram_queue q SET state='unknown',error='发送进程中断，回执未知',processed_at=%s FROM previews p WHERE q.event_id=p.id AND (p.features ? 'watch_revision')=%s AND q.state='sending' AND q.available_at<%s",
        (ts, watched_only, ts - 60000),
    )
    db.execute(
        """UPDATE telegram_queue q SET state='expired',processed_at=%s FROM previews p
        WHERE q.event_id=p.id AND q.state='queued' AND p.features ? 'watch_revision'
        AND (p.at+30000<=%s OR NOT EXISTS(SELECT 1 FROM monitored_markets m WHERE m.symbol=p.symbol
             AND m.revision::text=p.features->>'watch_revision' AND (m.until_ms IS NULL OR m.until_ms>%s)))""",
        (ts, ts, ts),
    )
    dest = sender.destination_ref
    if db.execute(
        "SELECT 1 FROM alert_delivery_gates WHERE destination=%s AND dedupe_key='*' AND allow_after>%s",
        (dest, ts),
    ).fetchone():
        return
    item = db.execute(
        """SELECT p.*,q.attempts,
            (p.features ? 'watch_revision') AS monitored
        FROM telegram_queue q JOIN previews p ON p.id=q.event_id
        WHERE q.state='queued' AND q.available_at<=%s AND p.expires_at>%s AND p.lifecycle IN ('watching','confirmed') AND p.acknowledged_at IS NULL
        AND (p.features ? 'watch_revision')=%s
        AND (%s OR (p.rule=ANY(%s) AND p.at BETWEEN %s AND %s))
        AND (NOT %s OR EXISTS(SELECT 1 FROM monitored_markets m WHERE m.symbol=p.symbol
             AND m.revision::text=p.features->>'watch_revision' AND (m.until_ms IS NULL OR m.until_ms>%s) FOR SHARE))
        ORDER BY p.at,p.id LIMIT 1 FOR UPDATE OF q SKIP LOCKED""",
        (
            ts,
            ts,
            watched_only,
            watched_only,
            list(RULES),
            max(since, ts - DELIVERY_MS + 1),
            ts,
            watched_only,
            ts,
        ),
    ).fetchone()
    if not item:
        return
    topic = "watched" if watched_only else "market"
    lifetime = 30_000 if watched_only else DELIVERY_MS
    deadline = min(item["at"] + lifetime, item["expires_at"])
    chart = minute_chart(db, item["symbol"])
    if now() >= deadline:
        db.execute(
            "UPDATE telegram_queue SET state='expired',processed_at=%s WHERE event_id=%s",
            (now(), item["id"]),
        )
        return
    if watched_only and item["features"].get("stage") == "entry":
        from . import entry_timing

        watch = db.execute(
            "SELECT level,started FROM monitored_markets WHERE symbol=%s AND revision=%s",
            (item["symbol"], item["features"]["watch_revision"]),
        ).fetchone()
        price_at = now()
        plan = None
        if watch:
            inputs = entry_timing.read_inputs(db, item["symbol"], price_at)
            plans = entry_timing.assess(item["symbol"], *inputs, price_at, **watch)
            plan = plans[item["features"]["direction"]]
        if (
            not plan
            or plan["status"] != "入场候选"
            or plan["trigger_at"] != item["at"]
            or now() >= plan["valid_until"]
        ):
            db.execute(
                "UPDATE telegram_queue SET state='expired',processed_at=%s WHERE event_id=%s",
                (now(), item["id"]),
            )
            return
        item["detail"] = entry_timing.notification(item["symbol"], plan)
    if not reserve_notification(db, dest, item, ts):
        group_id = grouped_leader(db, dest, item)
        db.execute(
            "UPDATE telegram_queue SET state=%s,grouped_into=%s,destination_ref=%s,processed_at=%s WHERE event_id=%s",
            ("grouped" if group_id else "cooldown", group_id, dest, ts, item["id"]),
        )
        return
    attempt = item["attempts"] + 1
    db.execute(
        "UPDATE telegram_queue SET state='sending',attempts=%s,available_at=%s,destination_ref=%s WHERE event_id=%s",
        (attempt, ts, dest, item["id"]),
    )
    db.commit()

    state, error, retry, mid = send_attempt(
        db,
        dest,
        item["id"],
        attempt,
        ts,
        lambda: send_market_alert(sender, topic, item["detail"], chart),
        deadline,
    )
    db.execute(
        """UPDATE telegram_queue SET state=%s,error=%s,available_at=%s,processed_at=%s,message_id=%s WHERE event_id=%s AND state='sending'""",
        (state, error, retry, now(), mid, item["id"]),
    )


def send_attempt(db, dest, event_id, attempt, ts, send, expires_at=None):
    state, error, mid = "accepted", None, None
    retry = ts
    try:
        mid = send()
    except FloodWait as exc:
        retry = now() + 1000 * min(exc.seconds, 2147483647)
        state, error = (
            ("queued" if expires_at is None or retry < expires_at else "expired"),
            "Telegram 限流",
        )
        db.execute(
            """INSERT INTO alert_delivery_gates VALUES(%s,'*',%s,%s) ON CONFLICT(destination,dedupe_key) DO UPDATE
            SET allow_after=greatest(alert_delivery_gates.allow_after,excluded.allow_after),event_id=excluded.event_id""",
            (dest, event_id, retry),
        )
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
        retry = now() + 1000 * 2 ** min(attempt, 5)
        state, error = (
            (
                "failed"
                if attempt >= 3
                else "queued"
                if expires_at is None or retry < expires_at
                else "expired"
            ),
            type(exc).__name__,
        )
    except DeliveryRejected:
        state, error = "failed", "Telegram 拒绝请求"
    except (ReceiptUnknown, httpx.RequestError):
        state, error = "unknown", "未能确认上游收件"
    return state, error, retry, mid


def status_commands(db, sender, since, status_reader):
    # Both the optional alert worker and the chart worker use the same dispatcher.
    # The session lock survives commits and is released when this connection closes.
    if not db.execute("SELECT pg_try_advisory_lock(75132039) AS held").fetchone()[
        "held"
    ]:
        return
    key = sender.destination_ref + "/commands"
    row = db.execute(
        "SELECT cursor_value FROM source_cursors WHERE source=%s", (key,)
    ).fetchone()
    offset = int(row["cursor_value"]) if row else 0
    for update in sender.updates(offset):
        seq = update["update_id"]
        # Claim before answering so a process restart cannot repeat a reply.
        claimed = db.execute(
            """INSERT INTO source_cursors VALUES(%s,%s) ON CONFLICT(source)
          DO UPDATE SET cursor_value=excluded.cursor_value WHERE source_cursors.cursor_value::bigint<excluded.cursor_value::bigint""",
            (key, str(seq + 1)),
        ).rowcount
        callback = update.get("callback_query") or {}
        msg = update.get("message") or {}
        # Advance the cursor but never execute a command left over from downtime
        # before the owner enabled this bot on the current installation.
        start = int(os.getenv("ATLAS_CHAT_SINCE_MS", "0"))
        if start and msg and msg.get("date", 0) * 1000 < start:
            db.commit()
            continue
        handled = False
        if claimed and msg and os.getenv("ATLAS_CHAT_ASSISTANT") == "1":
            from .telegram_assistant import capture as capture_assistant

            handled = capture_assistant(db, sender, msg, seq)
        if claimed and not handled and (callback or msg.get("reply_to_message")):
            from .telegram_charts import capture

            feedback = capture(db, sender, update)
        db.commit()
        if claimed and callback:
            try:
                sender.call(
                    "answerCallbackQuery",
                    {"callback_query_id": callback["id"], "text": feedback},
                )
            except (httpx.HTTPError, FloodWait, ReceiptUnknown, DeliveryRejected):
                pass  # The album job and input cursor are already durable.

        if (
            not claimed
            or status_reader is None
            or not sender.matches_chat(msg.get("chat") or {})
            or msg.get("text") != "/status"
            or msg.get("date", 0) < since // 1000
        ):
            continue
        try:
            status = status_reader()
            ts = status["at"] // 1000
            checks = status["checks"]
            text = (
                "Atlas · "
                + status["state"]
                + "\n"
                + " · ".join(
                    f"{k} {sum(r['state'] == k for r in checks)}"
                    for k in sorted({r["state"] for r in checks})
                )
                + "\n"
                + datetime.fromtimestamp(ts, ZoneInfo("Asia/Shanghai")).strftime(
                    "%Y-%m-%d %H:%M:%S 北京时间"
                )
            )
        except (httpx.HTTPError, ValueError, KeyError):
            text = "Atlas · 无法读取服务端状态服务"
        if worker_language() == "en":
            text = text.replace("北京时间", "UTC+8").replace("无法读取服务端状态服务", "Status unavailable")
        sender.send_text(text, topic="system")


def main():
    if os.getenv("TELEGRAM_ENABLED") != "true":
        return
    token = Path("/run/secrets/telegram_token").read_text().strip()
    chat = Path("/run/secrets/telegram_chat").read_text().strip()
    start = now()
    with httpx.Client() as client:
        topics = configured_topics(chat, os.getenv("ATLAS_TELEGRAM_TOPICS"))
        sender = TelegramSender(token, chat, client, topics=topics)
        commands = os.getenv("TELEGRAM_COMMANDS_ENABLED") == "true"
        next_poll = 0

        def status_reader():
            r = client.get("http://api:8000/api/v1/status", timeout=3)
            r.raise_for_status()
            return r.json()

        while True:
            with connect() as db:
                prepare(db, start)
                deliver(db, sender)
            if commands and time.monotonic() >= next_poll:
                delay = 10
                try:
                    with connect() as db:
                        status_commands(db, sender, start, status_reader)
                except FloodWait as exc:
                    delay = max(delay, exc.seconds)
                except (httpx.HTTPError, ValueError, ReceiptUnknown, DeliveryRejected):
                    delay = 60
                next_poll = time.monotonic() + delay
            time.sleep(3)


if __name__ == "__main__":
    main()
