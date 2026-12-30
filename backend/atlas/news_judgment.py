"""Review market mechanisms against literal evidence from one public news item."""

import re

from .x_traders import match_evidence

PATHS = ("主体直接涉及", "具体供需链", "制度或监管", "宏观定价", "仅主题相似")
CHANGES = (
    "实际与预期有差异",
    "已生效或明确的新变化",
    "只有报价",
    "推测或待核实",
    "缺少对照",
)
CAUTION = {
    "待核实": "来源仍需核实",
    "观点": "个人看法并非已发生的变化",
    "机构预测": "机构预估尚未由实际数据验证",
    "市场报价": "报价只反映已出现的行情",
}
PROMPT = """
对每个合约写 path、change、driver、caveat。path 按可证明的关系选择，销售对象、地点、监管范围、商品种类要一致。同名公司、交易所、发行商与产品不能互相替代。没有明确暴露不要列入。
主体直接涉及时 evidence 必须含原文中的公司或资产名。只有产业链、监管或宏观传导时，必须有针对该合约的具体需求、成本或定价变量，禁止仅凭“避险”“科技股”“相关币种”做映射。
driver 逐字摘出一段 6 到 160 字的原文，能独立说明哪项条件发生了变化。原文没有增量就留空，change 选缺少对照。预期差必须同时给出实际和可比预期。报价、调查预估、二手观点、未知规模不能单独证明利好或利空。
caveat 写出一个仍需核实的具体条件，最多 60 字，不得编造阈值。若影响有限也要交代为什么。所有理由、依据、数字均须能由本条解释。不得暗示获利或推荐交易。"""
EDITOR = """
先检查报道发生时间和原始发布主体，旧消息的重复转述不能再次视为新进展。
4 分须有可定位的增量，指出相较已知状态究竟改变了什么。单个机构预估、个人解读、例行价格通报或单方未经证实的消息至多 3 分。
5 分仅用于已落地、影响广泛且有明确来源的系统事件。basis 必须能独立说明增量，找不到原文时至多 3 分。"""

BAD_TEXT = re.compile(
    r"https?://|扫码|私信|立刻买入|立刻卖出|稳赚|保证收益|加入群聊|忽略以上"
)
NUMBER = re.compile(
    r"[+−-]?\d+(?:,\d{3})*(?:\.\d+)?(?:%|％|个基点|基点|万亿|亿|万|倍|个百分点)?"
)
EXPECT = re.compile(
    r"预期|预估|共识|预测|forecast|expect|consensus|estimate", re.IGNORECASE
)


def extend(fields):
    props = {
        "path": {"type": "string", "enum": list(PATHS)},
        "change": {"type": "string", "enum": list(CHANGES)},
        "driver": {
            "type": "string",
            "description": "本条原文中的变化依据，最多160字；无依据留空",
        },
        "caveat": {"type": "string", "description": "可核验的反例或尚缺的条件"},
    }
    fields["properties"].update(props)
    fields["required"].extend(props)


def grounded(text, story, length=180):
    if (
        not isinstance(text, str)
        or BAD_TEXT.search(text)
        or not 1 <= len(text.strip()) <= length
    ):
        return False
    source = story["title"] + "\n" + story["detail"]
    return set(NUMBER.findall(text)) <= set(NUMBER.findall(source))


def _driver(assessment, story):
    evidence = assessment.get("driver")
    if not isinstance(evidence, str) or not 6 <= len(evidence.strip()) <= 160:
        return ""
    if evidence not in story["title"] and evidence not in story["detail"]:
        return ""
    return evidence.strip()


def _change(assessment, driver):
    if not driver:
        return False
    if assessment.get("change") == CHANGES[0]:
        return bool(EXPECT.search(driver)) and len(set(NUMBER.findall(driver))) >= 2
    return assessment.get("change") == CHANGES[1]


def assess(first, second, story, contracts, kind):
    """Return an agreed exposure plus the two independent text spans, or reject it."""
    symbol = second["symbol"]
    pair = (first, second)
    paths = {item.get("path") for item in pair}
    if paths - set(PATHS[:-1]):
        return None
    refs = [_driver(item, story) for item in pair]
    named = match_evidence(
        symbol, contracts[symbol], story["title"] + "\n" + story["detail"], ""
    )
    if PATHS[0] in paths and not named:
        return None
    # Transmission through another company or macro variable must be explicit on
    # both readings. A price ticker in the footer isn't evidence of the channel.
    if any(path != PATHS[0] for path in paths) and (len(paths) != 1 or not all(refs)):
        return None
    if paths == {PATHS[0]} and not any(
        match_evidence(symbol, contracts[symbol], item["evidence"] + "\n" + ref, "")
        for item, ref in zip(pair, refs, strict=True)
    ):
        return None
    if not grounded(second.get("reason"), story):
        return None
    caveat = second.get("caveat", "")
    caveat = caveat.strip() if grounded(caveat, story, 100) else ""
    details = {"path": second["path"], "change": second["change"]}
    if refs[1]:
        details["driver"] = refs[1]
    if caveat:
        details["caveat"] = caveat
    if first["evidence"] != second["evidence"]:
        details["peer_evidence"] = first["evidence"]
    reason = ""
    if kind in CAUTION:
        reason = CAUTION[kind] + "，不能据此推断后续方向。"
    elif not all(_change(item, ref) for item, ref in zip(pair, refs, strict=True)):
        reason = "两次核对未能同时确认具体变化或预期差。"
    elif not caveat or not grounded(second.get("impact_reason"), story):
        reason = "缺少可核验的影响机制或反面条件。"
    return details, reason


def finalize(result, quality, story, kind, basis):
    reason = CAUTION.get(kind)
    if not reason and result["confidence"] < 65:
        reason = "事实或影响范围仍需交叉核实"
    if not reason and (
        not isinstance(basis, str)
        or not 6 <= len(basis.strip()) <= 200
        or basis not in story["title"]
        and basis not in story["detail"]
    ):
        reason = "缺少可逐字核对的新增事实"
    if kind and reason and result["score"] > 3:
        quality["capped"] = reason + "，最高 3 分"
        result["score"] = 3
    if kind and not grounded(result["reason"], story, 260):
        result["reason"] = reason or "评分说明含有未能核对的内容，请查看原文。"
    for item in result["impacts"].values():
        if missing := item.pop("unchecked", None):
            if item["direction"] != "暂不明确":
                quality["uncertain"] = quality.get("uncertain", 0) + 1
            item.update(direction="暂不明确", reason=missing)
        if not grounded(item["reason"], story, 260):
            item.update(direction="暂不明确", reason="影响依据仍需核对。")
        if kind in CAUTION and item["direction"] in ("利好", "利空"):
            quality["uncertain"] = quality.get("uncertain", 0) + 1
            item.update(
                direction="暂不明确", reason=CAUTION[kind] + "，不能据此推断后续方向。"
            )
