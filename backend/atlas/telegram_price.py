"""Parse explicit owner requests to arm a single Binance price alert in General."""

import re
import unicodedata
from difflib import SequenceMatcher
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from pydantic import ValidationError

from .language import current, localized_job, term, tr
from .market import INSTRUMENTS
from .price_alerts import PriceAlert, arm_alert

HELP = "请回复合约和 USDT 目标价，例如 BTC 65000。也可以发送 /alert BTC 65000。"


def help_text():
    return tr(HELP, "Reply with a symbol and USDT target, or use /alert SYMBOL PRICE.")


PRICE = r"(?P<amount>(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?|\.[0-9]+)"
UNIT = r"\s*(?P<scale>万|千|k)?\s*(?:USDT|U)?"
PREFIX = re.compile(
    r"^(?:请\s*)?(?:帮我\s*|给我\s*)?"
    r"(?:设置|设定|设个|添加|创建|开启|监控|盯住|盯着|盯一下|关注|提醒我|通知我|价格预警|到价提醒)"
)
SUFFIX = re.compile(
    r"[\s,]*(?:的?时候|时)?\s*(?:就|再)?\s*(?:请|帮我)?\s*(?:用\s*Bark\s*)?(?:提醒|通知)(?:我|一下)?$",
    re.IGNORECASE,
)
LABEL = r"(?:价格预警|价格提醒|监控价格|监控价|目标价格|目标价|预警价|到价提醒|提醒|预警|价格)"
MOVE = r"(?P<move>上涨到|上穿|涨到|涨至|突破|下跌到|下穿|跌到|跌至|跌破|达到|到达|触及|到|至)"
NATURAL = re.compile(
    rf"(?P<name>.+?)[\s,]*(?:的\s*)?(?:(?:设置|设定|添加|开启)\s*(?:一个|个)?\s*)?"
    rf"(?:{LABEL}\s*[, :]?\s*)?(?:目标价\s*)?(?:设为|设成|设置为|为|是|在|=|:)?\s*{MOVE}?\s*{PRICE}{UNIT}",
    re.IGNORECASE,
)


def normalize(body):
    return " ".join(unicodedata.normalize("NFKC", body).split()).rstrip("。!！").strip()


def alert_intent(body):
    body = normalize(body)
    return bool(
        PREFIX.match(body)
        or SUFFIX.search(body)
        or re.search(
            rf"^(?:请)?(?:帮我)?(?:把|给).{{1,45}}(?:设置|设定|添加|开启|设为|设成|{LABEL})",
            body,
        )
    )


def contract_key(value):
    return " ".join(value.split()).casefold()


def resolve(name, price):
    wanted = contract_key(name)
    stem = re.sub(r"[-/]?usdt(?:-?swap)?$", "", wanted)
    ranked = []
    for symbol, item in INSTRUMENTS.items():
        base = symbol.removesuffix("USDT")
        aliases = [base, item["name"], *item.get("aliases", [])]
        if item.get("base_alias"):
            aliases.append(item["base_alias"])
        keys = {contract_key(alias) for alias in aliases}
        identifiers = (symbol, base + "USDT", base + "-USDT", base + "/USDT")
        if wanted in keys or wanted in map(contract_key, identifiers):
            return symbol
        score = max(SequenceMatcher(None, stem, alias).ratio() for alias in keys)
        ranked.append((score, base))
    choices = [base for score, base in sorted(ranked, reverse=True) if score >= 0.48][
        :3
    ]
    if choices:
        raise ValueError(
            tr("没找到这个合约。你可能想选以下合约，请核对后发送：\n","Contract not found. Did you mean one of these?\n")
            + "\n".join(f"/alert {base} {price:f}" for base in choices)
        )
    raise ValueError(
        tr("没找到这个合约。已接入：","Unknown contract. Available: ")
        + tr("、", ", ").join(s.removesuffix("USDT") for s in INSTRUMENTS)
        + tr("。\n", ".\n")
        + help_text()
    )


def parse(body, natural):
    body = normalize(body)
    if len(body) > 180:
        raise ValueError(help_text())
    if natural:
        body = SUFFIX.sub("", body)
        prefix = PREFIX.match(body)
        if prefix:
            body = body[prefix.end() :].strip()
            body = re.sub(rf"^(?:一下|一个|个)?\s*(?:{LABEL})?\s*[: ,]*", "", body)
        body = re.sub(r"^(?:请\s*)?(?:帮我\s*)?(?:如果|当|等|把|给|在)\s*", "", body)
        match = NATURAL.fullmatch(body)
    else:
        match = re.fullmatch(rf"(?P<name>.+?)\s+{PRICE}{UNIT}", body, re.IGNORECASE)
    if not match:
        raise ValueError(help_text())
    try:
        digits = match["amount"].replace(",", "")
        power = {"万": 4, "千": 3, "k": 3}.get((match["scale"] or "").lower(), 0)
        price = PriceAlert(target=f"{digits}e{power}").target
    except ValidationError:
        raise ValueError(tr("请输入大于零的 USDT 价格，最多 15 位小数。", "Enter a positive USDT price with at most 15 decimal places.")) from None
    symbol = resolve(match["name"], price)
    move = match.groupdict().get("move")
    direction = None
    if move in ("上穿", "上涨到", "涨到", "涨至", "突破"):
        direction = "up"
    if move in ("下穿", "下跌到", "跌到", "跌至", "跌破"):
        direction = "down"
    return symbol, price, direction


@localized_job
def reply(db, row):
    if row["thread_id"] != 0:
        return tr("请到 #general 设置价格预警。", "Set price alerts in #general.")
    cmd, _, body = row["question"].partition(" ")
    try:
        symbol, target, direction = parse(body, natural=cmd == "/alert-ai")
        ident = uuid5(NAMESPACE_URL, f"atlas-terminal/telegram/price/{row['update_id']}")
        result = arm_alert(
            db,
            symbol,
            ident,
            target,
            telegram_general=True,
            requested_direction=direction,
        )
    except ValueError as exc:
        return str(exc)
    except HTTPException as exc:
        if current() == "en" and (match := re.fullmatch(r"当前成交价为 ([0-9.]+) USDT，目标价与指定的涨跌方向不符。", exc.detail)):
            return f"Last price {match[1]} USDT. The target does not match the requested direction."
        return term(exc.detail)
    if current() == "en":
        when = "at or above" if result["direction"] == "up" else "at or below"
        state = "Triggered and queued" if result["triggered_at"] is not None else "One-time alert set"
        return f"{state} · {symbol} {when} {target:f} USDT. Delivery to #general and Bark."
    condition = "涨至或高于" if result["direction"] == "up" else "跌至或低于"
    status = (
        "已触价，通知已排队"
        if result["triggered_at"] is not None
        else "已开启一次性价格预警"
    )
    return f"{status}：{symbol} 成交价{condition} {target:f} USDT。触价通知发往 #general 和 Bark。"
