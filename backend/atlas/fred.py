"""FRED public observations. Keep table rows and the CSV linked to the same series."""

import csv
import io
import logging
import re
from datetime import date, timedelta

import httpx

from .market import number


def clean(key, entries, lo=None, hi=None):
    rows = {}
    for stamp, text in entries:
        if not text or text.strip() in ("", ".", "—"):
            continue
        day = date.fromisoformat(stamp)
        if (lo and day < lo) or (hi and day > hi):
            continue
        value = number(text)
        if value <= 0 or rows.get(day, value) != value:
            raise ValueError(f"invalid FRED observation for {key}")
        rows[day] = value
    if not rows:
        raise ValueError(f"empty FRED series {key}")
    return [(key, t.isoformat(), v) for t, v in sorted(rows.items())]


def csv_points(key, raw):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not {"observation_date", key}.issubset(reader.fieldnames or ()):
        raise ValueError(f"unexpected FRED columns for {key}")
    return clean(key, ((r["observation_date"], r[key]) for r in reader))


def table_points(key, raw, start, end):
    """Read only the named table and the page's compact continuation. No JS."""
    if len(raw) > 4_000_000:
        raise ValueError("oversized FRED table")
    page = raw.decode("utf-8-sig")
    if not re.search(
        r">\s*Series ID\s*</th>\s*<td\b[^>]*>\s*" + re.escape(key) + r"\s*</td>", page
    ):
        raise ValueError(f"unexpected FRED table for {key}")
    pairs = re.findall(
        r"<th\b[^>]*>\s*(\d{4}-\d\d-\d\d)\s*</th>\s*<td\b[^>]*>\s*([^<]{0,40})</td>",
        page,
    )
    extra = re.search(r'<div\b[^>]*\bid=["\']extra-rows["\'][^>]*>([^<]*)</div>', page)
    if extra:
        for item in extra[1].split("#"):
            if item.strip():
                day, value = item.strip().split("|")
                pairs.append((day, value))
    return clean(key, pairs, start, end)


async def read(client, key, today):
    start = today - timedelta(days=150)
    try:
        r = await client.get(
            "https://fred.stlouisfed.org/graph/fredgraph.csv",
            params={"id": key, "cosd": start.isoformat()},
            headers={"User-Agent": f"python-httpx/{httpx.__version__}"},
            timeout=12,
        )
        r.raise_for_status()
        return csv_points(key, r.content)
    except (httpx.HTTPError, ValueError, csv.Error, TypeError) as exc:
        if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
            raise
        logging.getLogger(__name__).info(
            "FRED %s CSV unavailable (%s), reading public data table",
            key,
            type(exc).__name__,
        )
    r = await client.get("https://fred.stlouisfed.org/data/" + key, timeout=15)
    r.raise_for_status()
    return table_points(key, r.content, start, today)
