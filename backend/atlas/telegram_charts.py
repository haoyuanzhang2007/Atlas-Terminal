"""Reply to a bound event in its original Telegram group and forum topic."""

import logging
import re
import os
import threading
import time

import httpx
import psycopg

from .language import localized_job, tr, worker_language
from . import telegram_reader, wire_wakeup
from .candle_export import FRAMES, CandlesUnavailable, render
from .integrations import DeliveryRejected, FloodWait, ReceiptUnknown, TelegramSender
from .market import SYMBOLS, now
from .store import connect
from .telegram_format import event_markup, event_pages, format_event
from .telegram_topics import configured_topics
from .x_stream import mark, secret

logger = logging.getLogger(__name__)


@localized_job
def capture(db, sender, update):
    callback = update.get("callback_query") or {}
    msg = callback.get("message") or update.get("message") or {}
    original = msg if callback else msg.get("reply_to_message") or {}
    thread = msg.get("message_thread_id")
    topic = sender.topic_for_thread(thread)
    requested = (
        callback.get("data", "")
        if callback
        else (msg.get("text") or "").strip().upper()
    )
    if (
        not original
        or not sender.matches_chat(msg.get("chat") or {})
        or topic not in ("x", "news")
    ):
        return tr("此消息无法查询合约", "No contract available")
    if callback and topic == "x" and re.fullmatch(r"event:[0-9]{1,4}", requested):
        return read_page(db, sender, original.get("message_id"), int(requested[6:]))
    if callback and requested.startswith("reader:"):
        choice = telegram_reader.SELECTION.fullmatch(requested)
        if not choice and requested != "reader:save":
            return tr("此阅读按钮不可用", "Button unavailable")
        row = telegram_reader.original(db, topic, original.get("message_id"))
        if not row or not telegram_reader.supported(row, topic):
            return tr("找不到原推送", "Original message unavailable")
        if choice:
            try:
                return telegram_reader.edit(
                    sender, row, topic, choice[1], int(choice[2])
                )
            except (FloodWait, httpx.RequestError, ReceiptUnknown, DeliveryRejected, ValueError):
                return tr("未能切换正文，请从要点重新打开", "Reopen from the summary")
        error = owner_error(sender, msg["chat"]["id"], callback.get("from") or {}, tr("收藏到终端", "Save to Atlas"))
        return error or telegram_reader.save(db, topic, row, now())
    selecting = callback and requested.startswith("watch:add:")
    if selecting:
        original = msg.get("reply_to_message") or {}
        if not original.get("message_id"):
            return tr("请选择原推送下方的关联合约", "Select a contract under the original post")
    if callback and not (
        requested.startswith("bars:") or requested == "watch:pick" or selecting
    ):
        return tr("未知按钮", "Unknown button")
    table, source = (
        ("x_forward_queue", "X") if topic == "x" else ("news_forward_queue", "News")
    )
    row = db.execute(
        f"""SELECT a.result->'links' AS links FROM {table} q JOIN event_ai a
                     ON a.source=%s AND a.external_id=q.post_id
                     WHERE q.message_id=%s AND q.state='accepted'""",
        (source, original.get("message_id")),
    ).fetchone()
    symbols = [s for s in (row["links"] or {}) if s in SYMBOLS] if row else []
    if callback and requested == "watch:pick":
        return prompt_watch(sender, topic, original["message_id"], symbols)
    if selecting:
        symbol = requested.removeprefix("watch:add:")
        if symbol not in symbols:
            return tr("此合约与原消息无关联", "Unrelated contract")
        return add_watch(
            db, sender, msg["chat"]["id"], callback.get("from") or {}, symbol
        )
    if callback:
        symbol = requested.removeprefix("bars:")
    else:
        symbol = next((s for s in symbols if requested in (s, s.removesuffix("USDT"))), None)
        if len(symbols) == 1 and requested in ("K线", "K線", "/K", "K"):
            symbol = symbols[0]
    if symbol not in symbols:
        return tr("请使用消息下方的关联合约按钮", "Select a related contract below")
    db.execute(
        """INSERT INTO telegram_chart_requests(update_id,thread_id,original,symbol,due)
                  VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (update["update_id"], thread, original["message_id"], symbol, now()),
    )
    return tr("正在生成 5 分钟和 15 分钟 K 线", "Preparing 5m and 15m charts")


def prompt_watch(sender, topic, message_id, symbols):
    if not symbols:
        return tr("这条消息当前没有关联合约", "No linked contracts")
    buttons = [{"text": s, "callback_data": "watch:add:" + s} for s in symbols]
    try:
        sender.send_text(
            tr("要重点监控哪个合约？", "Which contract should I watch?"),
            topic=topic,
            reply_to=message_id,
            markup={
                "inline_keyboard": [
                    buttons[i : i + 2] for i in range(0, len(buttons), 2)
                ]
            },
        )
    except DeliveryRejected:
        return tr("无法回复原消息", "Unable to reply")
    except (ReceiptUnknown, httpx.RequestError):
        return tr("选择菜单回执未知，请检查本话题", "Check the topic for the menu")
    return tr("请点击合约名称", "Select a contract")


def owner_error(sender, chat_id, user, action):
    if not user.get("id") or user.get("is_bot"):
        return tr("无法确认操作人", "Unable to verify sender")
    try:
        member = sender.call(
            "getChatMember", {"chat_id": chat_id, "user_id": user["id"]}
        )
    except (FloodWait, DeliveryRejected, ReceiptUnknown, httpx.RequestError):
        return tr("暂时无法确认群主身份，请稍后重试", "Cannot verify group owner. Try again later.")
    if not isinstance(member, dict) or member.get("status") != "creator":
        return tr("请由群主", "Only the owner can ") + action
    return None


def add_watch(db, sender, chat_id, user, symbol):
    if error := owner_error(sender, chat_id, user, tr("添加重点监控", "add a watch")):
        return error
    ts = now()
    added = db.execute(
        """INSERT INTO monitored_markets(symbol,started) VALUES(%s,%s)
           ON CONFLICT(symbol) DO UPDATE SET intent=excluded.intent,level=excluded.level,
           started=excluded.started,until_ms=excluded.until_ms,revision=excluded.revision,
           episodes=excluded.episodes WHERE monitored_markets.until_ms<=excluded.started
           RETURNING symbol""",
        (symbol, ts),
    ).fetchone()
    return tr("已添加重点监控：","Watching ") + symbol if added else symbol + tr(" 已在重点监控中", " already watched")


@localized_job
def edit_page(sender, row, page):
    pages = event_pages(*format_event(row, "x"))
    if page >= len(pages):
        return tr("这条消息已更新，请从首页阅读", "Message updated. Reopen from the summary.")
    text, entities = pages[page]
    symbols = (row["ai"] or {}).get("links", {})
    options = {"markup": event_markup(sender, symbols, page, len(pages))} if len(pages) > 1 else {}
    sender.edit_event(row["message_id"], text, symbols, entities=entities, **options)
    return tr(f"第 {page + 1} / {len(pages)} 页", f"Page {page+1} / {len(pages)}")


def read_page(db, sender, message_id, page):
    # Bind the callback to a previously accepted message in the configured chat.
    row = db.execute(
        """SELECT q.post_id,q.message_id,e.author,e.published,e.title,e.url,a.result AS ai
        FROM x_forward_queue q JOIN event_items e ON e.source='X' AND e.external_id=q.post_id
        LEFT JOIN event_ai a USING(source,external_id)
        WHERE q.message_id=%s AND q.state='accepted'""",
        (message_id,),
    ).fetchone()
    if not row:
        return tr("找不到原推送", "Original message unavailable")
    try:
        return edit_page(sender, row, page)
    except (FloodWait, httpx.RequestError, ReceiptUnknown, DeliveryRejected, ValueError):
        return tr("暂时无法翻页，请稍后重试", "Unable to change pages. Try again later.")


def edit_one(db, sender):
    row = db.execute(
        """SELECT q.post_id,q.message_id,e.author,e.published,e.received,e.title,e.url,a.result AS ai
        FROM x_forward_queue q JOIN event_ai a ON a.source='X' AND a.external_id=q.post_id
        JOIN event_items e USING(source,external_id) WHERE q.needs_ai_edit AND q.due<=%s AND a.result IS NOT NULL
        ORDER BY q.due LIMIT 1 FOR UPDATE OF q SKIP LOCKED""",
        (now(),),
    ).fetchone()
    if not row:
        return
    try:
        if telegram_reader.supported(row, "x"):
            telegram_reader.edit(sender, row, "x")
        else:
            edit_page(sender, row, 0)
    except (FloodWait, httpx.RequestError, ReceiptUnknown) as exc:
        delay = exc.seconds if isinstance(exc, FloodWait) else 20
        db.execute(
            "UPDATE x_forward_queue SET due=%s WHERE post_id=%s",
            (now() + 1000 * delay, row["post_id"]),
        )
        return
    except DeliveryRejected:
        db.execute(
            "UPDATE x_forward_queue SET error='Telegram 拒绝更新关联按钮' WHERE post_id=%s",
            (row["post_id"],),
        )
    db.execute(
        "UPDATE x_forward_queue SET needs_ai_edit=false WHERE post_id=%s",
        (row["post_id"],),
    )


def reply_one(db, sender):
    ts = now()
    db.execute(
        """UPDATE telegram_chart_requests SET state='unknown',error='图片回执未知'
               WHERE state='sending' AND due<%s""",
        (ts - 120000,),
    )
    row = db.execute(
        """SELECT * FROM telegram_chart_requests WHERE state='queued' AND due<=%s
                   ORDER BY due,update_id LIMIT 1 FOR UPDATE SKIP LOCKED""",
        (ts,),
    ).fetchone()
    if not row:
        return
    symbol = row["symbol"]
    topic = sender.topic_for_thread(row["thread_id"])
    locale = worker_language()
    link = f"https://www.binance.com/{locale}/futures/{symbol}"
    images = {}
    if symbol in SYMBOLS and topic in ("x", "news"):
        try:
            images = {frame: render(db, symbol, frame) for frame in FRAMES}
        except CandlesUnavailable:
            pass
    db.execute(
        "UPDATE telegram_chart_requests SET state='sending',attempts=attempts+1,due=%s WHERE update_id=%s",
        (ts, row["update_id"]),
    )
    db.commit()
    if locale == "en":
        from .alert_language import english_alert
        images = {key: (image, english_alert(caption)) for key, (image, caption) in images.items()}
    ids = None
    state, error, delay = "sent", None, 0
    try:
        if not topic:
            raise DeliveryRejected()
        if not images:
            ids = [
                sender.send_text(
                    (f"{symbol} · Charts unavailable. Try again later.\n{link}" if locale == "en"
                     else f"{symbol} · 当前缺少最新 K 线，可稍后再点。\n{link}"),
                    topic=topic,
                    reply_to=row["original"],
                )
            ]
            state = "unavailable"
        else:
            # Telegram shows the album caption in the chat when only one photo has it.
            media = [
                {"type": "photo", "media": "attach://" + frame} for frame in images
            ]
            media[0]["caption"] = "\n\n".join(
                [*(caption for _, caption in images.values()), link]
            )
            ids = sender.album(
                row["thread_id"],
                row["original"],
                media,
                {
                    f: (f"{symbol}-{f}.png", image, "image/png")
                    for f, (image, _) in images.items()
                },
            )
    except FloodWait as exc:
        state, error, delay = "queued", "Telegram 限流", exc.seconds
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        state, error, delay = (
            "queued",
            "Telegram 连接失败",
            min(60, 2 ** min(row["attempts"], 6)),
        )
    except (httpx.RequestError, ReceiptUnknown):
        state, error = "unknown", "图片回执未知"
    except DeliveryRejected:
        state, error = "failed", "Telegram 拒绝回复"
    db.execute(
        """UPDATE telegram_chart_requests SET state=%s,error=%s,due=%s,message_ids=%s
               WHERE update_id=%s""",
        (state, error, now() + delay * 1000, ids, row["update_id"]),
    )


def main():
    from .telegram import status_commands

    start = now()
    chat = secret("telegram_chat")
    topics = configured_topics(chat, os.environ["ATLAS_TELEGRAM_TOPICS"])
    with httpx.Client() as client:
        sender = TelegramSender(secret("telegram_token"), chat, client, topics=topics)
        next_health = 0

        # If the optional alert command listener is active, both pollers must
        # dispatch /status identically while sharing a single update cursor.
        def read_status():
            return (
                client.get("http://api:8000/api/v1/status", timeout=4)
                .raise_for_status()
                .json()
            )

        status_reader = (
            read_status if os.getenv("TELEGRAM_COMMANDS_ENABLED") == "true" else None
        )

        wake = threading.Event()
        wire_wakeup.subscribe(wake)
        next_poll = 0
        while True:
            try:
                wake.clear()
                with connect() as db:
                    edit_one(db, sender)
                # An editorial completion may wake the edit queue early. Keep the
                # Telegram polling cadence independent of the incoming news rate.
                if time.monotonic() >= next_poll:
                    with connect() as db:
                        status_commands(db, sender, start, status_reader)
                    with connect() as db:
                        reply_one(db, sender)
                    next_poll = time.monotonic() + 2
                if time.monotonic() >= next_health:
                    mark("Telegram/Charts", "healthy", "合约图表回复就绪")
                    next_health = time.monotonic() + 30
                wake.wait(max(0, next_poll - time.monotonic()))
            except (
                httpx.HTTPError,
                ValueError,
                psycopg.Error,
                FloodWait,
                ReceiptUnknown,
                DeliveryRejected,
            ) as exc:
                delay = exc.seconds if isinstance(exc, FloodWait) else 5
                logger.warning("Telegram chart service: %s", type(exc).__name__)
                time.sleep(delay)


if __name__ == "__main__":
    main()
