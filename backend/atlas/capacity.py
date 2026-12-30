"""Disk thresholds use decimal bytes on the shared Docker volume filesystem."""

import asyncio
import shutil

RESERVE = 30_000_000_000
CRITICAL = 20_000_000_000
BACKFILL_BYTES = (
    4_000_000  # Per symbol and 24h repair pass, serialized JetStream frames.
)


def available():
    return shutil.disk_usage("/state").free


async def wait_for_space():
    while available() < RESERVE:
        await asyncio.sleep(30)


def disk_check(free):
    if free < CRITICAL:
        return "down", "磁盘余量低于 20 GB，公开采集已暂停"
    if free < RESERVE:
        return "degraded", "磁盘预留不足 30 GB，公开采集已暂停"
    return "healthy", "磁盘余量至少 30 GB"


def usage(current, previous, disk):
    cpu = None
    if previous:
        total = current["host_cpu_ticks"] - previous["host_cpu_ticks"]
        idle = sum(
            current[key] - previous[key]
            for key in ("host_cpu_idle_ticks", "host_cpu_iowait_ticks")
        )
        if total > 0 and 0 <= idle <= total:
            cpu = round(100 * (total - idle) / total, 2)
    ram = current["host_ram_total_bytes"]
    return dict(
        cpu_percent=cpu,
        ram_used_bytes=ram - current["host_ram_available_bytes"],
        ram_total_bytes=ram,
        disk_used_bytes=disk.used,
        disk_total_bytes=disk.total,
    )
