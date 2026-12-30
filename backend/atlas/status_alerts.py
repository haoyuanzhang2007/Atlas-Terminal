"""Forward changes in the status board to the system forum topic."""

import fcntl
import logging
import os
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from .language import worker_language
from .integrations import DeliveryRejected, FloodWait, ReceiptUnknown, TelegramSender
from .market import now
from .telegram_topics import configured_topics

logger = logging.getLogger(__name__)
STATUS_URL = "http://api:8000/api/v1/status"
_EN_DETAILS = {
    "未取得最新系统检查": "No recent checks",
    "实时服务心跳超时": "Live service heartbeat timed out",
    "行情采集关闭": "Market feed off",
    "等待有效数据": "Waiting for valid data",
    "最近有效数据已入库": "Latest valid data saved",
    "24 小时窗口连续": "No gaps in the last 24 hours",
    "超出更新周期": "Update overdue",
    "等待采集": "Awaiting collection",
    "来源最近一次抓取成功": "Last fetch succeeded",
    "前端入口可达": "Frontend reachable",
    "前端入口不可达": "Frontend unreachable",
    "待处理超过 1000 条": "Over 1,000 messages pending",
    "JetStream 消费正常": "JetStream consumer healthy",
    "JetStream 消费状态不可用": "JetStream consumer status unavailable",
    "缓存可达": "Cache reachable",
    "缓存不可达": "Cache unreachable",
    "工作进程心跳正常": "Worker heartbeat healthy",
    "超过 20 秒未收到心跳": "No heartbeat for over 20 seconds",
    "消息校验失败": "Message validation failed",
    "心跳存储不可用": "Heartbeat storage unavailable",
    "数据库查询成功": "Database query succeeded",
    "数据库不可达": "Database unreachable",
    "数据库不可达，无法核对最近有效值": "Database unreachable. Latest values unavailable.",
    "状态循环运行中": "Status monitor running",
    "订单簿 · 交易所时间及采集时间 20 秒阈值": "Order book \u00b7 20s exchange and collection threshold",
}


def english_detail(reason):
    if match := re.fullmatch(r"数据超出 (\d+) 秒阈值", reason):
        return f"Data older than {match[1]}s"
    if match := re.fullmatch(r"24 小时窗口有 (\d+) 段待补齐", reason):
        return f"Gaps in the last 24 hours · {match[1]}"
    return _EN_DETAILS.get(reason, reason)


LABELS = {
    "degraded": "降级",
    "stale": "数据过期",
    "maintenance": "维护中",
    "down": "中断",
    "unknown": "状态未知",
    "healthy": "已恢复",
}


