"""Explainable event metadata for the bounded Event Desk feed."""

import re
import unicodedata
from functools import lru_cache
from hashlib import sha256
from urllib.parse import urlsplit

from .market import SYMBOLS
from .news_topics import headline_topic

TOPICS = {
    "MACRO_DATA": (
        "经济数据",
        (
            "cpi",
            "pce",
            "nonfarm",
            "payrolls",
            "consumer price",
            "inflation",
            "unemployment",
            "gdp",
            "pmi",
            "通胀",
            "非农",
            "失业率",
            "经济数据",
        ),
    ),
    "CENTRAL_BANK": (
        "央行政策",
        ("fomc", "monetary policy", "interest rate decision", "利率决议", "货币政策"),
    ),
    "GOVERNMENT_POLICY": (
        "政府政策",
        (
            "treasury auction",
            "国债拍卖",
            "tariff",
            "sanctions",
            "regulation",
            "监管",
            "制裁",
        ),
    ),
    "GEOPOLITICS": ("地缘政治", ("ceasefire", "armed conflict", "停火", "战争")),
    "COMPANY": (
        "公司动态",
        ("earnings", "acquisition", "dividend", "财报", "收购", "业绩指引"),
    ),
    "CRYPTO_PROTOCOL": (
        "协议动态",
        ("hard fork", "protocol upgrade", "token unlock", "协议升级", "代币解锁"),
    ),
    "EXCHANGE": (
        "交易所动态",
        (
            "delisting",
            "contract specification",
            "trading suspension",
            "交易所维护",
            "合约规格",
            "下架",
        ),
    ),
    "MARKET_STRUCTURE": (
        "市场结构",
        ("liquidation", "open interest", "成交量", "清算", "流动性"),
    ),
}
OFFICIAL_ENTITIES = {
    "Federal Reserve": "FED",
    "ECB Press": "ECB",
    "TreasuryDirect": "UST",
}
KEY_RELEASE = (
    "fomc statement",
    "monetary policy decisions",
    "cpi",
    "nonfarm",
    "非农",
    "利率决议",
    "停牌",
)
ID_FOR_SYMBOL = {symbol: symbol.removesuffix("USDT") for symbol in SYMBOLS}
DAY = 86400000
# "link" is a common word in news and social posts. Require financial context,
# a cashtag, a trading pair or an explicit project name.
LINK_TICKER = re.compile(
    r"(?<![A-Za-z0-9_])(?:[$＄](?i:link)(?![A-Za-z0-9_])|"
    r"(?i:link[-/ ]?usdt?)(?![A-Za-z0-9_])|"
    r"LINK\s*(?:[+\-$]?\d|涨|跌|上涨|下跌|突破|回落|价格|合约|代币|解锁|"
    r"(?i:rallies|jumps|drops|falls|surges|token|price)\b))"
)
TICKER = re.compile(r"(?<![A-Za-z0-9_])[A-Z][A-Z0-9]{1,15}(?![A-Za-z0-9_])")


def normalized(s):
    return " ".join(
        re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", s or "").casefold())
    )


@lru_cache(maxsize=384)
def _patterns(aliases):
    """Only stable catalog terms enter this cache. Never store article text."""
    return tuple(
        (alias, True) if re.search(r"[\u3400-\u9fff]", alias) else (f" {alias} ", False)
        for alias in map(normalized, aliases)
    )


def mentions(title, aliases):
    return _contains(title, f" {title} ", _patterns(tuple(aliases)))


def _contains(title, delimited, patterns):
    for term, chinese in patterns:
        if term in (title if chinese else delimited):
            return True
    return False


def origin_url(raw):
    if not raw:
        return None
    try:
        u = urlsplit(raw)
        host = u.hostname
    except ValueError:
        return None
    if (
        u.scheme not in ("https", "http")
        or not host
        or not (u.path.strip("/") or u.query)
    ):
        return None
    # Query strings can identify articles; retain them when comparing origins.
    return (u.netloc.lower(), u.path.rstrip("/"), u.query)


NUMBER = re.compile(
    r"(?:[+−-]\s*)?[$£€¥]?\d+(?:,\d{3})*(?:\.\d+)?"
    r"(?:\s*(?:%|‰|个百分点|个?基点|万亿|亿|万|千|百万|十亿|"
    r"bps?\b|percent\b|(?:hundred|thousand|million|billion|trillion)\b))?"
)


def quantities(raw):
    # Normalized titles discard the sign and unit of a surprise or return.
    text = unicodedata.normalize("NFKC", raw).casefold().replace("−", "-")
    return tuple(re.sub(r"\s+", "", part) for part in NUMBER.findall(text))


DECORATION = re.compile(
    r"^(?:快讯|简讯|消息|最新消息|breaking(?: news)?|flash)\s+|\s+(?:today|报道)$"
)


def claim(raw, title):
    text = unicodedata.normalize("NFKC", raw)
    return (
        quantities(text),
        tuple(re.findall(r"[<>≈≤≥≠?↑↓]", text)),
        DECORATION.sub("", title),
    )


