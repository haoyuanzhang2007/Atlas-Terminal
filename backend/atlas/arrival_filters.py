"""Exact receipt-window filters shared by archive queries and the timing desk."""

from typing import Literal

from fastapi import HTTPException

Provider = Literal[
    "X",
    "Jin10",
    "Jin10/news",
    "BlockBeats",
    "Moves",
    "EquationNews",
    "Federal Reserve",
    "ECB Press",
    "Treasury Auctions",
    "other",
]
Lag = Literal["all", "under10", "10to60", "1to5", "late"]

# Match wire_timing.provider, including the more specific Jin10 prefix.
# Keys and clauses are compile-time constants. No raw request text enters SQL.
rules = {
    "X": ("X", "TRUE"),
    "Jin10": (
        "News",
        "starts_with(e.external_id,'jin10:') AND NOT starts_with(e.external_id,'jin10:news:')",
    ),
    "Jin10/news": ("News", "starts_with(e.external_id,'jin10:news:')"),
    "BlockBeats": ("News", "starts_with(e.external_id,'blockbeats:')"),
    "Moves": ("News", "starts_with(e.external_id,'move:')"),
    "EquationNews": ("News", "starts_with(e.external_id,'equationnews:')"),
    "Federal Reserve": ("Official", "e.author='Federal Reserve'"),
    "ECB Press": ("Official", "e.author='ECB Press'"),
    "Treasury Auctions": ("Calendar", "e.author='TreasuryDirect'"),
}

ranges = {
    "under10": (0, 10000),
    "10to60": (10000, 60000),
    "1to5": (60000, 300000),
    "late": (300000, None),
}


def where(options):
    clauses = []
    if options.feed == "other":
        known = " OR ".join(
            f"(e.source='{source}' AND {expr})" for source, expr in rules.values()
        )
        clauses.append(f"({known}) IS NOT TRUE")
    elif options.feed:
        source, predicate = rules[options.feed]
        if options.source and options.source != source:
            raise HTTPException(422, "指定来源不属于所选渠道")
        clauses.append(f"(e.source='{source}' AND {predicate})")
    if options.lag != "all":
        # Ignore scheduled data and broken clocks exactly as the report does.
        low, high = ranges[options.lag]
        # Guard the subtraction itself. SQL may reorder WHERE predicates.
        lag = "(CASE WHEN e.published>0 AND e.published<=e.received THEN e.received-e.published END)"
        clauses.extend(
            [
                "e.source<>'Calendar'",
                "e.scheduled IS NULL",
                f"{lag}>={low}",
            ]
        )
        if high is not None:
            clauses.append(f"{lag}<{high}")
    return clauses
