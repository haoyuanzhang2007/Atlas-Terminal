"""Status transitions survive PostgreSQL outages in a bounded local volume."""

import asyncio
import os
import shutil
import sqlite3
from pathlib import Path

import httpx
import nats
import redis.asyncio as redis

from .capacity import disk_check, usage
from .market import CHANNELS, LIMIT_MS, MINUTE, SYMBOLS, now
from .store import connect

MODE = os.getenv("MARKET_MODE", "idle")
RANK = [
    "not_configured",
    "healthy",
    "maintenance",
    "unknown",
    "stale",
    "degraded",
    "down",
]


def row(component, state, detail, success=None):
    return dict(component=component, state=state, detail=detail, last_success=success)


def worker_heartbeat_valid(heartbeat, release, clock):
    expected = os.getenv("ATLAS_EXPECTED_WORKER_RELEASE") or os.getenv("ATLAS_RELEASE", "local")
    return bool(heartbeat and release == expected.encode() and clock - int(heartbeat) <= 20_000)


def host_resources():
    # Linux fields up to steal include idle and iowait, excluding duplicated guest time.
    with Path("/proc/stat").open() as f:
        ticks = [int(t) for t in f.readline().split()[1:9]]
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, raw = line.split(":", 1)
        if key in ("MemTotal", "MemAvailable"):
            memory[key] = int(raw.split()[0]) * 1024
    return dict(
        host_cpu_ticks=sum(ticks),
        host_cpu_idle_ticks=ticks[3],
        host_cpu_iowait_ticks=ticks[4],
        host_ram_total_bytes=memory["MemTotal"],
        host_ram_available_bytes=memory["MemAvailable"],
    )


SUCCESSORS = {"DeepSeek": "OpenAI", "Codex/X": "OpenAI/X", "OpenAI": "Codex", "OpenAI/X": "Codex · X"}


def retired_services(rows):
    """Close obsolete incident windows without erasing any historical observation."""
    seen = {r["component"] for r in rows}
    for old, new in SUCCESSORS.items():
        if old not in seen and new in seen:
            yield row(old, "not_configured", f"监控已转入 {new}")
    if "source/FRED" not in seen and any(name.startswith("source/FRED/") for name in seen):
        yield row("source/FRED", "not_configured", "已分别监控每个 FRED 指数")


def current_services(checks):
    """Keep retired providers in history. Still report a newer failure or rollback."""
    checks = list(checks)
    seen = {r["component"]: r["at"] for r in checks}
    return [r for r in checks if seen.get(SUCCESSORS.get(r["component"]), -1) <= r["at"]]


