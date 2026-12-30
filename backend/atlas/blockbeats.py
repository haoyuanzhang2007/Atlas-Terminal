"""BlockBeats Chinese newsflash reader. One bounded, authenticated request per slot."""

import json
import logging
import os
import re
import time
from datetime import UTC, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

import httpx
import psycopg

from . import blockbeats_budget as budget
from .market import now
from .news import report, sync_news
from .news_clock import HeadClock
from .store import connect

ENDPOINT = "https://api-pro.theblockbeats.info/v1/newsflash"
PAGE_SIZE = 50
MAX_BYTES = 3_000_000
AUTHOR = "律动 BlockBeats"
CURSOR = "News/blockbeats/flash"
BEIJING = timezone(timedelta(hours=8))
LOG = logging.getLogger(__name__)


class FeedError(ValueError):
    """Only fixed, non-sensitive labels cross the error boundary."""

    def __init__(self, label, wait=0):
        super().__init__(label)
        self.wait = wait


class PlainText(HTMLParser):
    """Extract visible text and paragraph boundaries. Never retrieve links or embeds."""

    HIDDEN = frozenset(
        {"script", "noscript", "style", "iframe", "svg", "template", "object"}
    )
    BLOCKS = frozenset(
        {"p", "br", "li", "div", "tr", "blockquote", "h1", "h2", "h3", "h4", "hr"}
    )

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden.append(tag)
        elif not self.hidden and tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(value):
    if not isinstance(value, str) or len(value) > 100_000 or "\x00" in value:
        raise ValueError("快讯文本格式无效")
    # Reject unpaired UTF-16 escapes before a single row can poison the DB batch.
    value.encode("utf-8")
    parser = PlainText()
    parser.feed(value)
    parser.close()
    text = "".join(parser.parts)
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def event(item, stamp):
    ident = item["id"]
    if type(ident) is not int or not 0 < ident < 10**19:
        raise ValueError("快讯编号无效")
    link = item["link"]
    if not isinstance(link, str) or not re.fullmatch(
        rf"https://(?:(?:m|www)\.)?(?:theblockbeats\.info|blockbeats\.cn)/flash/{ident}/?",
        link,
    ):
        raise ValueError("快讯链接或编号无效")
    raw = item["create_time"]
    if not isinstance(raw, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", raw
    ):
        raise ValueError("快讯时间格式无效")
    date = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BEIJING)
    published = int(date.timestamp() * 1000)
    if not 0 < published <= stamp + 60_000:
        raise ValueError("快讯发布时间异常")
    title = " ".join(plain(item["title"]).split())
    body = plain(item["content"])
    if not title:
        if not body:
            raise ValueError("快讯正文为空")
        title = body.splitlines()[0][:180]
    # Keep only the provider permalink. Do not navigate arbitrary URLs in content.
    return (
        f"blockbeats:{ident}",
        title[:7000],
        published,
        link,
        body if body != title else "",
    )


def retry_delay(raw):
    if not raw:
        return 0
    if re.fullmatch(r"[0-9]{1,8}", raw):
        return int(raw)
    try:
        stamp = parsedate_to_datetime(raw)
        if stamp.tzinfo is not None:
            return max(0, int((stamp - datetime.now(UTC)).total_seconds()) + 1)
    except (OverflowError, TypeError, ValueError):
        pass
    return 0


def fetch(client, key):
    with client.stream(
        "GET",
        ENDPOINT,
        headers={"api-key": key, "Accept": "application/json"},
        params={"page": 1, "size": PAGE_SIZE, "lang": "cn"},
        follow_redirects=False,
    ) as response:
        status = response.status_code
        if status != 200:
            raise FeedError(
                f"BlockBeats HTTP {status}",
                max(
                    retry_delay(response.headers.get("retry-after")),
                    21600 if status in (401, 402, 403) else 0,
                ),
            )
        data = bytearray()
        for chunk in response.iter_bytes(chunk_size=32_768):
            if len(data) + len(chunk) > MAX_BYTES:
                raise FeedError("BlockBeats 响应超长")
            data.extend(chunk)
    payload = json.loads(data)
    if not isinstance(payload, dict) or type(payload.get("status")) is not int:
        raise FeedError("BlockBeats 接口格式异常")
    code = payload["status"]
    if code != 0:
        # Some plan and credential failures have a successful HTTP envelope.
        # Do not echo any business message, which can contain account identifiers.
        reason = str(payload.get("message", "")).lower()
        if any(x in reason for x in ("quota", "credit", "balance", "额度", "余额")):
            raise FeedError("BlockBeats 账户额度不足", 86400)
        if code in (100, 401, 402, 403) or any(
            x in reason for x in ("api key", "api-key", "密钥")
        ):
            raise FeedError("BlockBeats 密钥或权限异常", 21600)
        if code == 429 or "rate limit" in reason:
            raise FeedError("BlockBeats 接口限流", 1800)
        raise FeedError("BlockBeats 业务请求失败")
    page = payload.get("data")
    if (
        not isinstance(page, dict)
        or type(page.get("page")) is not int
        or page["page"] != 1
    ):
        raise FeedError("BlockBeats 页码异常")
    items = page.get("data")
    if not isinstance(items, list) or not items or len(items) > PAGE_SIZE:
        raise FeedError("BlockBeats 快讯列表异常")
    return items


