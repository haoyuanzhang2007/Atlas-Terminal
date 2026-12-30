"""Versioned volume alert and local-only Telegram delivery contract."""

from typing import Protocol
import os
from psycopg.types.json import Jsonb

from .market import (
    MARKET_CONFIG,
    LIVE_RULES,
    LIMIT_MS,
    indicators,
    extended_indicators,
    now,
)
from .store import bars


class Sender(Protocol):
    def send(self, event): ...


class Preview:
    def send(self, event):
        # Materialize the message in the local outbox. This sink has no network client.
        if not event["detail"] or not event["symbol"]:
            raise ValueError("incomplete alert")


def evaluate(db, symbol):
    recent = bars(db, symbol, 90)
    settled = [r for r in recent if r["closed"]]
    if not settled or now() - settled[-1]["ts"] >= 150_000:
        return
    current = indicators(recent)
    multiple = current["rvol20"]
    ages = {
        r["name"]: now() - r["ts"]
        for r in db.execute("SELECT name,ts FROM channels WHERE symbol=%s", (symbol,))
    }
    if any(ages.get(ch, float("inf")) > limit for ch, limit in LIMIT_MS.items()):
        return
    ts = settled[-1]["ts"]
    price = settled[-1]["c"]
    for old in db.execute(
        "SELECT * FROM previews WHERE symbol=%s AND NOT (features ? 'watch_revision') AND acknowledged_at IS NULL AND lifecycle IN ('watching','confirmed') AND at<%s FOR UPDATE",
        (symbol, ts),
    ):
        downward = old["rule"] == "rvol20:v1" and old["features"].get("direction") == "bar_down"
        reference = old["reference_price"]
        invalidation = old["invalidation_price"] or reference
        if ts - old["at"] >= 360000:
            state, reason = "expired", "超过六分钟有效窗"
        elif invalidation and (price > invalidation if downward else price < invalidation):
            state = "invalidated"
            reason = "后续收盘升破候选失效价" if downward else "后续收盘跌破候选失效价"
        elif (
            old["lifecycle"] == "watching"
            and reference
            and (price < reference if downward else price > reference)
        ):
            state = "confirmed"
            reason = "后续收盘低于触发收盘价" if downward else "后续收盘超过触发收盘价"
        else:
            continue
        db.execute("UPDATE previews SET lifecycle=%s WHERE id=%s", (state, old["id"]))
        db.execute(
            "INSERT INTO signal_history VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (old["id"], state, now(), reason),
        )
    if multiple is None or multiple < min(
        LIVE_RULES["minimum_rvol20"], LIVE_RULES["reclaim_rvol20"]
    ):
        return

    def save(rule, detail, invalidation, features):
        volume = rule == "rvol20:v1"
        features.update(
            config_version=MARKET_CONFIG["version"],
            volume_threshold=LIVE_RULES["minimum_rvol20" if volume else "reclaim_rvol20"],
            source=os.getenv("MARKET_MODE", "idle"),
            closed_only=True,
        )
        ident = f"{rule}:{symbol}:{ts}"
        db.execute(
            """INSERT INTO previews(id,symbol,at,detail,reference_price,rule,invalidation_price,features,cooldown_seconds,aggregation_window)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (
                ident,
                symbol,
                ts,
                detail,
                price,
                rule,
                invalidation,
                Jsonb(features),
                LIVE_RULES["cooldown_seconds" if volume else "reclaim_cooldown_seconds"],
                LIVE_RULES["aggregation_seconds"],
            ),
        )
        for state, reason in (("new", detail), ("watching", "等待后续收盘确认")):
            db.execute(
                "INSERT INTO signal_history VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (ident, state, now() + (state == "watching"), reason),
            )
        db.execute(
            "INSERT INTO deliveries(event_id,destination,available_at) VALUES(%s,'local_preview',%s) ON CONFLICT DO NOTHING",
            (ident, now()),
        )

    atr_now = current["atr14"]
    if (
        multiple >= LIVE_RULES["minimum_rvol20"]
        and atr_now
        and abs(price - settled[-1]["o"]) >= LIVE_RULES["minimum_body_atr"] * atr_now
        and not db.execute(
            """SELECT 1 FROM previews WHERE symbol=%s AND rule='rvol20:v1'
                   AND at>%s AND at<=%s LIMIT 1""",
            (symbol, ts - LIVE_RULES["cooldown_seconds"] * 1000, ts),
        ).fetchone()
    ):
        save(
            "rvol20:v1",
            f"已收盘 1m 成交量为此前 20 根均量的 {multiple:.2f} 倍，实体 {abs(price - settled[-1]['o']) / atr_now:.2f} ATR",
            price,
            {
                "rvol20": multiple,
                "window": 20,
                "body_atr": abs(price - settled[-1]["o"]) / atr_now,
                "direction": "bar_up"
                if price > settled[-1]["o"]
                else "bar_down"
                if price < settled[-1]["o"]
                else "bar_flat",
            },
        )
    if multiple < LIVE_RULES["reclaim_rvol20"]:
        return
    previous = extended_indicators(settled[:-1], 1)
    low = previous["boll_lower"]
    atr = current["atr14"]
    if low is None or not atr:
        return
    last = settled[-1]
    if (
        last["l"] < low < price
        and price > last["o"]
        and price - last["l"] < LIVE_RULES["maximum_reversal_atr"] * atr
    ):
        event = db.execute(
            "SELECT source,external_id,title FROM event_items WHERE scheduled BETWEEN %s AND %s ORDER BY scheduled,source,external_id LIMIT 1",
            (ts - 1800000, ts + 1800000),
        ).fetchone()
        detail = f"下轨回收候选 · 下探 {low:.2f} 后阳线收回，RVOL {multiple:.2f}×，失效价 {last['l']:.2f}"
        save(
            "band-reclaim:v1",
            detail,
            last["l"],
            dict(
                boll_lower=low,
                rvol20=multiple,
                atr14=atr,
                max_stop_atr=LIVE_RULES["maximum_reversal_atr"],
                stop_atr=(price - last["l"]) / atr,
                event_risk=event["title"] if event else None,
                related_event_ids=[event["source"] + "/" + event["external_id"]]
                if event
                else [],
                regime="overshoot",
                direction="long_candidate",
            ),
        )


def reserve_notification(db, destination, event, ts):
    # The same event may retry. Other events for this rule share the cooldown.
    return bool(
        db.execute(
            """INSERT INTO alert_delivery_gates(destination,dedupe_key,event_id,allow_after) VALUES(%s,%s,%s,%s)
        ON CONFLICT(destination,dedupe_key) DO UPDATE SET event_id=excluded.event_id,allow_after=excluded.allow_after
        WHERE alert_delivery_gates.allow_after<=%s OR alert_delivery_gates.event_id=excluded.event_id""",
            (
                destination,
                event["dedupe_key"],
                event["id"],
                ts + 1000 * event["cooldown_seconds"],
                ts,
            ),
        ).rowcount
    )


def grouped_leader(db, destination, event):
    row = db.execute(
        """SELECT leader.id FROM alert_delivery_gates g JOIN previews leader ON leader.id=g.event_id
      WHERE g.destination=%s AND g.dedupe_key=%s AND leader.at<=%s AND leader.at+1000*leader.aggregation_window>=%s""",
        (destination, event["dedupe_key"], event["at"], event["at"]),
    ).fetchone()
    return row["id"] if row else None


def flush_one(db, sender):
    # Shared throttle, duplicate suppression and retry state survive a restart.
    ts = now()
    db.execute(
        """WITH expired AS (UPDATE previews SET lifecycle='expired' WHERE lifecycle IN ('confirmed','watching')
        AND acknowledged_at IS NULL AND at+360000<%s RETURNING id,at)
        INSERT INTO signal_history SELECT id,'expired',at+360000,'超过六分钟有效窗' FROM expired ON CONFLICT DO NOTHING""",
        (ts,),
    )
    event = db.execute(
        """SELECT p.*,d.attempts FROM deliveries d JOIN previews p ON d.event_id=p.id
        WHERE d.state='queued' AND d.available_at<=%s ORDER BY d.available_at
        LIMIT 1 FOR UPDATE OF d SKIP LOCKED""",
        (ts,),
    ).fetchone()
    if not event:
        return
    suppressed = None
    group_id = None
    if (
        event["expires_at"] <= ts
        or event["acknowledged_at"]
        or event["lifecycle"] in ("expired", "invalidated")
    ):
        suppressed = "expired"
    elif not reserve_notification(db, "local_preview", event, ts):
        group_id = grouped_leader(db, "local_preview", event)
        suppressed = "grouped" if group_id else "cooldown"
    if suppressed:
        db.execute(
            "UPDATE deliveries SET state=%s,processed_at=%s,grouped_into=%s WHERE event_id=%s AND destination='local_preview'",
            (suppressed, ts, group_id, event["id"]),
        )
        return
    attempts = event["attempts"] + 1
    state, error, next_at = "previewed", None, ts
    try:
        sender.send(event)
    except Exception as exc:
        error = type(exc).__name__
        state = "failed" if attempts >= 3 else "queued"
        next_at = ts + min(60, 2**attempts) * 1000
    db.execute(
        """UPDATE deliveries SET state=%s,attempts=%s,available_at=%s,processed_at=%s,error=%s
        WHERE event_id=%s AND destination='local_preview'""",
        (state, attempts, next_at, ts, error, event["id"]),
    )
