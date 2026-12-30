"""Poll the authorized Jin10 flash feed and enqueue new items for the News topic."""

import json
import logging
import os
import sys
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import psycopg

from .jin10_mcp import DailyQuota, Jin10Adapter, collect
from .market import now
from .news import report, sync_news
from .news_clock import HeadClock
from .store import connect
from .x_stream import secret

FEEDS = {"list_flash": "Jin10", "list_news": "Jin10/news"}
BEIJING = ZoneInfo("Asia/Shanghai")


def reserve(tool):
    day = datetime.now(BEIJING).date()
    with connect() as db:
        row = db.execute(
            """INSERT INTO jin10_tool_usage(tool,day,calls) VALUES(%s,%s,1)
            ON CONFLICT(tool,day) DO UPDATE SET calls=jin10_tool_usage.calls+1
            WHERE jin10_tool_usage.calls<1500 RETURNING calls""",
            (tool, day),
        ).fetchone()
    if not row:
        raise DailyQuota("工具当日额度已用完")


def next_day_delay():
    current = datetime.now(BEIJING)
    midnight = (current + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return int((midnight - current).total_seconds()) + 1


def sync(page_request, since, feed="list_flash", *, head_since=None, clock=None):
    sync_news(
        connect,
        "News/jin10/" + feed.removeprefix("list_"),
        "金十数据",
        since,
        lambda floor: collect(
            page_request, floor, feed, head_since=head_since, clock=clock
        ),
        clock=clock,
    )


def poll(feed, token, since, interval):
    limits = httpx.Limits(
        max_connections=2, max_keepalive_connections=1, keepalive_expiry=interval + 10
    )
    with httpx.Client(timeout=20, limits=limits) as client:
        api = Jin10Adapter(client, token, reserve=reserve)
        clock = HeadClock()
        last_call = float("-inf")
        head_since = max(now(), since)

        def page_request(cursor):
            nonlocal last_call
            time.sleep(max(0, last_call + interval - time.monotonic()))
            last_call = time.monotonic()
            if cursor is not None:
                return api.page(feed, cursor)
            clock.begin()
            data = api.page(feed, cursor)
            clock.finish()
            return data

        delay = interval
        while True:
            error = None
            try:
                if not api.tools:
                    api.initialize()
                sync(page_request, since, feed, head_since=head_since, clock=clock)
                delay = interval
            except (
                ValueError,
                KeyError,
                TypeError,
                StopIteration,
                httpx.HTTPError,
                psycopg.Error,
            ) as exc:
                clock.reset()
                api.tools.clear()
                error = type(exc).__name__
                delay = max(interval, min(3600, delay * 2))
                if isinstance(exc, DailyQuota):
                    delay = next_day_delay()
                if isinstance(exc, httpx.HTTPStatusError):
                    error += f" HTTP {exc.response.status_code}"
                    retry = exc.response.headers.get("Retry-After", "")
                    if retry.isdigit():
                        delay = max(delay, int(retry))
                logging.getLogger(__name__).warning("金十快讯读取失败 %s", error)
            try:
                report(FEEDS[feed], error, delay, clock=clock)
            except psycopg.Error:
                logging.getLogger(__name__).warning("金十状态暂时无法写入")
            if error is None:
                # Interval is measured between requests, including I/O. The
                # per-page guard and daily quota remain authoritative.
                time.sleep(max(0, last_call + interval - time.monotonic()))
            else:
                time.sleep(delay)


def main():
    token = secret("jin10_mcp_token")
    if len(sys.argv) > 1:
        with httpx.Client(timeout=20) as client:
            api = Jin10Adapter(client, token, reserve=reserve)
            api.initialize()
            tool = sys.argv[1]
            args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
            data = api.codes() if tool == "quote://codes" else api.call(tool, args)
            print(json.dumps(data, ensure_ascii=False))
        return
    interval = int(os.environ["ATLAS_JIN10_INTERVAL_SECONDS"])
    since = int(os.environ["ATLAS_JIN10_SINCE_MS"])
    if not token or min(since, interval) <= 0:
        raise ValueError("金十凭据或订阅参数未配置")
    threading.Thread(
        target=poll, args=("list_news", token, since, interval), daemon=True
    ).start()
    poll("list_flash", token, since, interval)


if __name__ == "__main__":
    main()
