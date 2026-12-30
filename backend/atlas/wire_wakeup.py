"""Low-latency hints only. Claims and delivery permissions always come from SQL."""

import logging
import threading
from contextlib import closing

import psycopg

from .store import connect

LOG = logging.getLogger(__name__)


def signal(targets):
    for event in targets:
        event.set()


def listen(targets, stop):
    # LISTEN is connection-local. Do not use the claim transaction or keep it open.
    while not stop.is_set():
        try:
            with connect() as db:
                db.autocommit = True
                db.execute("LISTEN atlas_wire")
                # Check the durable queues after LISTEN commits. This also covers
                # transactions committed while the listener was disconnected.
                signal(targets)
                while not stop.is_set():
                    with closing(db.notifies(timeout=10)) as stream:
                        for _ in stream:
                            signal(targets)
                            if stop.is_set():
                                return
        except (OSError, psycopg.Error) as exc:
            LOG.warning("Event wakeup reconnecting: %s", type(exc).__name__)
            stop.wait(3)


def subscribe(*targets):
    stop = threading.Event()
    thread = threading.Thread(
        name="wire-wakeup", target=listen, args=(targets, stop), daemon=True
    )
    thread.start()
    return stop
