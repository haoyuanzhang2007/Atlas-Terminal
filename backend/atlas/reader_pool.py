"""Isolated PostgreSQL sessions for bounded HTTP reads from the information desk."""

from contextvars import ContextVar

from psycopg_pool import ConnectionPool

current: ContextVar[ConnectionPool | None] = ContextVar(
    "atlas_reader_pool", default=None
)


def open_readers(options):
    pool = ConnectionPool(
        kwargs={
            **options,
            "application_name": "atlas_info_read",
            "options": "-c default_transaction_read_only=on -c statement_timeout=3000",
        },
        min_size=1,
        max_size=4,
        max_idle=60,
        max_waiting=24,
        timeout=2.5,
        check=ConnectionPool.check_connection,
        open=False,
    )
    pool.open()
    return pool


def read(fallback):
    # Outside a GET request (workers, command-line, tests), preserve the caller's
    # database and lifetime. This helper must never be used for writes.
    pool = current.get()
    return pool.connection() if pool is not None else fallback()
