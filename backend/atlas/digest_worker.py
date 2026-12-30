"""Prepare before the two New York deadlines and deliver once per edition."""

import argparse
import logging
import os
import time
from datetime import datetime
from pathlib import Path

import holidays
import httpx
from psycopg.types.json import Jsonb

from .language import current, localized_job, term, tr
from .digest_analysis import analyze
from .digest_archive import public_report
from .digest_data import (
    BJ,
    HOUR,
    NY,
    agenda,
    candle_tracks,
    clock,
    market_rows,
    news_items,
)
from .digest_pdf import render
from .favorites import selected
from .integrations import DeliveryRejected, FloodWait, ReceiptUnknown, TelegramSender
from .market import SYMBOLS, now
from .store import connect
from .telegram_topics import configured_topics

LOG = logging.getLogger("atlas.digest")
CLOSED = holidays.financial_holidays("XNYS")
EDITIONS = {"early": ("美股盘前早报", 3, 30), "open": ("美股开盘前报", 9, 0)}
PREPARE = 5 * 60_000
GRACE = 25 * 60_000


def edition_title(edition, language):
    if language == "en":
        return {"early": "US morning brief", "open": "US opening brief"}.get(edition, "US premarket preview")
    return EDITIONS[edition][0] if edition in EDITIONS else "美股盘前汇报 · 测试版"


def due(ts):
    local = datetime.fromtimestamp(ts / 1000, NY)
    if local.weekday() >= 5 or local.date() in CLOSED:
        return
    for name, (_, hour, minute) in EDITIONS.items():
        target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        slot = int(target.timestamp() * 1000)
        if slot - PREPARE <= ts < slot + GRACE:
            yield name, slot


def telegram_summary(evidence, brief):
    """Keep whole confirmation/invalidation pairs within Telegram's UTF-16 budget."""
    rows = [r for r in evidence["markets"] if r["fresh"] and r["change"] is not None]
    up = sum(r["change"] > 0 for r in rows)
    down = sum(r["change"] < 0 for r in rows)
    stats = (
        f"上涨 {up}　下跌 {down}　持平 {len(rows) - up - down}　"
        f"不可比 {len(evidence['markets']) - len(rows)}"
    )

    if current() == "en":
        stats = f"Up {up} · Down {down} · Flat {len(rows)-up-down} · N/A {len(evidence['markets'])-len(rows)}"

    def clean(value):
        return " ".join(value.split())

    def fits(text):
        return len(text.encode("utf-16-le")) <= 1800

    cutoff = ""
    if end := evidence.get("cutoff"):
        cutoff = tr("截至", "As of") + f" {clock(end)} ET  /  {clock(end, BJ)} UTC+8"
    named = [r for r in rows if r.get("symbol")]
    positive = max(
        (r for r in named if r["change"] > 0), key=lambda r: r["change"], default=None
    )
    negative = min(
        (r for r in named if r["change"] < 0), key=lambda r: r["change"], default=None
    )
    extremes = "　".join(
        f"{label} {r['symbol'].removesuffix('USDT')} {r['change']:+.2f}%"
        for label, r in ((tr("领涨", "Leader"), positive), (tr("领跌", "Laggard"), negative))
        if r
    )
    if extremes and "start" in evidence and end:
        window = tr("近 24h", "Last 24h") if end-evidence["start"]==24*HOUR else tr("早报以来", "Since morning") if evidence.get("edition")=="open" else tr("本窗口", "Window")
        extremes = window + "　" + extremes
    head = "\n\n".join([clean(brief.lead), "\n".join(filter(None, [stats, extremes]))])
    refs = {item["id"]: item for item in evidence.get("news", [])}
    stories = []
    for n in brief.news[:3]:
        ref = refs.get(n.id)
        if not ref:
            stories.append("• " + clean(n.headline))
            continue
        source = ("X @" if ref.get("channel") == "X" else "") + clean(
            ref["source"]
        ).lstrip("@")[:24]
        stamp = ref["time"] if ref.get("late") else ref["time"][-5:]
        if ref.get("late"):
            stamp += tr(" ET 已发布 · ", " ET published · ") + ref["available"][-5:] + tr(" ET 收录", " ET received")
        else:
            stamp += " ET"
        stories.append(f"• {clean(n.headline)}\n   {source}  ·  {stamp}")
    plans = [
        f"{r.symbol.removesuffix('USDT')} · {term(r.bias)}\n  {tr('确认','Confirm')}　{clean(r.confirm)}\n  {tr('失效','Invalid')}　{clean(r.invalidation)}"
        for r in brief.outlook[:3]
    ]

    def compose(story_count, plan_count, extras):
        blocks = [head]
        if story_count:
            labels = stories[:story_count]
            if extras and refs and len(clean(brief.news[0].impact)) <= 100:
                labels[0] += "\n   " + clean(brief.news[0].impact)
            blocks.append(tr("影响市场的消息\n", "Market news\n") + "\n".join(labels))
        if extras and evidence.get("agenda"):
            event = evidence["agenda"][0]
            if len(event["title"]) <= 72:
                blocks.append(tr("待公布", "Upcoming") + f"　{event['time']} ET\n{clean(event['title'])}")
        if plan_count:
            blocks.append(tr("开盘观察\n", "At the open\n") + "\n\n".join(plans[:plan_count]))
        omitted = len(brief.outlook) - plan_count
        if omitted:
            blocks.append(tr(f"另有 {omitted} 个合约的完整条件见附件。", f"See PDF for {omitted} more contracts."))
        if cutoff:
            blocks.append(cutoff)
        return "\n\n".join(blocks)

    # Never split a source reference or drop the invalidation half of a scenario.
    choices = []
    for count in range(len(stories) + 1):
        for scenario in range(len(plans) + 1):
            for extras in (True, False):
                text = compose(count, scenario, extras)
                if fits(text):
                    score = (
                        10 * bool(count)
                        + 10 * bool(scenario)
                        + 2 * min(scenario, 2)
                        + count
                        + extras
                    )
                    choices.append(((score, scenario, count), text))
    if choices:
        return max(choices, key=lambda item: item[0])[1]
    raise ValueError("invalid digest caption")


