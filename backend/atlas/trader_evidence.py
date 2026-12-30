"""Public X evidence only. No balance or live-position inference from screenshots."""

import re

from .attribution import LINK_TICKER
from .market import INSTRUMENTS
from .x_traders import (
    ACTIONS,
    ALIASES,
    ORIGINS,
    SIDES,
    UNTRUSTED,
    flat,
    match_evidence,
    qualify_action,
)

# Only a labelled monitoring block qualifies. A direction in the next block
# or another image can never supply a missing field in the current one.
HEADER = re.compile(
    r"(?m)^[^\w\n]{0,14}监控对象[ \t　]*[:：][ \t　]*(?P<actor>[^\n\r]*)"
)
LINE = re.compile(r"^[^\w\n]{0,14}([\w /]{2,20}?)[ \t　]*[:：][ \t　]*(.{1,140})$")
TICKER = re.compile(
    r"^[$#]?([a-zA-Z0-9]{1,24}?)(?:[-/]?(?:USDT|USDC|USD))(?=\s|\||$)", re.IGNORECASE
)
AMOUNT = re.compile(
    r"^[+\-−$￥¥.,\s]*\d[\d,.]*(?:\s*(?:%|[a-zA-Z0-9]{1,24}|张|枚|U))?(?=\s|$|\(|（|[^\w,.%])"
)
PERSON = re.compile(r"^[\w\u3400-\u9fff@.·•()（） /-]{1,48}$")
IGNORED_ACTORS = frozenset(
    ("未确认", "被引者", "作者", "截图账户", "不明", "未知", "转述者", "他人", "交易员")
)
ACTIONS_GROUP = {
    "持仓": "holding",
    "已开仓": "change",
    "已加仓": "change",
    "已减仓": "change",
    "已平仓": "change",
    "已挂单": "order",
    "已撤单": "order",
    "交易计划": "plan",
    "条件观察": "plan",
    "市场观点": "view",
    "事后复盘": "view",
    "风险提示": "view",
}
# Return the observed label and text verbatim. Never strip a sign, round a
# quantity, translate a unit, or total realized and unrealized amounts.
DETAILS = (
    "本次加仓",
    "减仓数量",
    "平仓数量",
    "开仓数量",
    "持仓数量",
    "剩余持仓量",
    "总持仓量",
    "加仓价格",
    "成交价格",
    "开仓均价",
    "新持仓均价",
    "入场均价",
    "出场均价",
    "平仓均价",
    "已实现盈亏",
    "预计已实现",
    "未实现盈亏",
    "当前收益率",
    "实际收益率",
)
LIMIT = 32


def text(value, cap=26000):
    return value[:cap].strip() if isinstance(value, str) else ""


def person(value):
    name = text(value, 80)
    if (
        not PERSON.fullmatch(name)
        or UNTRUSTED.search(name)
        or not re.search(r"\w", name)
    ):
        return ""
    return name


def literal_symbol(asset):
    symbol = asset.upper() + "USDT"
    return symbol if symbol in INSTRUMENTS else ""


def header_action(fields, block):
    status = fields.get("状态", "")
    move = fields.get("变动", "")
    direction = fields.get("方向", "")
    if re.search(r"(?m)^[^\w\n]*全部平仓[^\w\n]*$", block):
        if not re.fullmatch(r"做[多空]止[盈损][^\w]*", status):
            return None
        action = "已平仓"
    elif status.startswith("每日更新持仓") and direction and not move:
        action = "持仓"
    elif status.startswith("发现新开仓动作") and direction and not move:
        action = "已开仓"
    elif status.startswith("仓位已增加") and "加仓" in move:
        action = "已加仓"
    elif status.startswith(("部分止盈", "部分止损", "部分减仓")) and "减仓" in move:
        action = "已减仓"
    else:
        return None
    hints = f"{status} {move} {direction}"
    if re.search(r"计划|待成交|未成交|[不未]做|如果|尝试|假设|模拟|拟做", hints):
        return None
    long = re.search(r"做多|多单|\blong\b", hints, re.IGNORECASE)
    short = re.search(r"做空|空单|\bshort\b", hints, re.IGNORECASE)
    if bool(long) == bool(short):
        return None
    return action, "多单" if long else "空单"


