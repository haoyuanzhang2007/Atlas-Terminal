"""Send triggered contract price alerts directly to the Terminal Bark device."""

import hashlib
import json
import os
import time
from pathlib import Path

import httpx

from .market import now
from .price_alerts import price_alert_text
from .store import connect


def deliver(db, client, key, since_ms):
    at = now()
    with db.transaction():
        row = db.execute(
            """UPDATE price_alerts SET bark_state='sending', bark_attempts=bark_attempts+1,
                   bark_due=%s WHERE id=(
                 SELECT id FROM price_alerts WHERE triggered_at >= %s AND state <> 'cancelled'
                   AND bark_state IS DISTINCT FROM 'accepted' AND bark_due<=%s
                   AND NOT EXISTS (SELECT 1 FROM alert_delivery_gates WHERE destination='bark:price'
                                   AND dedupe_key='*' AND allow_after>%s)
                 ORDER BY triggered_at,id LIMIT 1 FOR UPDATE SKIP LOCKED
               ) RETURNING id,symbol,target,direction,triggered_at,hit_price,bark_attempts""",
            (at + 60_000, since_ms, at, at),
        ).fetchone()
    if not row:
        return False
    ident = "atlas/price/" + str(row["id"])
    payload = {
        "device_key": key,
        "title": f"P0 · 价格预警 · {row['symbol']}",
        "body": price_alert_text(row),
        "group": "Terminal",
        "level": "critical",
        "isArchive": "1",
        "id": hashlib.sha256(ident.encode()).hexdigest(),
    }
    delay = min(3600, 30 * 2 ** min(7, row["bark_attempts"] - 1))
    limited = False
    try:
        response = client.post(
            "https://api.day.app/push", json=payload, timeout=5, follow_redirects=False
        )
        limited = response.status_code == 429
        if limited:
            wait = response.headers.get("Retry-After", "")
            if wait.isascii() and wait.isdigit() and len(wait) <= 9:
                delay = max(delay, int(wait))
        response.raise_for_status()
        receipt = response.json()
        if not isinstance(receipt, dict) or receipt.get("code") != 200:
            raise ValueError("Bark rejected delivery")
    except (httpx.HTTPError, ValueError):
        state, due = "retry", now() + delay * 1000
    else:
        state, due = "accepted", 0
    with db.transaction():
        if limited:
            db.execute(
                """INSERT INTO alert_delivery_gates(destination,dedupe_key,event_id,allow_after)
                   VALUES('bark:price','*',%s,%s) ON CONFLICT(destination,dedupe_key) DO UPDATE
                   SET allow_after=greatest(alert_delivery_gates.allow_after,excluded.allow_after),
                       event_id=excluded.event_id""",
                (ident, due),
            )
        db.execute(
            """UPDATE price_alerts SET bark_state=%s,bark_due=%s
               WHERE id=%s AND bark_state='sending' AND bark_attempts=%s""",
            (state, due, row["id"], row["bark_attempts"]),
        )
    return True


def main():
    key = json.loads(Path("/run/secrets/bark_delivery").read_text())["device_key"]
    if not isinstance(key, str) or not key.strip():
        raise ValueError("missing Bark device key")
    since_ms = int(os.environ["ATLAS_PRICE_BARK_SINCE_MS"])
    if since_ms <= 0:
        raise ValueError("missing Bark activation time")
    heartbeat = Path("/tmp/price-bark")
    with httpx.Client() as client, connect() as db:
        while True:
            sent = deliver(db, client, key, since_ms)
            heartbeat.touch()
            if not sent:
                time.sleep(1)


if __name__ == "__main__":
    main()
