"""Optional public feeds. No delivery, trading, AI or remote rule changes."""
import asyncio
import logging
import os
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter

from . import macro, x_stream
from .capacity import wait_for_space
from .depth import run as collect_depth
from .store import connect

router = APIRouter(prefix="/subscriptions")
Provider = Literal["fed", "ecb"]
FEEDS = {"fed": "Federal Reserve", "ecb": "ECB Press"}
TOKEN = Path("/run/secrets/x_bearer_token")


@router.get("/news")
def news():
    with connect() as db:
        rows = db.execute("SELECT provider FROM news_subscriptions ORDER BY provider")
        return {"available": FEEDS, "enabled": [r["provider"] for r in rows]}


@router.put("/news/{provider}")
def subscribe(provider: Provider):
    with connect() as db:
        db.execute("INSERT INTO news_subscriptions VALUES (%s) ON CONFLICT DO NOTHING", (provider,))
    return {"ok": True}


@router.delete("/news/{provider}")
def unsubscribe(provider: Provider):
    with connect() as db:
        db.execute("DELETE FROM news_subscriptions WHERE provider=%s", (provider,))
    return {"ok": True}


async def collect_news(client):
    while True:
        for provider in news()["enabled"]:
            await macro.collect(client, FEEDS[provider], 900)
        await asyncio.sleep(60)


async def recent(client, token, handles):
    # One bounded recent page per group. No remote stream rules to overwrite.
    ordered = sorted(handles)
    for pos in range(0, len(ordered), 10):
        group = ordered[pos:pos + 10]
        query = "(" + " OR ".join("from:" + h for h in group) + ") -is:retweet -is:reply"
        response = await client.get(
            "https://api.x.com/2/tweets/search/recent",
            params={**x_stream.FIELDS, "query": query, "max_results": 50},
            headers={"Authorization": "Bearer " + token},
        )
        payload = response.raise_for_status().json()
        if payload.get("errors"):
            raise ValueError("X returned partial errors")
        users = x_stream.users_in(payload)
        for item in payload.get("data", []):
            post = x_stream.post_from(item, users, group)
            if post:
                x_stream.persist(post, item, payload, deliver=False)


async def collect_x():
    token = TOKEN.read_text().strip()
    if not token:
        raise ValueError("Missing X token")
    async with httpx.AsyncClient(trust_env=False, timeout=15) as client:
        while True:
            await wait_for_space()
            try:
                handles = x_stream.accounts()
                if handles:
                    await recent(client, token, handles)
                    x_stream.mark("X", "healthy", "最近搜索轮询成功")
                else:
                    x_stream.mark("X", "not_configured", "尚未添加账号")
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                x_stream.mark("X", "degraded", "最近搜索轮询失败")
                logging.warning("X poll failed (%s)", type(exc).__name__)
            await asyncio.sleep(300)


async def main():
    if os.getenv("MARKET_MODE") != "binance":
        raise SystemExit("Public feeds require binance mode")
    async with httpx.AsyncClient(trust_env=False, timeout=15) as client, asyncio.TaskGroup() as group:
        group.create_task(collect_depth(client))
        group.create_task(collect_news(client))
        if TOKEN.exists():
            group.create_task(collect_x())
        else:
            x_stream.mark("X", "not_configured", "未启用 X 采集")


if __name__ == "__main__":
    asyncio.run(main())
