"""Archive real Prometheus scrape counts in quarter hours on the status volume."""

import asyncio
import logging
import sqlite3

import httpx

from .market import now

SLOT = 900_000
DAY = 86_400_000
BEIJING = 8 * 3_600_000
PERIODS = {"24h": (96, SLOT), "7d": (84, 8 * SLOT), "90d": (90, DAY)}
STORE = "/state/availability.sqlite"
PROM = "http://prometheus:9090/api/v1/"


def open_store(path):
    db = sqlite3.connect(path, timeout=5)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS probes(
        slot INTEGER, component TEXT, state TEXT, samples INTEGER NOT NULL,
        PRIMARY KEY(slot,component,state)) WITHOUT ROWID""")
    db.execute("CREATE TABLE IF NOT EXISTS sync(at INTEGER)")
    return db


def save(db, records, ts):
    with db:
        db.executemany(
            """INSERT INTO probes VALUES(?,?,?,?)
            ON CONFLICT(slot,component,state) DO UPDATE SET
            samples=max(probes.samples,excluded.samples)""",
            records,
        )
        db.execute(
            "DELETE FROM probes WHERE slot<?",
            ((ts + BEIJING) // DAY * DAY - BEIJING - 89 * DAY,),
        )
        db.execute("DELETE FROM sync")
        db.execute("INSERT INTO sync VALUES(?)", (ts,))


async def scrape(client, endpoint, params, *, partial=False):
    response = await client.get(PROM + endpoint, params=params)
    response.raise_for_status()
    body = response.json()
    if body.get("status") != "success":
        raise ValueError("Prometheus query failed")
    records = []
    for series in body["data"]["result"]:
        labels = series["metric"]
        points = [series["value"]] if partial else series["values"]
        for stamp, value in points:
            slot = round(float(stamp) * 1000) // SLOT * SLOT
            records.append(
                (slot, labels["component"], labels["state"], int(float(value)))
            )
    return records


def probe_query(window):
    # A failed API scrape has no component series, but Prometheus observed the outage.
    target = f'up{{job="atlas"}}[{window}]'
    failed = f"(count_over_time({target}) - sum_over_time({target})) > 0"
    api_down = f'label_replace(label_replace({failed}, "component", "api", "job", ".+"), "state", "down", "job", ".+")'
    return (
        f'count_over_time(atlas_component_state{{job="atlas"}}[{window}]) or {api_down}'
    )


async def archive(path=STORE):
    # One writer, independent of the monitor and of whether a browser is open.
    db = open_store(path)
    last_boundary = None
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            while True:
                ts = now()
                boundary = ts // SLOT * SLOT
                try:
                    records = []
                    if boundary != last_boundary:
                        # Re-read retained raw observations on restart or after a long gap.
                        start = max(boundary - 7 * DAY, last_boundary or 0)
                        records = await scrape(
                            client,
                            "query_range",
                            {
                                "query": probe_query("15m"),
                                "start": (start + SLOT - 1) / 1000,
                                "end": (boundary - 1) / 1000,
                                "step": 900,
                            },
                        )
                    records.extend(
                        await scrape(
                            client,
                            "query",
                            {
                                "query": probe_query(f"{ts - boundary + 1}ms"),
                                "time": ts / 1000,
                            },
                            partial=True,
                        )
                    )
                    save(db, records, ts)
                    last_boundary = boundary
                except (httpx.HTTPError, ValueError, sqlite3.Error) as exc:
                    logging.getLogger(__name__).warning(
                        "Availability archive retry: %s", type(exc).__name__
                    )
                await asyncio.sleep(60)
    finally:
        db.close()


def timeline(period, ts, path=STORE):
    size, width = PERIODS[period]
    last = (ts + BEIJING) // width * width - BEIJING
    first = last - (size - 1) * width
    db = sqlite3.connect(path)
    try:
        captured = db.execute("SELECT max(at) FROM sync").fetchone()[0]
        counts = db.execute(
            """SELECT component,(slot-?)/? AS bucket,state,sum(samples)
            FROM probes WHERE slot BETWEEN ? AND ? GROUP BY component,bucket,state""",
            (first, width, first, ts),
        )
        components = {}
        for component, bucket, state, samples in counts:
            if component not in components:
                components[component] = [None] * size
            cell = components[component][bucket]
            if cell is None:
                cell = components[component][bucket] = {}
            cell[state] = samples
        return dict(
            start=first, width=width, size=size, at=captured, components=components
        )
    finally:
        db.close()