def parse_block(block, source, actor):
    if not actor or len(block) > 2400 or UNTRUSTED.search(block):
        return None
    fields = {}
    for line in block.splitlines():
        result = LINE.match(line.strip())
        if result:
            k, v = result[1].strip(), result[2].strip()
            if k in fields and v != fields[k]:
                return None
            fields[k] = v
    if len(set(fields) & {"标的", "总结"}) != 1:
        return None
    label = fields.get("标的") or fields.get("总结", "")
    if (
        len(re.findall(r"(?i)[a-z0-9]+[-/]?(?:USDT|USDC|USD)(?![a-z])", flat(label)))
        != 1
    ):
        return None
    code = TICKER.match(flat(label))
    action = header_action(fields, block)
    if not code or not action or "永续" not in label:
        return None
    verb, side = action
    if ("总结" in fields) != (verb == "已平仓"):
        return None
    asset = code[1].upper()
    facts = []
    for label in DETAILS:
        value = fields.get(label)
        if not value or len(value) > 65 or not AMOUNT.match(flat(value)):
            continue
        if re.search(r"辨认不清|识别不清|不详|未知|[?？]", value):
            continue
        facts.append({"label": label, "value": value})
    seen = fields.get("监控时间", "")
    if re.fullmatch(r"[\d\s./:年月日时分秒+-]{5,32}", seen):
        facts.append({"label": "监控时间", "value": seen})
    proof = block.strip()
    return {
        "actor": actor,
        "instrument": asset,
        "symbol": literal_symbol(asset),
        "action": verb,
        "side": side,
        "source": source,
        "evidence": proof[:220],
        "origin": "block",
        "facts": facts,
    }


def positions(transcripts):
    rows = []
    for idx, photo in enumerate(transcripts[:4], 1):
        value = text(photo)
        blocks = list(HEADER.finditer(value))
        for j, found in enumerate(blocks[:LIMIT]):
            end = blocks[j + 1].start() if j + 1 < len(blocks) else len(value)
            proof = value[found.start() : end]
            row = parse_block(proof, "图" + str(idx), person(found["actor"]))
            if row and row not in rows:
                rows.append(row)
            if len(rows) >= LIMIT:
                return rows
    return rows


def sources(title, quote, transcripts):
    return dict(
        zip(
            ORIGINS,
            [text(title), text((quote or {}).get("text")), *map(text, transcripts[:4])],
        )
    )


def observed(notes, origins):
    """Recheck the existing X-specific model notes against their indicated source."""
    evidence = {k: flat(v) for k, v in origins.items()}
    if not isinstance(notes, list):
        return
    for row in notes[:LIMIT]:
        if not isinstance(row, dict):
            continue
        action = text(row.get("action"), 32)
        side = text(row.get("side"), 32)
        actor = person(row.get("actor"))
        excerpt = text(row.get("evidence"), 240)
        asset = text(row.get("instrument"), 50)
        source = text(row.get("source"), 20)
        if (
            action not in ACTIONS
            or side not in SIDES
            or not actor
            or not asset
            or UNTRUSTED.search(asset)
            or not 2 <= len(excerpt) <= 220
            or flat(asset).casefold() not in flat(excerpt).casefold()
            or flat(excerpt) not in evidence.get(source, "")
        ):
            continue
        symbol = text(row.get("symbol"), 64) or literal_symbol(asset)
        if symbol:
            spec = INSTRUMENTS.get(symbol)
            if not spec or not all(
                match_evidence(symbol, spec["name"], s, actor) for s in (asset, excerpt)
            ):
                symbol = ""
        action, side = qualify_action(action, side, excerpt)
        yield {
            "actor": actor,
            "instrument": asset,
            "symbol": symbol,
            "action": action,
            "side": side,
            "source": source,
            "evidence": excerpt,
            "origin": "model",
            "facts": [],
        }


def actor_key(actor, author):
    """An exact screen name is a search label only. Anonymous speakers never merge."""
    if not actor or actor in IGNORED_ACTORS:
        return "@" + author if author and actor == "作者" else ""
    return actor


def records(title, author, quote, transcripts, notes):
    evidence = sources(title, quote, transcripts)
    rows = positions(transcripts)
    for row in observed(notes, evidence):
        if row in rows or len(rows) >= LIMIT:
            continue
        if any(
            r["origin"] == "block"
            and r["source"] == row["source"]
            and r["instrument"] == row["instrument"]
            and r["actor"] == row["actor"]
            and r["action"] == row["action"]
            and r["side"] == row["side"]
            for r in rows
        ):
            continue
        rows.append(row)
    for row in rows:
        row["person"] = actor_key(row["actor"], author)
        if (
            row["origin"] == "model"
            and row["actor"] != "作者"
            and not any(flat(row["actor"]) in flat(part) for part in evidence.values())
        ):
            # The model may recognize a nickname. Only group literal labels.
            row["person"] = ""
        row["group"] = ACTIONS_GROUP.get(row["action"], "unclear")
    for row in rows:
        if not row["person"] or row["side"] not in ("多单", "空单"):
            continue
        if any(
            r["person"] == row["person"]
            and (r["symbol"] or r["instrument"]) == (row["symbol"] or row["instrument"])
            and r["side"] in ("多单", "空单")
            and r["side"] != row["side"]
            for r in rows
        ):
            row["opposed"] = True
    return rows