def inspect_db(ts, stats=None):
    result = []
    with connect() as db:
        if stats is not None:
            stats.update(
                db.execute("""SELECT count(*) AS postgres_connections,
                count(*) FILTER (WHERE state='active' AND query_start<clock_timestamp()-interval '1 second') AS postgres_slow_active
                FROM pg_stat_activity WHERE datname=current_database() AND backend_type='client backend'""").fetchone()
            )
            stats.update(
                db.execute("""SELECT (SELECT count(*) FROM deliveries WHERE state='sent' OR state='previewed') AS previews_completed,
                 count(*) FILTER (WHERE state='accepted' AND message_id IS NOT NULL) AS telegram_accepted,
                 count(*) FILTER (WHERE state='failed') AS telegram_failed,
                 count(*) FILTER (WHERE state='unknown') AS telegram_unknown FROM telegram_queue""").fetchone()
            )
        channel_index = {s: {} for s in SYMBOLS}
        for r in db.execute("SELECT symbol,name,ts FROM channels WHERE symbol=ANY(%s)", (list(SYMBOLS),)):
            channel_index[r["symbol"]][r["name"]] = r
        end = ts // MINUTE * MINUTE - 2 * MINUTE
        gap_counts = {}
        if MODE != "idle":
            # Add one virtual close before the window. Count breaks and a missing tail.
            gap_counts = {r["symbol"]: r["gaps"] for r in db.execute(
                """WITH observed AS (
                    SELECT symbol, ts, lag(ts,1,%s::bigint) OVER (PARTITION BY symbol ORDER BY ts) AS prev
                    FROM candles WHERE closed AND symbol=ANY(%s) AND ts BETWEEN %s AND %s
                ) SELECT symbol,count(*) FILTER (WHERE ts-prev>60000) +
                    (max(ts)<%s)::int AS gaps FROM observed GROUP BY symbol""",
                (end-1439*MINUTE, list(SYMBOLS), end-1438*MINUTE, end, end)
            )}
        for symbol in SYMBOLS:
            channels = channel_index[symbol]
            for name in ("instruments", *CHANNELS):
                data = channels.get(name)
                key = symbol + "/" + name
                if MODE == "idle":
                    result.append(row(key, "not_configured", "行情采集关闭"))
                elif not data:
                    result.append(row(key, "unknown", "等待有效数据"))
                else:
                    age = ts - data["ts"]
                    limit = LIMIT_MS.get(name)
                    stale = limit and age > limit
                    result.append(
                        row(
                            key,
                            "stale" if stale else "healthy",
                            f"数据超出 {limit // 1000} 秒阈值"
                            if stale
                            else "最近有效数据已入库",
                            data["ts"],
                        )
                    )
            if MODE != "idle" and "candle1m" in channels:
                gaps = gap_counts.get(symbol, 1)
                result.append(
                    row(
                        symbol + "/history",
                        "stale" if gaps else "healthy",
                        f"24 小时窗口有 {gaps} 段待补齐"
                        if gaps
                        else "24 小时窗口连续",
                    )
                )
        if MODE == "binance":
            from .macro import CATALOG, FEEDS, FRED_JOBS

            from .subscriptions import FEEDS as subscription_names
            provider_names = {
                subscription_names[r["provider"]]
                for r in db.execute("SELECT provider FROM news_subscriptions")
            }
            runs = {r["name"]: r for r in db.execute("SELECT * FROM provider_runs")}
            provider_names.update(set(runs) & {v["provider"] for v in CATALOG.values()})
            # Each market can update independently. An older combined run remains
            # visible until the first per-series collector has started.
            if any(name in runs for name in FRED_JOBS):
                provider_names.discard("FRED")
                provider_names.update(FRED_JOBS)
            providers = {}
            if "Jin10" in runs or "Jin10/news" in runs:
                providers.update({"Jin10": "金十快讯", "Jin10/news": "金十资讯"})
            if "BlockBeats" in runs:
                providers["BlockBeats"] = "律动 BlockBeats"
            if "EquationNews" in runs:
                providers["EquationNews"] = "方程式新闻"
            if "Moves" in runs:
                providers["Moves"] = "市场异动与快报"
            if providers:
                news_sources = []
                for name, label in providers.items():
                    run = runs.get(name)
                    state = (
                        "unknown"
                        if not run
                        else "degraded"
                        if run["error"]
                        else "stale"
                        if ts > run["next_run"] + 180000
                        else "healthy"
                    )
                    news_sources.append(
                        row(
                            "source/" + name,
                            state,
                            (run["error"] if run else None) or label,
                            run["success"] if run else None,
                        )
                    )
                result.extend(news_sources)
                worst = max(news_sources, key=lambda item: RANK.index(item["state"]))
                result.append(
                    row("News", worst["state"], worst["detail"], worst["last_success"])
                )
            for health in current_services(db.execute("SELECT * FROM x_service_health")):
                limit = 420_000 if health["component"] == "X" else 100_000
                stale = health["state"] != "not_configured" and ts - health["at"] > limit
                result.append(
                    row(
                        health["component"],
                        "stale" if stale else health["state"],
                        (
                            "X HTTP 429"
                            if health["component"]=="X" and health["state"]=="degraded" and health["detail"]=="X HTTP 429"
                            else "实时服务心跳超时" if stale else health["detail"]
                        ),
                        health["last_success"],
                    )
                )
            for k in sorted(provider_names):
                r = runs.get(k)
                state = (
                    "unknown"
                    if not r
                    else "degraded"
                    if r["error"] is not None
                    else "stale"
                    if ts > r["next_run"] + 180000
                    else "healthy"
                )
                result.append(
                    row(
                        "source/" + k,
                        state,
                        "等待采集"
                        if not r
                        else r["error"]
                        or (
                            "超出更新周期"
                            if state == "stale"
                            else "来源最近一次抓取成功"
                        ),
                        r["success"] if r else None,
                    )
                )
            for group, names in [
                ("Official", FEEDS),
                ("Calendar", ["Treasury Auctions"]),
            ]:
                components = [
                    r
                    for r in result
                    if r["component"] in {"source/" + k for k in names}
                ]
                result.append(
                    row(
                        group,
                        max(
                            (r["state"] for r in components),
                            key=RANK.index,
                            default="not_configured",
                        ),
                        "公开宏观来源",
                    )
                )
            for m in db.execute(
                "SELECT * FROM maintenance_windows WHERE begins<=%s AND (ends IS NULL OR ends>=%s)",
                (ts, ts),
            ):
                result.append(
                    row("Binance/maintenance/" + m["id"], "maintenance", m["title"])
                )
            depths = {r["symbol"]: r for r in db.execute(
                "SELECT symbol, received, (book->>'ts')::bigint AS exchange_at FROM market_depth WHERE symbol=ANY(%s)",
                (list(SYMBOLS),),
            )}
            for s in SYMBOLS:
                r = depths.get(s)
                result.append(
                    row(
                        s + "/depth",
                        "healthy"
                        if r
                        and r["exchange_at"]
                        and ts - min(r["received"], r["exchange_at"]) < 20000
                        else "stale",
                        "订单簿 · 交易所时间及采集时间 20 秒阈值",
                        min(r["received"], r["exchange_at"])
                        if r and r["exchange_at"]
                        else None,
                    )
                )
    return result