@localized_job
def make(db, edition, cutoff, override):
    start = cutoff - 24 * HOUR
    if edition == "open":
        # Since the early edition's evidence cutoff, including its preparation time.
        boundary = datetime.fromtimestamp(cutoff / 1000, NY).replace(
            hour=3, minute=25, second=0, microsecond=0
        )
        start = int(boundary.timestamp() * 1000)
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    stars = selected(db) if override is None else override
    evidence = {
        "stars": stars,
        "candles": candle_tracks(db, stars, cutoff),
        "edition": edition,
        "agenda": agenda(db, cutoff),
        "start": start,
        "cutoff": cutoff,
        "window": [clock(start), clock(cutoff)],
        "markets": market_rows(db, cutoff, start),
        "news": news_items(db, start, cutoff),
    }
    db.commit()
    title = edition_title(edition, current())
    brief = analyze(evidence)
    caption = telegram_summary(evidence, brief)
    report = public_report(evidence, brief)
    report["language"] = current()
    return render(evidence, brief, title), caption, report


def work(edition, slot, sender, override=None, output=None):
    day = datetime.fromtimestamp(slot / 1000, NY).date()
    key = f"{day}-{edition}"
    with connect() as db:
        if not db.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS ok",
            ("atlas/digest/" + key,),
        ).fetchone()["ok"]:
            return
        row = db.execute(
            "SELECT state,retry_at,message_id FROM daily_digests WHERE id=%s", (key,)
        ).fetchone()
        db.commit()
        if not row:
            cutoff = slot - PREPARE if edition in EDITIONS else slot
            pdf, caption, *reports = make(db, edition, cutoff, override)
            db.execute(
                "INSERT INTO daily_digests(id,cutoff,pdf,caption,report) VALUES(%s,%s,%s,%s,%s)",
                (key, cutoff, pdf, caption, Jsonb(reports[0]) if reports else None),
            )
            db.commit()
            row = {"state": "ready", "retry_at": 0}
        if output:
            pdf = db.execute(
                "SELECT pdf FROM daily_digests WHERE id=%s", (key,)
            ).fetchone()["pdf"]
            Path(output).write_bytes(bytes(pdf))
        if row["state"] == "accepted":
            return row["message_id"]
        if not sender or row["state"] != "ready" or now() < max(slot, row["retry_at"]):
            return
        if edition in EDITIONS and now() >= slot + GRACE:
            return
        stored = db.execute(
            "SELECT pdf,caption,report FROM daily_digests WHERE id=%s", (key,)
        ).fetchone()
        pdf = stored["pdf"]
        # This reservation survives process death and prevents an ambiguous repeat upload.
        db.execute("UPDATE daily_digests SET state='sending' WHERE id=%s", (key,))
        db.commit()
        mid, retry = None, 0
        try:
            caption = edition_title(edition, (stored["report"] or {}).get("language", "zh-CN"))
            mid = sender.send_pdf(
                bytes(pdf),
                f"Atlas-{key}.pdf",
                f"{day}  {caption}\n\n" + (stored["caption"] or ""),
                "digest",
                sources=(stored["report"] or {}).get("news", []),
            )
            state = "accepted"
        except FloodWait as exc:
            state, retry = "ready", now() + exc.seconds * 1000
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            state, retry = "ready", now() + 30_000
        except DeliveryRejected:
            state = "rejected"
        except (ReceiptUnknown, httpx.RequestError):
            state = "unknown"
        db.execute(
            "UPDATE daily_digests SET state=%s,message_id=%s,retry_at=%s WHERE id=%s",
            (state, mid, retry, key),
        )
        LOG.info("%s %s receipt=%s", key, state, mid)
        return mid


def destination(client):
    credentials = Path("/run/secrets")
    chat = (credentials / "telegram_chat").read_text().strip()
    topics = configured_topics(chat, os.environ["ATLAS_TELEGRAM_TOPICS"])
    if "digest" not in topics:
        raise ValueError("日常摘要话题未配置")
    return TelegramSender(
        (credentials / "telegram_token").read_text().strip(),
        chat,
        client,
        topics=topics,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--stars", nargs="*", choices=SYMBOLS)
    parser.add_argument("--output")
    parser.add_argument("--send", action="store_true", help="deliver the dated preview")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with httpx.Client() as client:
        if args.preview:
            mid = work(
                "preview",
                now(),
                destination(client) if args.send else None,
                args.stars,
                args.output,
            )
            if args.send and mid is None:
                raise SystemExit("本次投递未确认")
            print(f"message_id={mid}")
            return
        sender = destination(client)
        while True:
            try:
                for edition, slot in due(now()):
                    work(edition, slot, sender)
            except Exception as exc:  # noqa: BLE001 - protect the next edition, redact upstream errors
                LOG.error("digest preparation failed: %s", type(exc).__name__)
                time.sleep(30)
            time.sleep(5)


if __name__ == "__main__":
    main()