def open_store(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS incidents(component TEXT PRIMARY KEY, state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS notices(
            id INTEGER PRIMARY KEY, component TEXT NOT NULL, state TEXT NOT NULL,
            at INTEGER NOT NULL, reason TEXT NOT NULL, delivery TEXT DEFAULT 'queued',
            due INTEGER DEFAULT 0, message_id INTEGER
        );
        CREATE INDEX IF NOT EXISTS notice_delivery ON notices(delivery,id);
    """)
    # One sender per volume. A crash after the claim can leave a lost receipt.
    with db:
        db.execute("UPDATE notices SET delivery='unknown' WHERE delivery='sending'")
    return db


def record(db, checks, ts):
    states = {r["component"]: r["state"] for r in checks}
    active = {r["component"]: r["state"] for r in db.execute("SELECT * FROM incidents")}
    # Ephemeral rows disappear on recovery. Their backing probe must have succeeded.
    for key in active.keys() - states.keys():
        if (key.endswith("/validation") and states.get("redis") == "healthy") or (
            key.startswith("Binance/maintenance/")
            and states.get("source/Binance Status") == "healthy"
        ):
            states[key] = "healthy"
    details = {r["component"]: r.get("detail", "") for r in checks}
    with db:
        for key, state in states.items():
            if state == "not_configured":
                if key in active and states.get("postgres") != "down":
                    db.execute("DELETE FROM incidents WHERE component=?", (key,))
                continue
            if state not in LABELS or active.get(key, "healthy") == state:
                continue
            if state == "healthy":
                db.execute("DELETE FROM incidents WHERE component=?", (key,))
            else:
                db.execute("INSERT OR REPLACE INTO incidents VALUES(?,?)", (key, state))
            # Provider exceptions can include URLs and credentials. Only forward the HTTP code.
            reason = details.get(key, "")
            if key.startswith("source/") or key in ("Official", "News", "Calendar"):
                code = re.search(r"\b([45]\d\d)\b", reason)
                reason = "HTTP " + code[1] if code and state != "healthy" else ""
            db.execute(
                "INSERT INTO notices(component,state,at,reason) VALUES(?,?,?,?)",
                (key, state, ts, reason[:240]),
            )
        db.execute(
            "DELETE FROM notices WHERE delivery IN ('accepted','unknown','failed') AND at<?",
            (ts - 30 * 86_400_000,),
        )


def deliver(db, sender, ts):
    # Preserve event order, including Telegram's retry_after across restarts.
    item = db.execute(
        "SELECT * FROM notices WHERE delivery='queued' ORDER BY id LIMIT 1"
    ).fetchone()
    if not item or item["due"] > ts:
        return
    with db:
        db.execute("UPDATE notices SET delivery='sending' WHERE id=?", (item["id"],))
    when = datetime.fromtimestamp(item["at"] / 1000, ZoneInfo("Asia/Shanghai"))
    message = f"服务端 Atlas · {LABELS[item['state']]}\n{item['component']}\n{when:%Y-%m-%d %H:%M:%S} 北京时间"
    if item["reason"]:
        message += "\n" + item["reason"]
    if worker_language() == "en":
        state = {"healthy": "Recovered", "degraded": "Degraded", "stale": "Stale data",
                 "down": "Offline", "maintenance": "Maintenance", "unknown": "Unknown"}[item["state"]]
        component = "Status API" if item["component"] == "状态接口" else item["component"]
        message = f"Atlas server · {state}\n{component}\n{when:%Y-%m-%d %H:%M:%S} UTC+8"
        if item["reason"]:
            message += "\n" + english_detail(item["reason"])
    outcome, due, mid = "accepted", ts, None
    try:
        mid = sender.send_text(message, topic="system")
    except FloodWait as exc:
        outcome, due = "queued", now() + 1000 * min(exc.seconds, 2147483647)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        outcome, due = "queued", now() + 30_000
    except (ReceiptUnknown, httpx.RequestError):
        outcome = "unknown"
    except DeliveryRejected:
        outcome = "failed"
    with db:
        db.execute(
            "UPDATE notices SET delivery=?,due=?,message_id=? WHERE id=?",
            (outcome, due, mid, item["id"]),
        )
    if outcome in ("unknown", "failed"):
        logger.warning("Status notice %s: %s", item["id"], outcome)


def sample(client, db, failures):
    ts = now()
    try:
        snapshot = client.get(STATUS_URL, timeout=3).raise_for_status().json()
        if not snapshot["checks"] or ts - snapshot["at"] > 30_000:
            raise ValueError("status snapshot unavailable")
    except (httpx.HTTPError, KeyError, ValueError):
        failures += 1
        if failures >= 2:
            record(
                db,
                [
                    {
                        "component": "状态接口",
                        "state": "down",
                        "detail": "未取得最新系统检查",
                    }
                ],
                ts,
            )
        return failures
    record(
        db,
        [*snapshot["checks"], {"component": "状态接口", "state": "healthy"}],
        snapshot["at"],
    )
    return 0


def main():
    secrets = Path("/run/secrets")
    chat = (secrets / "telegram_chat").read_text().strip()
    topics = configured_topics(chat, os.environ["ATLAS_TELEGRAM_TOPICS"])
    if "system" not in topics:
        raise ValueError("缺少系统故障话题")
    with Path("/state/status-alerts.lock").open("a") as lock, httpx.Client() as client:
        fcntl.flock(lock, fcntl.LOCK_EX)
        db = open_store("/state/status-alerts.sqlite")
        sender = TelegramSender(
            (secrets / "telegram_token").read_text().strip(),
            chat,
            client,
            topics=topics,
        )
        failures = 0
        while True:
            failures = sample(client, db, failures)
            deliver(db, sender, now())
            time.sleep(2)


if __name__ == "__main__":
    main()
