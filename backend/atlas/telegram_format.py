"""Render Telegram messages as text with UTF-16 entities."""

import re
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import mistune

from .language import term, tr
from . import x_review


def chinese_bold(md):
    # CommonMark treats the end of **结论：**下一句 as an opening delimiter.
    def parse(inline, match, state):
        state.append_token({"type": "strong", "children": [
            {"type": "text", "raw": match.group(0)[2:-2]}
        ]})
        return match.end()

    md.inline.register("chinese_bold", r"\*\*(?!\s)[^*`\\\n]+?[：，。；！？、）]\*\*(?=[\w\u3400-\u9fff])",
                       parse, before="emphasis")


markdown = mistune.create_markdown(renderer="ast", plugins=["strikethrough", "table", chinese_bold])
STYLES = {"strong": "bold", "heading": "bold", "emphasis": "italic",
          "strikethrough": "strikethrough", "block_quote": "blockquote",
          "codespan": "code", "block_code": "pre"}


def web_link(url):
    try:
        parsed = urlsplit(url)
        return parsed.scheme in ("https", "http") and bool(parsed.hostname) and not any(c.isspace() for c in url)
    except ValueError:
        return False


def excerpt(value, limit):
    value = value.strip()
    return value if len(value) <= limit else value[:limit - 1].rstrip() + "…"


