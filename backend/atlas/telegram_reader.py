"""Single-message reading for X journals and news. Source pages are lossless."""

import re
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from .language import localized_job, term, tr
from . import x_review, x_traders
from .telegram_format import web_link

BJT = ZoneInfo("Asia/Shanghai")
TOPICS = {"x": ("x_forward_queue", "X"), "news": ("news_forward_queue", "News")}
SELECTION = re.compile(r"reader:(main|source|quote|img[1-4]|basis):([0-9]{1,4})")


@dataclass(frozen=True)
class Frame:
    text: str
    entities: list[dict]


@dataclass(frozen=True)
class Section:
    name: str
    text: str
    pages: tuple[str, ...]


@dataclass(frozen=True)
class Article:
    topic: str
    title: str
    url: str
    footer: str
    symbols: tuple[str, ...]
    home: Frame
    sections: dict[str, Section]


def supported(row, topic):
    ai = row.get("ai") or {}
    if (
        topic == "x"
        and x_review.curated("X", row.get("author"))
        and ai.get("category") not in x_review.SEND
    ):
        return False
    return bool(
        ai.get("prompt_version", 0) >= 6
        or (topic == "news" and ai.get("impact_model"))
        or (
            topic == "x"
            and ai.get("score")
            and ai.get("summary")
            and "transcripts" in ai
        )
        or (topic == "x" and row.get("ai_pending") and row.get("received"))
    )


def units(text):
    return len(text.encode("utf-16-le")) // 2


def compact(text, budget):
    value = " ".join(x_traders.TCO.sub("", text or "").split())
    raw = value.encode("utf-16-le")
    if len(raw) <= 2 * budget:
        return value
    clipped = raw[: 2 * (budget - 1)].decode("utf-16-le", "ignore")
    # Do not present a cut-off digit as a complete price.
    clipped = re.sub(r"[+\-−]?\d[\d,.]*$", "", clipped).rstrip()
    return clipped + "…"


class Lines:
    def __init__(self):
        self.parts = []
        self.entities = []
        self.length = 0

    def add(self, value, style=None, **attrs):
        if not value:
            return
        size = units(value)
        if style:
            self.entities.append(
                {"type": style, "offset": self.length, "length": size, **attrs}
            )
        self.parts.append(value)
        self.length += size

    def row(self, label, text, gap=False):
        self.add("\n\n" if gap else "\n")
        self.add(label, "bold")
        if text:
            self.add("　" + text)

    def finish(self, footer, url, topic):
        self.add("\n\n" + footer)
        if url and web_link(url) and len(url) <= 1800:
            self.add("  ·  ")
            self.add(tr("打开 X", "Open X") if topic == "x" else tr("来源链接", "Source"), "text_link", url=url)
        return Frame("".join(self.parts), self.entities)


