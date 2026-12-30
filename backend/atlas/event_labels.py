"""Memoize public classification only for rows with no possible page peers.

Attribution still owns grouping and importance. A peer's appearance on a page
must change the displayed reports even if the earlier row has not changed.
"""

from collections import Counter, OrderedDict
from hashlib import sha256
from threading import Lock

from . import attribution

CAPACITY = 4096
FIELDS = (
    "entity_labels",
    "entities",
    "related_instruments",
    "event_type",
    "topic_label",
    "importance",
    "importance_reasons",
    "category",
    "topic_evidence",
)
cache = OrderedDict()
lock = Lock()


def fingerprint(parts):
    return sha256(repr(parts).encode()).digest()


def identity(e, registry):
    # Review prose, quotes, photos and personal state are never cached.
    links = tuple(e["ai"]["links"]) if e.get("ai") else None
    return fingerprint(
        (
            registry,
            e["source"],
            e["id"],
            e["title"],
            e["symbol"],
            e.get("author"),
            e.get("entities"),
            links,
        )
    )


def family(e):
    """A necessary, deliberately non-sufficient condition for match_kind.

    An equal normalized headline or an equal full claim has the same
    undecorated text. Never combine two X authors. Leave numbers, word order,
    clocks, IDs, URLs and final matching to the canonical matcher.
    """
    if e["source"] == "X":
        return None
    title = attribution.normalized(e["title"])
    return fingerprint((e["symbol"], attribution.DECORATION.sub("", title)))


def annotate(events, catalog):
    if not events:
        return
    registry = fingerprint(
        [(r["id"], r["name"], r["aliases"], r["instruments"]) for r in catalog]
    )
    keys = [identity(e, registry) for e in events]
    found = {}
    with lock:
        for key in keys:
            if key in cache:
                found[key] = cache[key]
                cache.move_to_end(key)

    tokens = [
        found[k][0] if k in found else family(e)
        for e, k in zip(events, keys, strict=True)
    ]
    seen = Counter(tokens)
    fresh = []
    candidates = []
    for e, k, t in zip(events, keys, tokens, strict=True):
        if t is not None and seen[t] > 1:
            fresh.append(e)
        elif k in found:
            for name, value in found[k][1]:
                e[name] = list(value) if isinstance(value, tuple) else value
            e["group_id"] = e["source"] + "/" + e["id"]
            e["reports"] = []
        else:
            fresh.append(e)
            candidates.append((e, k, t))
    if fresh:
        attribution.annotate(fresh, catalog)
    if candidates:
        # No cached raw inputs, matched headlines, mutable lists or AI verdicts.
        additions = {}
        for e, k, t in candidates:
            if e["reports"]:
                continue
            labels = tuple(
                (name, tuple(e[name]) if isinstance(e[name], list) else e[name])
                for name in FIELDS
                if name in e
            )
            additions[k] = t, labels
        with lock:
            cache.update(additions)
            while len(cache) > CAPACITY:
                cache.popitem(last=False)