def sync(client, key, since, clock):
    rejected = 0
    gap = False

    def collect(floor):
        nonlocal rejected, gap
        clock.begin()
        items = fetch(client, key)
        clock.finish()
        rows = {}
        for entry in items:
            try:
                if not isinstance(entry, dict):
                    raise TypeError("快讯项目格式无效")
                row = event(entry, clock.finished)
                if row[0] in rows and row != rows[row[0]]:
                    raise ValueError("同页出现矛盾编号")
            except (TypeError, KeyError, ValueError, OverflowError, AssertionError):
                rejected += 1
                continue
            rows[row[0]] = row
        if not rows:
            raise FeedError("BlockBeats 没有有效快讯")
        ordered = sorted(rows.values(), key=lambda r: (r[2], r[0]))
        # A full head without an overlap can mean an outage. Never spend extra
        # calls paging through history or pretend the missing period was read.
        gap = len(items) == PAGE_SIZE and ordered[0][2] > floor
        if rejected:
            clock.reset()
        else:
            clock.page(ordered)
        # Revisit a bounded overlap even after a restart. No item predating
        # activation becomes an inbox item or an AI job.
        cutoff = max(since, min(floor, clock.finished - 1_800_000))
        return [r for r in ordered if r[2] >= cutoff]

    sync_news(connect, CURSOR, AUTHOR, since, collect, clock=clock)
    if gap:
        with connect() as db:
            budget.set_counter(db, budget.GAP, now())
    return "BlockBeats 部分快讯格式异常" if rejected else None


def attempt(client, key, since, clock, backoff):
    try:
        with connect() as db:
            slot = budget.reserve(db, now())
    except ValueError:
        clock.reset()
        report(budget.PROVIDER, "BlockBeats 计数异常，已暂停请求", budget.INTERVAL)
        return budget.INTERVAL, backoff
    if not slot.allowed:
        remaining = max(1, (slot.due - now() + 999) // 1000)
        if slot.calls >= budget.LIMIT:
            report(budget.PROVIDER, "BlockBeats 本地调用上限已到", remaining)
        return remaining, backoff
    try:
        warning = sync(client, key, since, clock)
    except (
        httpx.HTTPError,
        psycopg.Error,
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
    ) as exc:
        clock.reset()
        backoff = min(3600, max(budget.INTERVAL, backoff * 2))
        delay = backoff
        if isinstance(exc, FeedError):
            error = str(exc)
            delay = max(delay, exc.wait)
        elif isinstance(exc, psycopg.Error):
            error = "BlockBeats 入库异常"
        elif isinstance(exc, httpx.HTTPError):
            error = "BlockBeats 网络异常"
        else:
            error = "BlockBeats 响应异常"
        LOG.warning("%s", error)
        with connect() as db:
            budget.defer(db, slot, now() + delay * 1000)
        report(budget.PROVIDER, error, delay)
        return delay, backoff
    delay = max(1, (slot.due - now() + 999) // 1000)
    report(budget.PROVIDER, warning, delay, clock=clock)
    return delay, 0


def main():
    since = int(os.environ["ATLAS_BLOCKBEATS_SINCE_MS"])
    if not 0 < since <= now() or os.getenv("ATLAS_EVENT_AI") != "1":
        raise SystemExit("请核对 BlockBeats 启用时间与新闻评级开关")
    key = Path("/run/secrets/blockbeats_api_key").read_text().strip()
    if not re.fullmatch(r"[!-~]{8,1024}", key):
        raise SystemExit("BlockBeats 凭据格式无效")
    clock = HeadClock()
    backoff = 0
    with httpx.Client(trust_env=False, timeout=httpx.Timeout(16, connect=6)) as client:
        while True:
            try:
                delay, backoff = attempt(client, key, since, clock, backoff)
            except (psycopg.Error, ValueError):
                clock.reset()
                LOG.warning("BlockBeats 游标或来源状态暂时不可用")
                delay = 60
            time.sleep(delay)


if __name__ == "__main__":
    main()
