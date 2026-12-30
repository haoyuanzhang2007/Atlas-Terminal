"""Single-flight, memory-only Codex model picker. Never caches an answer or a session."""

import asyncio
import logging
import os
import time
from pathlib import Path

from fastapi import HTTPException

CLI = Path(os.environ.get("ATLAS_CLI", "/opt/atlas-cli/bin/codex"))
REFRESH = 90
HARD_LIMIT = 12 * 3600
RETRY = 6
LOG = logging.getLogger(__name__)


def identity():
    """Detect replacement without opening files or keeping authentication data."""
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    try:
        stats = (CLI.stat(), (home / "auth.json").stat())
    except OSError:
        return None
    return tuple((s.st_dev, s.st_ino, s.st_mtime_ns, s.st_ctime_ns) for s in stats)


class Directory:
    def __init__(self, discover, marker=identity, clock=time.monotonic):
        self.discover = discover
        self.marker = marker
        self.clock = clock
        self._owner = None
        self._list = None
        self._at = 0
        self._job = None
        self._ready = asyncio.Event()
        self._error = None
        self._retry = 0
        self._closing = False

    def _sync(self):
        key = self.marker()
        if key != self._owner:
            self._owner = key
            self._list = None
            self._error = None
            self._retry = 0
        return key

    def _start(self, key):
        if self._closing or self._job is not None or self.clock() < self._retry:
            return
        self._ready = asyncio.Event()
        self._job = asyncio.create_task(self._refresh(key, self._ready))

    def warm(self):
        if (key := self._sync()) is not None:
            self._start(key)

    def _failed(self, key, status):
        if self._sync() != key:
            return
        # No stale catalog after a failed login or an unsuccessful refresh.
        self._list = None
        self._error = status
        self._retry = self.clock() + RETRY

    async def _refresh(self, key, ready):
        try:
            async with self.discover() as models:
                if self._sync() != key:
                    return
                if not models:
                    raise HTTPException(503, "套餐当前没有可用模型")
                self._list = models
                self._at = self.clock()
                self._error = None
                self._retry = 0
                # Discovery creates no conversation. Respond before the CLI has
                # finished flushing its own logs, while still reaping it here.
                ready.set()
        except HTTPException as exc:
            self._failed(key, exc.status_code)
        except (
            OSError,
            EOFError,
            ValueError,
            TypeError,
            KeyError,
            RuntimeError,
            AttributeError,
        ) as exc:
            self._failed(key, 502)
            LOG.warning("Model directory unavailable: %s", type(exc).__name__)
        finally:
            ready.set()
            self._job = None

    async def read(self):
        try:
            async with asyncio.timeout(14):
                for _ in range(4):
                    if self._closing:
                        raise HTTPException(503, "模型目录服务正在停止")
                    key = self._sync()
                    if key is None:
                        # A different supported credential store has no file
                        # generation that can safely scope a shared cache.
                        async with self.discover() as models:
                            if self._closing or not models or self._sync() is not None:
                                raise HTTPException(503, "请重新核对模型目录")
                            return {"models": models, "refreshing": False}
                    now = self.clock()
                    age = now - self._at
                    if self._list is not None and age < REFRESH:
                        return {"models": self._list, "refreshing": False}
                    if self._error and now < self._retry:
                        raise HTTPException(
                            self._error, "服务端模型目录刷新失败，请稍后重试"
                        )
                    self._start(key)
                    if self._list is not None and age < HARD_LIMIT:
                        return {"models": self._list, "refreshing": True}
                    if self._job is not None and self._ready.is_set():
                        # A credential change during process cleanup must wait for
                        # an entirely new account/read and model/list cycle.
                        await asyncio.shield(self._job)
                    else:
                        await self._ready.wait()
        except TimeoutError:
            raise HTTPException(504, "读取模型目录超时") from None
        raise HTTPException(503, "模型目录已变更，请重新读取")

    async def close(self):
        self._closing = True
        job = self._job
        if job is not None:
            if not self._ready.is_set():
                job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            self._job = None
            self._ready.set()
        self._list = None