def digest_entities(caption, sources=()):
    """Emphasize the stored digest headings without parsing model text as markup."""
    items = []
    links={"• " + " ".join(r["headline"].split()):r["url"] for r in sources
           if r.get("url") and r.get("headline") and web_link(r["url"])}
    offset = 0
    for i, line in enumerate(caption.splitlines(keepends=True)):
        label = line.rstrip()
        if label and (
            i == 0
            or label in ("影响市场的消息", "开盘观察", "Market news", "At the open")
            or label.startswith(("待公布　","近 24h　","早报以来　","Upcoming　","Last 24h　","Since morning　"))
            or re.fullmatch(r"[A-Z0-9]+ · (偏涨|偏跌|震荡|证据不足|Bullish|Bearish|Range-bound|Insufficient data)", label)
        ):
            items.append(
                dict(type="bold", offset=offset, length=len(label.encode("utf-16-le")) // 2)
            )
        elif label in links:
            items.append(dict(type="text_link",url=links[label],offset=offset+2,
                              length=len(label[2:].encode("utf-16-le"))//2))
        elif label.startswith(("  确认　","  失效　","  Confirm　","  Invalid　")) and links:
            items.append(dict(type="bold",offset=offset+2,length=len(label[2:].split("　",1)[0])))
        offset += len(line.encode("utf-16-le")) // 2
    return items


def contract_lines(ai):
    symbols = ai.get("links") or {}
    impacts = ai.get("impacts") or {}
    lines = []
    remaining = 1300  # UTF-16 units, leaving room for the story and its source.
    for symbol in symbols:
        line = "• " + symbol.removesuffix("USDT")
        if impact := impacts.get(symbol):
            reason = excerpt(" ".join(impact["reason"].split()), 72)
            line += f" · {term(impact['direction'])}　{reason}"
        size = len(line.encode("utf-16-le")) // 2 + 1
        if size > remaining:
            lines.append(tr(f"另有 {len(symbols) - len(lines)} 个关联合约", f"{len(symbols)-len(lines)} more contracts"))
            break
        lines.append(line)
        remaining -= size
    return lines


def format_event(event, topic):
    """Keep source material literal. Only labels created here get entities."""
    author = event.get("author") or ""
    ai = event.get("ai") or {}
    body = event["title"]
    rich = topic == "x" and "transcripts" in ai
    if topic == "x":
        heading = "X · @" + author if author else "X"
        if x_review.curated("X", author):
            if ai.get("category") not in x_review.SEND:
                raise ValueError("X 帖未通过订阅筛选")
            if not rich:
                if not ai.get("summary"):
                    raise ValueError("缺少 X 审核结果")
                kind = tr("持仓动态", "Positions") if ai["category"] == "position" else tr("市场观点", "Market view")
                heading += f" · {kind}" + tr("（AI 摘要）", " (AI summary)")
                body = ai["summary"]
                ai = {}
        if rich:
            heading += " · " + {"position": tr("持仓动态", "Positions"), "market_analysis": tr("市场观点", "Market view")}.get(
                ai.get("category"), tr("订阅动态", "Updates")
            )
    elif author == "金十数据":
        heading = tr("金十新闻", "Jin10 News") if event.get("post_id", "").startswith("jin10:news:") else tr("金十快讯", "Jin10 Wire")
    else:
        heading = author or tr("新闻", "News")

    parts, entities = [], []
    offset = 0

    def append(text, style=None, **attrs):
        nonlocal offset
        length = len(text.encode("utf-16-le")) // 2
        if style:
            entities.append(dict(type=style, offset=offset, length=length, **attrs))
        parts.append(text)
        offset += length

    append(excerpt(heading, 100), "bold")
    if topic=="news" and ai.get("news_kind"):
        append("  ·  "+term(ai["news_kind"]))
    summary=ai.get("summary") if topic=="news" and ai.get("summary_basis") else None
    if rich:

        def block(name, value, fold=False):
            append("\n\n")
            append(name, "bold")
            append("\n")
            append(value, "expandable_blockquote" if fold else None)

        if ai.get("summary"):
            block(tr("中文要点 · AI 整理", "AI summary"), ai["summary"])
        block(tr("作者原帖", "Original post"), body, len(body) > 450)
        quote = ai.get("quote")
        if quote and quote.get("text"):
            label = tr("引用帖", "Quoted post") + (" · @" + quote["author"] if quote.get("author") else "")
            block(label, quote["text"], True)
        for i, page in enumerate(ai["transcripts"], 1):
            block(tr("图", "Image") + f" {i} / {len(ai['transcripts'])} " + tr("图片原文", "Transcript"), page, len(page) > 160)
        ai = {}
    elif summary:
        append("\n\n")
        append(summary,"bold")
        quote=ai["summary_basis"]
        if " ".join(quote.split())!=" ".join(summary.split()):
            append("\n\n")
            append(tr("原文摘录", "Source excerpt"),"bold")
            append("\n")
            append(quote,"expandable_blockquote" if len(quote)>100 else "blockquote")
    else:
        paragraphs = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", body.replace("\r\n", "\n"))
        append("\n" + (paragraphs.strip() if topic == "x" and not ai else excerpt(paragraphs, 700)))
        detail = (event.get("body") or "").strip()
        if topic == "news" and detail and detail not in paragraphs:
            if detail.startswith(paragraphs.strip()):
                detail = detail[len(paragraphs.strip()) :].lstrip()
            if detail:
                append("\n\n")
                append(excerpt(detail, 540), "expandable_blockquote" if len(detail) > 220 else None)
    if ai:
        append("\n\n")
        append(tr("AI 重要度 ", "AI score ") + f"{ai['score']}/5", "bold")
        scores = (ai.get("quality") or {}).get("scores")
        if scores and len(scores) == 2 and scores[0] != scores[1]:
            append(tr("　两轮评分 ", "  Scores ") + f"{scores[0]} / {scores[1]}")
        append("\n" + excerpt(" ".join(ai["reason"].split()), 140))
        lines = contract_lines(ai)
        if lines:
            append("\n\n")
            append(
                tr("合约影响 · 独立复核", "Impact · Reviewed")
                if ai.get("impact_model")
                else tr("合约影响 · AI 初评", "Impact · Preliminary")
                if ai.get("impacts")
                else tr("关联合约", "Related contracts"),
                "bold",
            )
            append("\n")
            append("\n".join(lines), "expandable_blockquote" if len(lines) > 3 else None)

        if ai.get("impact_model"):
            if not lines:
                append(tr("\n\n暂无证据支持直接关联合约", "\n\nNo evidence of a direct contract link"))
            if evidence := ai.get("evidence"):
                snippets = list(dict.fromkeys(" ".join(s.split()) for s in evidence.values()))
                append("\n\n")
                append(tr("原文依据", "Source evidence"), "bold")
                append("\n" + excerpt(" · ".join(snippets), 240))
            append(tr("\n评级置信度 ", "\nConfidence ") + f"{ai['confidence']}/100 · {ai['impact_model']}")
    if summary:
        detail=(event.get("body") or "").strip()
        text=body.strip()
        if detail.startswith(text):
            text=detail
        elif detail and detail not in text:
            text+="\n"+detail
        if text not in {summary,ai["summary_basis"]}:
            append("\n\n")
            append(tr("消息原文", "Full story") if len(text)<=1000 else tr("更多原文节选", "More excerpts"),"bold")
            append("\n")
            append(excerpt(text,1000),"expandable_blockquote")
    stamp = datetime.fromtimestamp(event["published"] / 1000, ZoneInfo("Asia/Shanghai"))
    append(f"\n\n{stamp:%Y-%m-%d %H:%M:%S} " + tr("北京时间", "UTC+8"))
    url = event.get("url") or ""
    if web_link(url):
        append(" · ")
        append(tr("查看原帖", "View post") if topic == "x" else tr("查看原文", "Read source"), "text_link", url=url)
    return "".join(parts), entities


def event_pages(text, entities):
    """Lossless pages. Both entity coordinates and the wire budget use UTF-16."""
    encoded = text.encode("utf-16-le")
    if len(encoded) <= 8192:
        return [(text, entities)]
    pages, offset = [], 0
    while offset * 2 < len(encoded):
        # An odd cut through a surrogate pair is retried on the next page.
        part = encoded[offset * 2 : offset * 2 + 7800].decode("utf-16-le", "ignore")
        if (offset + len(part.encode("utf-16-le")) // 2) * 2 < len(encoded):
            split = part.rfind("\n", len(part) * 2 // 3)
            if split >= 0:
                part = part[: split + 1]
        end = offset + len(part.encode("utf-16-le")) // 2
        spans = []
        for e in entities:
            start = max(offset, e["offset"])
            stop = min(end, e["offset"] + e["length"])
            if stop > start:
                spans.append(dict(e, offset=start - offset, length=stop - start))
        pages.append((part, spans))
        offset = end
    return pages


def event_markup(sender, symbols, page, total):
    markup = sender.button_markup(symbols)
    navigation = []
    if page:
        navigation.append({"text": tr("‹ 上一页", "‹ Previous"), "callback_data": f"event:{page - 1}"})
    if page + 1 < total:
        navigation.append(
            {"text": tr("继续阅读 ", "Read on ") + f"{page + 2}/{total} ›", "callback_data": f"event:{page + 1}"}
        )
    elif total > 2:
        navigation.append({"text": tr("回到要点", "Summary"), "callback_data": "event:0"})
    if navigation:
        markup["inline_keyboard"].insert(0, navigation)
    return markup


def render_markdown(source):
    parts = []
    entities = []
    offset = 0

    def append(text, style=None, url=None):
        nonlocal offset
        if not text:
            return
        length = len(text.encode("utf-16-le")) // 2
        if style:
            entity = {"type": style, "offset": offset, "length": length}
            if url:
                entity["url"] = url
            previous = entities[-1] if entities else None
            if (previous and previous["offset"] + previous["length"] == offset
                    and previous["type"] == style and previous.get("url") == url):
                previous["length"] += length
            else:
                entities.append(entity)
        parts.append(text)
        offset += length

    def newline():
        if parts and not parts[-1].endswith("\n"):
            append("\n")

    def walk(node, style=None, url=None):
        kind = node["type"]
        children = node.get("children", [])
        attrs = node.get("attrs", {})
        if kind == "list":
            for index, item in enumerate(children, attrs.get("start", 1)):
                newline()
                marker = f"{index}. " if attrs["ordered"] else "• "
                append("  " * attrs.get("depth", 0) + marker)
                walk(item)
            newline()
            return
        if kind in ("softbreak", "linebreak", "blank_line"):
            if kind == "blank_line":
                if parts:
                    newline()
                    append("\n")
            else:
                append("\n")
            return
        if kind == "thematic_break":
            append("────\n")
            return
        # A text link keeps its full clickable label, including emphasized words.
        if style != "text_link":
            style = STYLES.get(kind, style)
            if kind in ("link", "image") and web_link(attrs.get("url", "")):
                style, url = "text_link", attrs["url"]
        if "raw" in node:
            raw = node["raw"]
            append(raw.rstrip("\n") if kind == "block_code" else raw, style, url)
        else:
            for index, child in enumerate(children):
                if kind in ("table_row", "table_head") and index:
                    append("  │  ")
                walk(child, "bold" if kind == "table_head" else style, url)
        if kind in ("paragraph", "heading", "block_code", "block_text", "block_html", "table_row", "table_head"):
            newline()

    for token in markdown(source):
        walk(token)
    text = "".join(parts).rstrip("\n")
    # Telegram requires entity ends to stay within the trimmed message.
    end = len(text.encode("utf-16-le")) // 2
    for entity in entities:
        entity["length"] = min(entity["length"], end - entity["offset"])
    return text, [entity for entity in entities if entity["length"] > 0]


def attachment_text(text, entities):
    data = text.encode("utf-16-le")
    for entity in reversed(entities):
        if entity["type"] == "text_link":
            start = 2 * entity["offset"]
            end = start + 2 * entity["length"]
            url = entity["url"]
            if data[start:end].decode("utf-16-le") != url:
                data = data[:end] + ("（" + url + "）").encode("utf-16-le") + data[end:]
    return data.decode("utf-16-le")