def section(name, text):
    chunks = []
    # Every source byte is present on exactly one page, even across emoji and tables.
    encoded = text.encode("utf-16-le")
    cursor = 0
    while cursor < len(encoded):
        block = encoded[cursor : cursor + 6800].decode("utf-16-le", "ignore")
        if cursor + 6800 < len(encoded):
            for stop in ("\n", "。", "！", "？", "；", " "):
                i = block.rfind(stop, len(block) * 2 // 3)
                if i >= 0:
                    block = block[: i + 1]
                    break
        cursor += 2 * units(block)
        chunks.append(block)
    return Section(name, text, tuple(chunks or [""]))


def _timestamp(row):
    published = row["published"]
    stamp = datetime.fromtimestamp(published / 1000, BJT)
    footer = f"{stamp:%m-%d %H:%M:%S} " + tr("北京时间", "UTC+8")
    delay = (row.get("received") or published) - published
    if delay >= 300_000:
        minutes = delay // 60_000
        late = (
            f"{minutes} 分钟"
            if minutes < 60
            else f"{minutes // 60} 小时 {minutes % 60} 分钟"
        )
        footer += tr(f"  ·  {late}后入库", f"  ·  received {minutes}m later")
    return footer


def _priority(ai):
    def order(note):
        action = note.get("action")
        rank = (
            0
            if action in x_traders.ACTIONS[:7]
            else 1
            if action in ("交易计划", "条件观察")
            else 2
        )
        return rank, note.get("source") not in ("正文", "引用")

    return sorted(ai.get("observations") or [], key=order)


def _symbols(ai):
    links = ai.get("links") or {}
    direct = [n["symbol"] for n in _priority(ai) if n.get("symbol") in links]
    return tuple(dict.fromkeys([*direct, *links]))


def _notes(ai):
    notes = _priority(ai)
    lines = []
    for item in notes:
        instrument = item["symbol"].removesuffix("USDT") or item["instrument"]
        direction = item["side"] if item["side"] != "未说明" else ""
        text = " · ".join(
            part
            for part in (term(item["actor"]), instrument, term(item["action"]), term(direction))
            if part
        )
        lines.append((item["source"], text, item["evidence"]))
    return lines


def _highlights(i, text, notes):
    proof = next((line for source, _, line in notes if source == f"图{i}"), None)
    if proof:
        return compact(proof, 72)
    candidates = [s for raw in text.splitlines() if (s := compact(raw, 72))]

    def weight(s):
        key = re.search(
            r"多单|空单|入场|止损|止盈|仓位|平仓|方向|挂单|均价|持仓|风险|做多|做空|long|short|entry|target",
            s,
            re.IGNORECASE,
        )
        return (
            3 * bool(key)
            + 2 * bool(re.search(r"\d", s))
            + bool(re.search(r"[a-zA-Z]{2,8}|\w{6,}", s))
            + bool(len(s) >= 8)
        )

    return max(candidates, key=weight, default=tr("未识别到清晰文字", "No legible text"))


def _x(home, sections, row, ai):
    title = row["title"]
    quote = ai.get("quote") or {}
    images = ai.get("transcripts") or []
    notes = _notes(ai)
    sections["source"] = section(tr("作者原帖", "Original post"), title)
    summary = ai.get("summary")
    if not x_traders.backed_summary(summary, (title, quote.get("text") or "", *images)):
        summary = None
    original = compact(title, 158)
    primary = compact(summary, 160) if summary else original
    home.add("\n\n")
    if summary and primary != original:
        home.add(tr("AI 整理　", "AI summary  "), "bold")
    home.add(primary or (tr("图片帖，见下方逐图转录", "See image transcripts below") if images else tr("请展开作者原帖", "Open the original post")))
    if summary and original and original not in primary and primary not in original:
        home.row(tr("原话", "Original"), compact(title, 86), gap=True)
    if quote.get("text"):
        handle = compact(quote.get("author"), 28)
        label = tr("引用","Quote") + (" @" + handle if handle else "")
        home.row(label, compact(quote["text"], 65) or tr("见引用原文", "See quote"))
        sections["quote"] = section(label, quote["text"])
    if notes:
        sections["basis"] = section(
            tr("交易明细", "Trade details"),
            "\n\n".join(
                f"{label}  ·  {term(source)}\n{proof}" for source, label, proof in notes
            ),
        )
    # Navigation survives an X review that finds no fills or positions.
    # The provenance label keeps passive mentions out of the action list.
    routes = ai.get("chart_sources") or {}
    symbols = _symbols(ai)
    bases = [s.removesuffix("USDT") for s in symbols if s not in routes]
    if bases:
        home.row(tr("合约", "Contracts"), compact("  /  ".join(bases), 70), gap=True)
    grouped = {}
    for s in symbols:
        if s in routes:
            grouped.setdefault(routes[s], []).append(s.removesuffix("USDT"))
    if grouped:
        line = "  ·  ".join(term(k) + " " + " / ".join(v) for k,v in grouped.items())
        home.row(tr("看图", "Images"), compact(line, 98), gap=not bases)
    seen = set()
    for i, text in enumerate(images, 1):
        sections[f"img{i}"] = section(tr(f"图 {i} · 文字转录", f"Image {i} · Transcript"), text)
        snippet = compact(_highlights(i, text, notes), 52 if len(images) > 2 else 72)
        if snippet and snippet not in seen and snippet not in primary:
            seen.add(snippet)
            home.row(tr(f"图 {i}", f"Image {i}"), snippet)
    if row.get("ai_pending"):
        home.row(tr("处理中", "Processing"), tr("图片与关联信息完成后会更新本条", "Images and contract links will be added here."))
    elif ai.get("summary_omitted"):
        home.row(tr("核对提示", "Note"), tr("摘要未通过核对，以上保留原文摘录", "Summary unavailable. Original excerpt shown."))


def _news(home, sections, row, ai):
    title, detail = row["title"], row.get("body") or ""
    source = (
        detail
        if title in detail
        else title
        if detail in title
        else title + "\n\n" + detail
    )
    sections["source"] = section(tr("新闻原文", "Full story"), source)
    summary = (
        ai.get("summary")
        if ai.get("summary_basis") in (title, detail)
        or (ai.get("summary_basis") and ai["summary_basis"] in source)
        else None
    )
    headline = compact(summary or title, 180)
    home.add("\n\n")
    home.add(headline, "bold")
    basis = []
    if summary and ai.get("summary_basis"):
        basis.append(tr("摘要原文\n", "Summary source\n") + ai["summary_basis"])
    reason = compact(ai.get("reason"), 100)
    if reason and reason not in headline:
        home.row(tr("看点", "Key point"), reason, gap=True)
    if ai.get("reason"):
        basis.append(tr("重要性依据\n", "Score rationale\n") + ai["reason"])
    symbols = list(ai.get("links") or {})
    for i, symbol in enumerate(symbols):
        name = symbol.removesuffix("USDT")
        impact = (ai.get("impacts") or {}).get(symbol) or {}
        direction = term(impact.get("direction")) or tr("相关", "Related")
        why = impact.get("reason") or ai["links"][symbol]
        proof = (ai.get("evidence") or {}).get(symbol)
        if i < 3:
            home.row(f"{name} · {direction}", compact(why, 75), gap=i == 0)
        basis.append(
            "\n".join(
                dict.fromkeys(
                    x
                    for x in (
                        f"{name} · {direction}",
                        ai["links"][symbol],
                        why,
                        tr("关联路径　", "Link  ·  ") + impact["path"] if impact.get("path") else "",
                        tr("变化依据　", "Driver  ·  ") + impact["driver"] if impact.get("driver") else "",
                        tr("待核实　", "Unverified  ·  ") + impact["caveat"] if impact.get("caveat") else "",
                        tr("另一处原文　", "Other excerpt  ·  ") + impact["peer_evidence"]
                        if impact.get("peer_evidence")
                        else "",
                        tr("原文　", "Source  ·  ") + proof if proof else None,
                    )
                    if x
                )
            )
        )
    if len(symbols) > 3:
        home.add(tr(f"\n另有 {len(symbols) - 3} 个关联，见研判依据", f"\nSee analysis for {len(symbols)-3} more links"))
    if not symbols and ai.get("impact_model"):
        home.row(tr("合约", "Contracts"), tr("缺少直接关联证据", "No direct link found"))
    quality = ai.get("quality") or {}
    if scores := quality.get("scores"):
        basis.append(tr("两次重要性判断　", "Relevance scores  ·  ") + " / ".join(map(str, scores)))
    if quality.get("capped"):
        basis.append(quality["capped"])
    if ai.get("confidence") is not None:
        basis.append(tr(f"评级置信度 {ai['confidence']}/100，不能解读为价格方向概率。", f"Rating confidence {ai['confidence']}/100. This does not measure price direction."))
    if ai.get("impact_model"):
        basis.append(tr("关联分析　", "Analysis  ·  ") + ai["impact_model"])
    if basis:
        sections["basis"] = section(tr("研判依据", "Analysis"), "\n\n".join(basis))


def build(row, topic):
    if topic not in TOPICS:
        raise ValueError("invalid Telegram topic")
    ai = row.get("ai") or {}
    author = compact(row.get("author"), 38)
    if topic == "x":
        title = (
            "X"
            + (" · @" + author if author else "")
            + "  /  "
            + term(x_traders.CATEGORIES.get(ai.get("category"), tr("订阅动态", "Updates")))
        )
    else:
        if author == "金十数据":
            author = (
                tr("金十新闻", "Jin10 News")
                if row.get("post_id", "").startswith("jin10:news:")
                else tr("金十快讯", "Jin10 Wire")
            )
        title = "  /  ".join(
            part
            for part in (
                author or tr("新闻", "News"),
                term(ai.get("news_kind")),
                tr("重要度 ", "Score ") + f"{ai['score']}/5" if ai.get("score") else "",
            )
            if part
        )
    sections = {}
    home = Lines()
    home.add(title, "bold")
    (_x if topic == "x" else _news)(home, sections, row, ai)
    footer, url = _timestamp(row), row.get("url") or ""
    first = home.finish(footer, url, topic)
    return Article(topic, title, url, footer, _symbols(ai), first, sections)


def frame(article, key, index):
    if index < 0:
        raise ValueError("invalid article page")
    if key == "main" and index == 0:
        return article.home
    item = article.sections.get(key)
    if not item or index >= len(item.pages):
        raise ValueError("invalid article page")
    page = Lines()
    page.add(article.title, "bold")
    page.add("\n")
    page.add(item.name, "bold")
    if len(item.pages) > 1:
        page.add(f"  /  {index + 1} · {len(item.pages)}")
    page.add("\n\n" + item.pages[index])
    return page.finish(article.footer, article.url, article.topic)


def markup(sender, article, key="main", index=0):
    rows = []

    def button(title, section, page=0):
        return {"text": title, "callback_data": f"reader:{section}:{page}"}

    if key != "main":
        nav = []
        if index > 0:
            nav.append(button(tr("‹ 上页", "‹ Previous"), key, index - 1))
        nav.append(button(tr("返回要点", "Summary"), "main"))
        if index + 1 < len(article.sections[key].pages):
            nav.append(button(tr("下页 ›", "Next ›"), key, index + 1))
        rows.append(nav)
    available = [(k, s) for k, s in article.sections.items() if k != key]
    text = [button(s.name, k) for k, s in available if not k.startswith("img")]
    photos = [button(tr("图 ", "Image ") + k[3:], k) for k, _ in available if k.startswith("img")]
    if text:
        rows.append(text)
    if photos:
        rows.append(photos)
    if key == "main":
        charts = sender.button_markup(article.symbols)["inline_keyboard"]
        save = {"text": tr("收藏到终端", "Save to Atlas"), "callback_data": "reader:save"}
        if charts and charts[-1][0]["callback_data"] == "watch:pick":
            charts[-1] = [save, {"text": tr("重点监控", "Watch"), "callback_data": "watch:pick"}]
            rows.extend(charts)
        else:
            rows.extend(charts)
            rows.append([save])
    return {"inline_keyboard": rows}


@localized_job
def deliver(sender, row, topic):
    article = build(row, topic)
    return sender.send_text(
        article.home.text,
        entities=article.home.entities,
        topic=topic,
        markup=markup(sender, article),
    )


@localized_job
def edit(sender, row, topic, key="main", index=0):
    article = build(row, topic)
    show = frame(article, key, index)
    sender.edit_event(
        row["message_id"],
        show.text,
        article.symbols,
        topic=topic,
        entities=show.entities,
        markup=markup(sender, article, key, index),
    )
    return tr("要点", "Summary") if key == "main" else article.sections[key].name


def original(db, topic, message_id):
    table, source = TOPICS[topic]
    return db.execute(
        f"""SELECT q.post_id,q.message_id,e.author,e.published,e.received,e.title,e.url,a.result AS ai,
          CASE WHEN e.source='News' THEN a.detail END AS body,
          a.source IS NOT NULL AND a.result IS NULL AS ai_pending
          FROM {table} q JOIN event_items e ON e.source=%s AND e.external_id=q.post_id
          LEFT JOIN event_ai a USING(source,external_id)
          WHERE q.message_id=%s AND q.state='accepted'""",
        (source, message_id),
    ).fetchone()


def save(db, topic, row, ts):
    changed = db.execute(
        """INSERT INTO reader_marks(source,external_id,revision,saved,updated)
           VALUES(%s,%s,1,true,%s)
           ON CONFLICT (source,external_id) DO UPDATE SET saved=true,
              updated=excluded.updated,revision=reader_marks.revision+1
           WHERE NOT reader_marks.saved RETURNING revision""",
        (TOPICS[topic][1], row["post_id"], ts),
    ).fetchone()
    return tr("已收藏到信息中心", "Saved to News") if changed else tr("已在终端收藏中", "Already saved")