class Monitor:
    def __init__(self):
        self.stats = {}
        self.rows = []
        self.previous_host = None
        self.resources = None
        self.at = 0
        self.mode = MODE
        self.previous = {}
        self.candidates = {}
        self.last_cleanup = 0
        self.last_ok = {}
        self.pending = sqlite3.connect(
            "/state/status-buffer.sqlite", check_same_thread=False
        )
        self.pending.execute(
            "CREATE TABLE IF NOT EXISTS pending(component,state,detail,at INTEGER,PRIMARY KEY(component,at))"
        )
        self.gap_start = now()
        self.nc = None

    def queue_changes(self, rows, ts):
        if self.gap_start:
            self.pending.execute(
                "INSERT OR IGNORE INTO pending VALUES (?,?,?,?)",
                (
                    "observer",
                    "unknown",
                    "观察器启动，此前离线区间的状态未知",
                    self.gap_start,
                ),
            )
            self.gap_start = None
        for r in rows:
            k = r["component"]
            signature = (r["state"], r["detail"])
            if self.previous.get(k) != signature:
                self.pending.execute(
                    "INSERT OR IGNORE INTO pending VALUES (?,?,?,?)",
                    (k, *signature, ts),
                )
                self.previous[k] = signature
        self.pending.execute(
            "DELETE FROM pending WHERE rowid IN (SELECT rowid FROM pending ORDER BY at DESC LIMIT -1 OFFSET 10000)"
        )
        self.pending.commit()

    def flush(self):
        records = self.pending.execute(
            "SELECT * FROM pending ORDER BY at LIMIT 10000"
        ).fetchall()
        if now() - self.last_cleanup > 3600000:
            with connect() as db:
                db.execute(
                    "DELETE FROM status_events WHERE at<%s", (now() - 30 * 86400000,)
                )
            self.last_cleanup = now()
        if not records:
            return
        with connect() as db, db.cursor() as cur:
            cur.executemany(
                "INSERT INTO status_events(component,state,detail,at) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                records,
            )
        self.pending.executemany(
            "DELETE FROM pending WHERE component=? AND at=?",
            [(r[0], r[3]) for r in records],
        )
        self.pending.commit()

    async def sample(self, cache, client):
        ts = now()
        rows = [row("api", "healthy", "状态循环运行中")]
        disk = shutil.disk_usage("/state")
        free_bytes = disk.free
        try:
            current = host_resources()
            resources = usage(current, self.previous_host, disk)
            self.previous_host = current
            self.stats.update(current)
        except (OSError, KeyError, ValueError, IndexError):
            resources = self.previous_host = None
        free = free_bytes / 1e9
        rows.append(row("disk", *disk_check(free_bytes)))
        try:
            response = await client.get("http://frontend/ping")
            response.raise_for_status()
            rows.append(row("web", "healthy", "前端入口可达"))
        except httpx.HTTPError:
            rows.append(row("web", "down", "前端入口不可达"))
        try:
            if self.nc is None or self.nc.is_closed:
                self.nc = await asyncio.wait_for(
                    nats.connect(
                        "nats://nats:4222", connect_timeout=1, max_reconnect_attempts=1
                    ),
                    3,
                )
            info = await self.nc.jetstream(timeout=2).consumer_info(
                "ATLAS_RAW", "atlas_storage_v1"
            )
            pending = info.num_pending + info.num_ack_pending
            rows.append(
                row(
                    "nats",
                    "degraded" if pending > 1000 else "healthy",
                    "待处理超过 1000 条" if pending > 1000 else "JetStream 消费正常",
                )
            )
            self.backlog = pending
            stream = await self.nc.jetstream(timeout=2).stream_info("ATLAS_RAW")
            self.stats["jetstream_bytes"] = stream.state.bytes
        except Exception:
            self.backlog = None
            rows.append(row("nats", "down", "JetStream 消费状态不可用"))
        try:
            hb, release = await cache.mget("worker", "worker_release")
            if not worker_heartbeat_valid(hb, release, ts):
                hb = None
            self.stats["host_load1"] = os.getloadavg()[0]
            info = await cache.info("memory")
            self.stats["redis_evictions_total"] = (await cache.info("stats"))[
                "evicted_keys"
            ]
            self.stats["redis_used_bytes"] = info["used_memory"]
            self.stats["worker_frames_written"] = int(
                await cache.get("frames_written") or 0
            )
            self.stats["worker_frames_invalid"] = int(
                await cache.get("frames_invalid") or 0
            )
            for key, value in (await cache.hgetall("market_observations")).items():
                self.stats["market_worker_" + key.decode()] = float(value)
            for p, value in (await cache.hgetall("worker_timings")).items():
                self.stats["storage_batch_ms_p" + p.decode()] = float(value)
            reconnects = await cache.mget(["reconnect:" + s for s in SYMBOLS])
            for sym, count in zip(SYMBOLS, reconnects):
                self.stats["reconnects_" + sym.removesuffix("USDT").lower()] = int(
                    count or 0
                )
            rows += [
                row("redis", "healthy", "缓存可达"),
                row(
                    "market-worker",
                    "healthy" if hb else "down",
                    "工作进程心跳正常" if hb else "超过 20 秒未收到心跳",
                    int(hb) if hb else None,
                ),
            ]
            invalid_counts = await cache.mget(["invalid:" + s for s in SYMBOLS])
            for symbol, invalid in zip(SYMBOLS, invalid_counts):
                if invalid:
                    rows.append(row(symbol + "/validation", "degraded", "消息校验失败"))
        except Exception:
            rows += [
                row("redis", "down", "缓存不可达"),
                row("market-worker", "unknown", "心跳存储不可用"),
            ]
        try:
            db_stats = {}
            rows.extend(await asyncio.to_thread(inspect_db, ts, db_stats))
            self.stats.update(db_stats)
            rows.append(row("postgres", "healthy", "数据库查询成功"))
        except Exception:
            rows.append(row("postgres", "down", "数据库不可达"))
            for symbol in SYMBOLS:
                for channel in ("instruments", *CHANNELS, "history"):
                    rows.append(
                        row(
                            symbol + "/" + channel,
                            "unknown",
                            "数据库不可达，无法核对最近有效值",
                        )
                    )
        observed = {r["component"] for r in rows}
        rows.extend(
            row(k, "not_configured", "未接入")
            for k in (
                ("News", "X")
                if MODE == "binance"
                else ("News", "Calendar", "Official", "X")
            )
            if k not in observed
        )
        if "Telegram" not in observed:
            rows.append(row("Telegram", "not_configured", "仅本地预览"))
        for r in rows:
            k = r["component"]
            if r["state"] == "healthy":
                self.last_ok[k] = r["last_success"] or ts
            if not r["last_success"]:
                r["last_success"] = self.last_ok.get(k)
        old = {r["component"]: r for r in self.rows}
        for i, r in enumerate(rows):
            k = r["component"]
            if k in old and r["state"] != old[k]["state"]:
                if self.candidates.get(k) != r["state"]:
                    self.candidates[k] = r["state"]
                    rows[i] = old[k]
                    continue
            self.candidates.pop(k, None)
        self.queue_changes([*rows, *retired_services(rows)], ts)
        self.rows, self.at, self.disk_free, self.resources = rows, ts, free, resources
        try:
            await asyncio.to_thread(self.flush)
        except Exception:
            pass  # The committed spool is retried after recovery.

    def snapshot(self):
        state = max((r["state"] for r in self.rows), key=RANK.index, default="unknown")
        required = {"api", "web", "postgres", "redis", "nats", "market-worker"}
        if state == "down" and not any(
            r["state"] == "down" and r["component"] in required for r in self.rows
        ):
            state = "degraded"
        if now() - self.at > 30_000:
            state = "unknown"
        return dict(
            state=state,
            at=self.at,
            checks=self.rows,
            mode=MODE,
            disk_free_gb=getattr(self, "disk_free", None),
            resources=self.resources if now() - self.at <= 30_000 else None,
            backlog=getattr(self, "backlog", None),
        )

    async def run(self):
        async with (
            redis.from_url(
                "redis://redis", socket_timeout=2, socket_connect_timeout=2
            ) as cache,
            httpx.AsyncClient(timeout=2) as client,
        ):
            try:
                while True:
                    await self.sample(cache, client)
                    await asyncio.sleep(5)
            finally:
                if self.nc and not self.nc.is_closed:
                    await self.nc.close()
                self.pending.close()