def match_kind(a, b):
    # Two traders may quote exactly the same headline and take opposite sides.
    if "X" in (a["source"], b["source"]):
        return None
    if a["symbol"] != b["symbol"] or abs(a["published"] - b["published"]) > DAY:
        return None
    if a.get("scheduled") != b.get("scheduled"):
        return None
    if "Calendar" in (a["source"], b["source"]) and a["_hash"] != b["_hash"]:
        return None
    if a["_claim"][:2] != b["_claim"][:2]:
        return None
    same_url = a["_url"] and a["_url"] == b["_url"]
    if a["_hash"] == b["_hash"] and len(a["_title"]) >= 6:
        return "同一原文" if same_url else "标题相同"
    # Require long titles, the same named entities and identical numbers.
    if (
        len(a["_tokens"]) < 6
        or len(b["_tokens"]) < 6
        or not a["_named"]
        or a["_named"] != b["_named"]
    ):
        return None
    if len(a["_tokens"] & b["_tokens"]) / len(a["_tokens"] | b["_tokens"]) < 0.78:
        return None
    # A high word overlap cannot distinguish swapped actors or a changed verb.
    # Only omit neutral agency wrappers. Preserve the remaining word order.
    if a["_claim"] != b["_claim"]:
        return None
    return "同一原文" if same_url else "标题相似"


def annotate(events, catalog):
    groups = []
    patterns = [
        (
            r["id"],
            _patterns(
                tuple(r["aliases"]) if r["id"] == "LINK" else (r["id"], *r["aliases"])
            ),
        )
        for r in catalog
    ]
    topics = [(k, name, _patterns(tuple(words))) for k, (name, words) in TOPICS.items()]
    for e in events:
        title = normalized(e["title"])
        delimited = f" {title} "
        tickers = set(TICKER.findall(e["title"]))
        known = set()
        for key, terms in patterns:
            match = LINK_TICKER.search(e["title"]) if key == "LINK" else key in tickers
            if match or _contains(title, delimited, terms):
                known.add(key)
        if e.get("author") in OFFICIAL_ENTITIES:
            known.add(OFFICIAL_ENTITIES[e["author"]])
        if e["symbol"] in ID_FOR_SYMBOL:
            known.add(ID_FOR_SYMBOL[e["symbol"]])
        entities = [r for r in catalog if r["id"] in known]
        e["entity_labels"] = [r["name"] for r in entities]
        e["entities"] = sorted(set(e.get("entities") or []) | known)
        e["related_instruments"] = sorted(
            {s for r in entities for s in r["instruments"]}
        )
        if e.get("ai"):
            e["related_instruments"] = ["binance:" + symbol for symbol in e["ai"]["links"]]
        if e["source"] == "X":
            topic, label = "SOCIAL_SIGNAL", "社交动态"
        else:
            topic, label = next(
                (
                    (k, n)
                    for k, n, terms in topics
                    if _contains(title, delimited, terms)
                ),
                ("OTHER", "其他"),
            )
            if topic == "OTHER" and e.get("author") in ("Federal Reserve", "ECB Press"):
                topic, label = "OFFICIAL_RELEASE", "央行公告"
        e.update(event_type=topic, topic_label=label)
        reasons = []
        if e.get("author") in OFFICIAL_ENTITIES and e["source"] in (
            "Official",
            "Calendar",
        ):
            reasons.append(("已接入的官方发布源", 2))
        if mentions(title, KEY_RELEASE):
            reasons.append(("标题命中重点发布词", 2))
        if known.intersection(ID_FOR_SYMBOL.values()):
            reasons.append(("直接涉及关注合约", 1))
        if not reasons and topic in (
            "COMPANY",
            "GOVERNMENT_POLICY",
            "GEOPOLITICS",
            "EXCHANGE",
            "CENTRAL_BANK",
        ):
            reasons.append(("明确的政策、供给或公司事件", 1))
        if re.search(r"传闻|据传|未经证实|rumou?r|unconfirmed", title, re.IGNORECASE):
            reasons.append(("仍待证实", -2))
        e["importance"] = min(5, max(0, sum(n for _, n in reasons)))
        e["importance_reasons"] = [f"{r} {n:+d}" for r, n in reasons]
        if e["source"] == "News":
            code, subject, evidence = headline_topic(e["title"])
            e["category"] = subject
            if code:
                e["topic_evidence"] = evidence
                if topic == "OTHER":
                    e.update(event_type=code, topic_label=subject)
        e.update(
            _title=title,
            _claim=claim(e["title"], title) if e["source"] != "X" else (),
            _hash=sha256(title.encode()).hexdigest(),
            _tokens=set(re.findall(r"[a-z0-9]+|[\u3400-\u9fff]", title)),
            _named=known,
            _url=origin_url(e.get("url")),
        )
        for group in groups:
            kind = match_kind(group[0][0], e)
            if kind:
                group.append((e, kind))
                break
        else:
            groups.append([(e, "主记录")])
    for group in groups:
        first = group[0][0]
        ordered = sorted(
            group,
            key=lambda row: (
                row[0].get("received") is None,
                row[0].get("received") or 0,
                row[0]["published"],
                row[0]["source"],
                row[0]["id"],
            ),
        )
        for e, _ in group:
            e["group_id"] = first["source"] + "/" + first["id"]
            if len(group) > 1:
                e["report_count"] = len(group)
            e["reports"] = (
                [
                    {
                        "source": r["source"],
                        "id": r["id"],
                        "author": r.get("author"),
                        "title": r["title"]
                        if len(r["title"]) <= 240
                        else r["title"][:239] + "…",
                        "url": r.get("url"),
                        "published": r["published"],
                        "received": r.get("received"),
                        "match": kind,
                    }
                    for r, kind in ordered[:8]
                ]
                if len(group) > 1
                else []
            )
            for key in ("_title", "_claim", "_hash", "_tokens", "_named", "_url"):
                e.pop(key)
    return events
