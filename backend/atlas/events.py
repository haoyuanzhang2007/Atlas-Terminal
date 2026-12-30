"""Source contracts; the fixture implementation never contacts a provider."""

from dataclasses import dataclass
from typing import Protocol

from .market import PRIMARY_SYMBOL, SECONDARY_SYMBOL, SYMBOLS

SOURCES = ("News", "Calendar", "Official", "X")


@dataclass(frozen=True)
class Batch:
    records: list[dict]
    cursor: str


class Provider(Protocol):
    async def fetch_latest(self, cursor: str | None) -> Batch: ...


class FixtureProvider:
    def __init__(self, source, published):
        self.source = source
        self.published = published

    async def fetch_latest(self, cursor):
        titles = dict(
            News="基准 永续成交量观察",
            Calendar="宏观数据日历样例",
            Official="合约规格更新样例",
            X="对照 永续观察笔记",
        )
        version = str(self.published)
        records = (
            []
            if cursor == version
            else [
                dict(
                    id="fixture-" + self.source,
                    title=titles[self.source],
                    published=self.published,
                    received=self.published + 400,
                    symbol=SECONDARY_SYMBOL
                    if self.source in ("Official", "X")
                    else PRIMARY_SYMBOL,
                    url=None,
                    author="样例账号" if self.source == "X" else None,
                )
            ]
        )
        return Batch(records, version)


def import_batch(db, source, batch, cursor_key=None):
    if source not in SOURCES:
        raise ValueError("unknown provider")
    with db.transaction():
        for item in batch.records:
            if (
                item["symbol"] not in SYMBOLS
                or not item["id"]
                or not item["title"].strip()
            ):
                raise ValueError("invalid event")
            fields = [
                item[k]
                for k in (
                    "id",
                    "title",
                    "symbol",
                    "published",
                    "received",
                    "url",
                    "author",
                )
            ]
            db.execute(
                """INSERT INTO event_items(source,external_id,title,symbol,published,received,url,author) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(source,external_id) DO UPDATE SET title=excluded.title, symbol=excluded.symbol,
                published=excluded.published,received=excluded.received,url=excluded.url,author=excluded.author
                WHERE excluded.received>=event_items.received""",
                (source, *fields),
            )
        db.execute(
            """INSERT INTO source_cursors VALUES(%s,%s) ON CONFLICT(source)
            DO UPDATE SET cursor_value=excluded.cursor_value""",
            (cursor_key or source, batch.cursor),
        )
