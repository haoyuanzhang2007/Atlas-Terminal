"""Instrument the existing first-page reads. No source calls or content retention here."""

from .market import now

DAY = 86_400_000


class HeadClock:
    """Private to one feed/thread. History is bounded to one successful page."""

    def __init__(self):
        self.previous = None
        self.current = None
        self.pending = []

    def reset(self):
        # A failed attempt, restart or a different feed breaks the comparison.
        self.previous = self.current = None
        self.pending.clear()

    def begin(self):
        self.current = None
        self.unchanged = False
        self.started = now()

    def finish(self, *, unchanged=False):
        self.unchanged = unchanged
        self.finished = now()

    def page(self, rows):
        if self.finished < self.started:
            self.reset()
            return
        if self.unchanged and not self.previous:
            self.reset()
            return
        ids = self.previous[1] if self.unchanged else {row[0] for row in rows}
        self.current = (self.started, self.finished, ids)

    def committed(self, inserted, received):
        self.pending.clear()
        if self.current is None:
            return
        started, finished, ids = self.current
        if finished <= received:
            for key in inserted:
                if key not in ids:
                    continue
                previous = None
                if self.previous is not None:
                    old_end, old_ids = self.previous
                    if old_end <= started and key not in old_ids:
                        previous = old_end
                self.pending.append((key, received, started, finished, previous))
        self.previous = (finished, ids)
        self.current = None

    def store(self, db, timestamp):
        rows, self.pending = self.pending, []
        if not rows:
            return
        # Share the health report connection after the checkpoint has committed.
        # Never delay publication for timing data, or replay a previous observation.
        with db.cursor() as cur:
            cur.executemany(
                """INSERT INTO news_fetch_clock(post_id,received,opened,finished,prior)
                VALUES (%s,%s,%s,%s,%s) ON CONFLICT(post_id) DO NOTHING""",
                rows,
            )
        db.execute(
            "DELETE FROM news_fetch_clock WHERE received<%s", (timestamp - 2 * DAY,)
        )
