"""Minute-resolution event studies on contiguous, completed exchange candles."""

from math import log, sqrt
from statistics import fmean, median

from .news_topics import headline_topic

MINUTE = 60_000
HORIZONS = (1, 5, 15, 60, 240, 1440)


def event_class(event):
    if event["source"]=="News":
        return event.get("category") or headline_topic(event["title"])[1]
    title = event["title"].casefold()
    if event["source"] == "Calendar" and event.get("author") == "TreasuryDirect":
        return "国债拍卖"
    if event["source"] == "X":
        for topic, terms in (
            ("财报与指引", ("earnings", "revenue", "财报", "业绩指引", "营收")),
            ("政策利率", ("fomc", "利率决议", "降息", "加息")),
            ("通胀数据", ("cpi", "pce", "通胀")),
            ("就业数据", ("nonfarm", "非农", "失业率")),
            ("贸易政策", ("关税", "tariff", "出口管制")),
            ("安全事件", ("hack", "exploit", "被盗", "攻击")),
        ):
            if any(word in title for word in terms):
                return topic
        return "社交动态"
    if "minutes of" in title or title.startswith("meeting of "):
        return "会议纪要"
    if "monetary policy decisions" in title or "fomc statement" in title:
        return "货币政策决定"
    if "speech" in title or "interview" in title or "hearing" in title:
        return "讲话与访谈"
    if "survey" in title:
        return "调查数据"
    return {"Official": "其他官方公告", "News": "新闻", "Calendar": "经济日程"}.get(
        event["source"], "其他"
    )


def effective_time(event):
    return event.get("scheduled") or event["published"]


def window(prices, start, minutes, asof):
    end = start + minutes * MINUTE
    if end > asof:
        return {"state": "pending"}
    points = [prices.get(t) for t in range(start - MINUTE, end, MINUTE)]
    if any(p is None or p <= 0 for p in points):
        return {"state": "missing"}
    changes = [log(b / a) for a, b in zip(points, points[1:])]
    return {
        "state": "complete",
        "change": 100 * (points[-1] / points[0] - 1),
        "volatility": 100 * sqrt(sum(v * v for v in changes)),
    }


def percentile(seq, p):
    pos = (len(seq) - 1) * p
    idx = int(pos)
    return seq[idx] + (seq[min(idx + 1, len(seq) - 1)] - seq[idx]) * (pos - idx)


def summarize(prices, at, asof, peers):
    start = at // MINUTE * MINUTE
    result = []
    for h in HORIZONS:
        before = window(prices, start - h * MINUTE, h, asof)
        after = window(prices, start, h, asof) if at <= asof else {"state": "pending"}
        values = sorted(
            r["change"]
            for t, history in peers
            if (r := window(history, t // MINUTE * MINUTE, h, min(asof, start)))[
                "state"
            ]
            == "complete"
        )
        dist = {"n": len(values)}
        if values:
            dist.update(
                mean=fmean(values),
                median=median(values),
                q1=percentile(values, 0.25),
                q3=percentile(values, 0.75),
            )
        if len(values) >= 5 and after["state"] == "complete":
            # Midrank handles ties; this is a descriptive percentile, not a forecast.
            change = after["change"]
            dist["percentile"] = round(
                100 * (sum(v < change for v in values) + 0.5 * values.count(change)) / len(values)
            )
            dist["excess"] = change - dist["median"]
        result.append(dict(minutes=h, before=before, after=after, history=dist))
    recent = window(prices, start - 15 * MINUTE, 15, asof)
    prior = window(prices, start - 75 * MINUTE, 60, asof)
    ratio = None
    if recent["state"] == prior["state"] == "complete" and prior["volatility"] > 0:
        ratio = 2 * recent["volatility"] / prior["volatility"]
    return dict(windows=result, prior_count=len(peers), regime_ratio=ratio)