IGNORE = re.compile(r"https?://\S+|@[A-Za-z0-9_]+", re.IGNORECASE)


def _ticker(symbol, spec):
    root = symbol.removesuffix("USDT")
    names = [spec["name"], *spec.get("aliases", []), *ALIASES.get(root, ())]
    # English words like 'link' or 'gold' and incidental usernames are unsafe
    # ticker matches. Require explicit pair notation for LINK unless cashtagged.
    variants = [
        re.escape(n)
        for n in names
        if not n.isascii() and len(n) >= 2 and n not in ("水币", "黄金", "黃金", "以太")
    ]
    if root == "XAU":
        variants.append(r"[黄黃]金(?![周週]|分割|交叉|时段|时间|比例|坑|法则)")
    if root == "ETH":
        variants.append(r"以太(?![网網])")
    if root == "LINK":
        variants.append(LINK_TICKER.pattern)
        variants.append(
            r"(?<![A-Za-z0-9_])(?:\$LINK|LINK[-/]?(?:USDT|USDC|USD|PERP)|Chainlink)(?![A-Za-z0-9_])"
        )
    else:
        token = "(?i:" + root + ")" if root in {"BTC", "ETH"} else root
        variants.append(
            rf"(?<![A-Za-z0-9_])(?:{token}|\$(?i:{root})|(?i:{root}[-/]?(?:USDT|USDC|USD|PERP)))(?![A-Za-z0-9_])"
        )
        for n in names:
            if not n.isascii() or len(n) < 5:
                continue
            variants.append(rf"(?<![A-Za-z0-9_])(?i:{re.escape(n)})(?![A-Za-z0-9_])")
    named = "|".join(sorted(set(variants), key=lambda s: (-len(s), s)))
    return re.compile(
        r"(?:" + named + r")(?!主播|老师|老師|教授|大V|研究院|研究员|频道|哥|姐)"
    )


TICKERS = {symbol: _ticker(symbol, spec) for symbol, spec in INSTRUMENTS.items()}


def link_evidence(title, quote, photos, notes, prior):
    proofs = {}
    for note in notes:
        symbol = note["symbol"]
        if symbol and symbol not in proofs:
            proofs[symbol] = {"basis": "record", "source": note["source"]}
    for i, value in enumerate([title, (quote or {}).get("text", ""), *photos]):
        if not value:
            continue
        clean = IGNORE.sub(" ", flat(value))
        # A watchlist or watermark in a picture does not establish interest.
        candidates = prior if i >= 2 else TICKERS
        for symbol in candidates:
            if symbol in proofs or symbol not in TICKERS:
                continue
            match = TICKERS[symbol].search(clean)
            if match:
                proofs[symbol] = {
                    "basis": "prior" if i >= 2 else "mention",
                    "source": ("正文", "引用")[i] if i < 2 else "图" + str(i - 1),
                    "excerpt": clean[max(0, match.start() - 18) : match.end() + 30],
                }
    return proofs


def extend_navigation(review, meta, title, quote, instruments):
    """Preserve explicit chart navigation even when the X review has no trade claim.

    Any additional link has an evidence label and no inferred price direction.
    Only apply this to new structured reviews. Existing DB results stay immutable.
    """
    if "observations" not in meta or not isinstance(review.get("transcripts"), list):
        return review, meta
    transcripts = review["transcripts"]
    blocks = positions(transcripts)
    proofs = link_evidence(title, quote, [], blocks, {})
    existing = {link["symbol"] for link in review["links"]}
    added = []
    reasons = {}
    refs = dict(meta.get("evidence") or {})
    for symbol, proof in proofs.items():
        if symbol in existing or symbol not in instruments:
            continue
        source = proof["source"]
        if proof["basis"] == "record":
            block = next(n for n in blocks if n["symbol"] == symbol)
            # Keep the evidence local to the named block, never take a value
            # from a nearby row in the same screenshot.
            matched = TICKERS[symbol].search(block["evidence"])
            if not matched:
                continue
            refs[symbol] = block["evidence"][:220]
            reasons[symbol] = source + "记录"
            reason = source + "的监控记录包含该标的，持仓仅反映图示时点。"
        else:
            refs[symbol] = proof["excerpt"]
            reasons[symbol] = source + "提及"
            reason = source + "明确提及该标的，未据此认定交易动作。"
        added.append(
            {
                "symbol": symbol,
                "reason": reason,
                "direction": "暂不明确",
                "impact_reason": "只用于查看相关行情，未判断涨跌方向。",
            }
        )
    if not added:
        return review, meta
    return {**review, "links": [*review["links"], *added]}, {
        **meta,
        "evidence": refs,
        "chart_sources": reasons,
    }
