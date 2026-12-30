"""Equation News REST records for gap recovery and historical replay."""

import re
import time
from datetime import datetime

from .news import collect_pages, sync_news
from .store import connect

ENDPOINT = "https://api.eqn.news/public/v1/news"
AUTHOR = "方程式新闻（Equation News）"
CURSOR_KEY = "News/equationnews/main"


def event(item, *, all_channels=False):
    number = item["no"]
    channels = item["channels"]
    if (
        type(number) is not int
        or number <= 0
        or not isinstance(channels, list)
        or not channels
        or (not all_channels and "main" not in channels)
    ):
        raise ValueError("无效的方程式主频道快讯")
    url = item["url"]
    if not re.fullmatch(rf"https://eqn\.news/(main|tradfi|monitor)/{number}", url):
        raise ValueError("方程式原文链接与编号不符")
    date = datetime.fromisoformat(item["time"])
    if date.utcoffset() is None:
        raise ValueError("方程式发布时间缺少时区")
    for field in ("zh", "en", "source"):
        if item.get(field) is not None and not isinstance(item[field], str):
            raise ValueError("方程式新闻文本字段格式异常")
    title = (item.get("zh") or "").strip() or (item.get("en") or "").strip()
    if not title:
        title = "该条快讯的内容请见原文"
    source = (item.get("source") or "").strip()
    return (
        f"equationnews:{number}",
        title,
        int(date.timestamp() * 1000),
        url,
        f"原始来源：{source}" if source else "",
    )


def sync(client, since, etag, *, head_since=None, clock=None):
    head_etag = None

    def page(before):
        nonlocal head_etag
        params = {"channel": "main", "limit": 50}
        headers = {}
        if before:
            time.sleep(1)
            params["before"] = before
        elif etag:
            headers["If-None-Match"] = etag
        if before is None and clock is not None:
            clock.begin()
        response = client.get(ENDPOINT, params=params, headers=headers)
        if response.status_code == 304 and headers:
            if clock is not None:
                clock.finish(unchanged=True)
            head_etag = etag
            return {"items": [], "has_more": False}
        response.raise_for_status()
        payload = response.json()
        items, cursor = payload["items"], payload["next_cursor"]
        if not isinstance(items, list):
            raise TypeError("方程式新闻列表格式异常")
        if before is None:
            head_etag = response.headers.get("ETag")
            if clock is not None:
                clock.finish()
        return {"items": items, "next_cursor": cursor, "has_more": cursor is not None}

    sync_news(
        connect,
        CURSOR_KEY,
        AUTHOR,
        since,
        lambda floor: collect_pages(
            page, floor, event, head_since=head_since, clock=clock
        ),
        clock=clock,
    )
    # A failed page or database commit must retry even when the latest page is unchanged.
    return head_etag
