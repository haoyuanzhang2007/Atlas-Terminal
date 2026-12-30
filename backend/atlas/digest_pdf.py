"""Printable bilingual market brief with embedded CJK glyphs and source links."""

import re
from datetime import datetime
from io import BytesIO
from urllib.parse import urlsplit
from xml.sax.saxutils import escape, quoteattr

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .language import current, term, tr
from .digest_chart import CandlePanel
from .digest_data import BJ, NY, clock
from .market import INSTRUMENTS

FONT = "AtlasChinese"
INK = "#192C32"
ACCENT = "#16685B"
MUTED = "#475F65"
FONT_PATH = "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"


def render(e, brief, title):
    if FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT, FONT_PATH, subfontIndex=0))
    styles = {}
    for key, size, line, color, space in [
        ("title", 28, 39, INK, 8),
        ("section", 20, 29, INK, 10),
        ("head", 13, 21, ACCENT, 3),
        ("body", 11, 17, INK, 6),
        ("note", 9, 14, MUTED, 6),
        ("lead", 14, 22, INK, 14),
    ]:
        styles[key] = ParagraphStyle(
            key,
            fontName=FONT,
            fontSize=size,
            leading=line,
            textColor=color,
            spaceAfter=space,
            wordWrap=tr("CJK", "LTR"),
        )

    def p(s, kind="body"):
        return Paragraph(escape(str(s)), styles[kind])

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=44,
        rightMargin=44,
        topMargin=58,
        bottomMargin=48,
        title=title,
        author="Atlas",
    )
    start, end = e["start"], e["cutoff"]
    labels = {r["id"]: r for r in e["news"]}

    def source_line(ref):
        name = ("X @" if ref.get("channel") == "X" else "") + ref["source"].lstrip("@")
        line = f"{ref['time']} ET　·　{name}"
        if ref.get("late"):
            line += f"　·　{ref['available']} ET {tr('收录','received')}"
        return line

    story = [
        p(title, "title"),
        p(
            f"{datetime.fromtimestamp(end / 1000, NY).year}　{tr('观察窗口','Window')} {clock(start)} – {clock(end)} ET　·　{tr('Binance 永续合约','Binance perpetuals')}",
            "note",
        ),
        p(brief.lead, "lead"),
    ]
    fresh = [r for r in e["markets"] if r["fresh"] and r["change"] is not None]
    up = sum(r["change"] > 0 for r in fresh)
    down = sum(r["change"] < 0 for r in fresh)
    coverage = f"上涨 {up}　下跌 {down}　持平 {len(fresh) - up - down}　不可比 {len(e['markets']) - len(fresh)}"
    positive = max(
        (r for r in fresh if r["change"] > 0), key=lambda r: r["change"], default=None
    )
    negative = min(
        (r for r in fresh if r["change"] < 0), key=lambda r: r["change"], default=None
    )

    if current() == "en":
        coverage = f"Up {up} · Down {down} · Flat {len(fresh)-up-down} · N/A {len(e['markets'])-len(fresh)}"

    def mover(row):
        return (
            "—" if not row else f"{row['symbol'].removesuffix('USDT')}  {row['change']:+.2f}%"
        )

    breadth = Table(
        [
            [tr("上涨 / 下跌", "Up / down"), tr("领涨", "Leader"), tr("领跌", "Laggard")],
            [f"{up}  /  {down}", mover(positive), mover(negative)],
        ],
        colWidths=[128, 184, 184],
        hAlign="LEFT",
    )
    breadth.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT),
                ("FONTSIZE", (0, 0), (-1, 0), 10),
                ("FONTSIZE", (0, 1), (-1, 1), 14),
                ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor(MUTED)),
                ("TEXTCOLOR", (1, 1), (1, 1), colors.HexColor(ACCENT)),
                ("TEXTCOLOR", (2, 1), (2, 1), colors.HexColor("#A53D39")),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EFF5F4")),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("TOPPADDING", (0, 1), (-1, 1), 9),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 13),
            ]
        )
    )
    story.extend(
        [
            breadth,
            Spacer(1, 6),
            p(coverage + tr("　/　缺少可比价格的合约不参与排名", " / Contracts without comparable prices are excluded"), "note"),
            Spacer(1, 6),
        ]
    )
    if brief.news:
        story.append(p(tr("01     重点消息", "01     Key news"), "head"))
        for r in brief.news[:3]:
            ref = labels[r.id]
            story.append(KeepTogether([p(r.headline), p(source_line(ref), "note")]))
    if brief.outlook:
        story.append(Spacer(1, 5))
        heading = tr("02     开盘观察清单", "02     Opening watchlist") if brief.news else tr("01     开盘观察清单", "01     Opening watchlist")
        story += [p(heading, "head")]
        for item in brief.outlook:
            label = item.symbol.removesuffix('USDT')
            card = Table(
                [
                    [
                        p(f"{label}　{term(item.bias)}", "head"),
                        [
                            p(tr("确认　", "Confirm  ·  ") + item.confirm),
                            p(tr("失效　", "Invalidation  ·  ") + item.invalidation, "note"),
                        ],
                    ]
                ],
                colWidths=[138, 358],
                hAlign="LEFT",
            )
            card.setStyle(
                TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 9),
                        ("LINEABOVE", (0, 0), (-1, 0), 0.5, colors.HexColor("#BCD2CC")),
                        ("LEFTPADDING", (0, 0), (0, -1), 0),
                    ]
                )
            )
            story.append(card)
    story += [Spacer(1, 8)]
    if brief.news:
        story += [PageBreak(), p(tr("关键消息与传导路径", "Key stories and market impact"), "section")]
    for index, item in enumerate(brief.news, 1):
        source = labels[item.id]
        ref = escape(source_line(source))
        url = source.get("url") or ""
        try:
            parsed = urlsplit(url)
            safe = (
                parsed.scheme in ("http", "https")
                and parsed.hostname
                and not parsed.username
                and len(url) < 1800
            )
        except ValueError:
            safe = False
        if safe:
            ref += f'　<link href={quoteattr(url)} color="{ACCENT}">{tr("查看原文","Source")} ↗</link>'
        story.append(
            KeepTogether(
                [
                    p(f"{index:02}    {item.headline}", "head"),
                    p(re.sub(r"\s*原文[：:]\s*https?://\S+$", "", item.impact)),
                    Paragraph(ref, styles["note"]),
                    Spacer(1, 6),
                ]
            )
        )
    if not brief.news:
        story.append(p(tr("本窗口没有可核实且与开盘判断相关的消息。", "No verified stories relevant to the open during this window."), "note"))
    if brief.news:
        story.append(
            p(tr("新闻与合约变化窗口", "News and price window") + f"　{clock(start)} – {clock(end)} ET", "note")
        )
    if e.get("agenda"):
        story.extend([Spacer(1, 10), p(tr("未来 24 小时　/　待公布", "Next 24 hours / Upcoming releases"), "head")])
        for event in e["agenda"][:4]:
            story.append(
                KeepTogether(
                    [
                        p(event["title"]),
                        p(
                            f"{event['time']} ET    /    {clock(event['scheduled'], BJ)} UTC+8　·　{event['source']}",
                            "note",
                        ),
                    ]
                )
            )
        story.append(p(tr("日程以截稿时已知的计划为准，时间和内容仍可能调整。", "Schedule as of publication. Times and details may change."), "note"))
    story += [PageBreak(), p(tr("合约异动", "Contract moves"), "section"), p(brief.moves, "lead")]

    def number(value, fmt):
        return "—" if value is None else format(value, fmt)

    table = [[tr("Binance 永续", "Binance perps"), tr("最新价¹", "Last¹"), tr("窗口 %", "Move %"), tr("1小时 %", "1h %"), tr("量比", "RVOL"), tr("持仓 %", "OI %")]]
    for row in e["markets"]:
        symbol = row["symbol"].removesuffix('USDT')
        table.append(
            [
                symbol,
                number(row["price"], ",.7g") + ("" if row["fresh"] else "*"),
                number(row["change"], "+.2f"),
                number(row["hour"], "+.2f"),
                number(row["vol_ratio"], ".2f"),
                number(row["oi_hour"], "+.2f"),
            ]
        )
    grid = Table(table, colWidths=[99, 91, 79, 79, 60, 83], repeatRows=1, hAlign="LEFT")
    grid.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor(INK)),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E7F1ED")),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F5F8F7")],
                ),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    colors_by_sign = []
    for i, row in enumerate(e["markets"], 1):
        for j, key in ((2, "change"), (3, "hour"), (5, "oi_hour")):
            if row[key]:
                color = ACCENT if row[key] > 0 else "#A53D39"
                colors_by_sign.append(
                    ("TEXTCOLOR", (j, i), (j, i), colors.HexColor(color))
                )
    grid.setStyle(TableStyle(colors_by_sign))
    story += [
        grid,
        Spacer(1, 10),
        p(
            tr("¹ USDT 计价，取已收盘分钟线。* 表示报价陈旧。量比为最近一小时与前一小时成交量之比，持仓为近一小时总持仓数量变化。缺少可比数据以横线标示。", "¹ USDT prices from closed minute bars. * Stale quote. RVOL compares the last hour with the previous hour. OI is the hourly change in open interest. A dash indicates unavailable data."),
            "note",
        ),
    ]
    for r in brief.outlook:
        label = INSTRUMENTS[r.symbol].get("base_alias", r.symbol.removesuffix('USDT'))
        if current() == "en":
            label = r.symbol.removesuffix("USDT")
        bars = e["candles"][r.symbol]["5m"]
        n = sum(b is not None for b in bars)
        closed = [b for b in bars if b]
        story += [
            PageBreak(),
            p(f"{label}　/　{term(r.bias)}", "title"),
            p(f"{r.symbol}　·　{tr('纽约 09:30–10:00 ET 相对开盘的方向', '09:30–10:00 ET vs. open')}", "note"),
            p(r.reason, "body"),
            p(tr("近三小时 · 5 分钟 K 线", "Last three hours · 5m candles"), "head"),
        ]
        if n:
            high = max(closed, key=lambda b: b["h"])
            low = min(closed, key=lambda b: b["l"])
            story.extend(
                [
                    p(
                        f"{tr('区间高','High')} {high['h']:,.7g}　{high['time'][-5:]} ET　　 {tr('区间低','Low')} {low['l']:,.7g}　{low['time'][-5:]} ET　　 {tr('末根收','Close')} {closed[-1]['c']:,.7g}",
                        "note",
                    ),
                    CandlePanel(bars),
                    p(
                        tr(f"Binance　·　价格 USDT / 下栏成交量（基础资产）　·　绿涨棕跌　·　纽约时间　·　完整 {n}/36 根", f"Binance · USDT / volume in base units · Green up, brown down · ET · {n}/36 bars"),
                        "note",
                    ),
                ]
            )
        else:
            story.append(p(tr("本窗口缺少完整的 5 分钟 K 线。", "No complete 5m candles in this window."), "note"))
        story += [
            p(tr("短线结构与小时线", "Short-term and hourly structure"), "head"),
            p(r.technical),
            p(tr("消息如何影响判断", "News and outlook"), "head"),
            p(r.catalyst),
            KeepTogether(
                [
                    p(tr("开盘后看什么", "What to watch at the open"), "head"),
                    p(tr("确认　", "Confirm  ·  ") + r.confirm),
                    p(tr("失效　", "Invalidation  ·  ") + r.invalidation),
                ]
            ),
        ]
    if not brief.outlook:
        story.append(p(tr("服务端尚无已同步的桌面星标合约。", "No favorites have synced to the server yet.")))

    def frame(canvas, doc):
        w, h = A4
        canvas.setFillColor(colors.HexColor(ACCENT))
        canvas.setFont("Helvetica-Bold", 10)
        canvas.drawString(44, h - 34, "ATLAS   /   MARKET INTELLIGENCE")
        canvas.drawRightString(
            w - 44, h - 34, f"{clock(end)} ET    /    {clock(end, BJ)} BJT"
        )
        canvas.setStrokeColor(colors.HexColor("#BACEC8"))
        canvas.line(44, h - 43, w - 44, h - 43)
        canvas.setFont(FONT, 8)
        canvas.drawString(
            44,
            28,
            tr("Atlas  ·  合成数据演示   /   仅供排版验收", "Atlas · Synthetic data / Layout preview")
            if "合成样例" in title
            else tr("Atlas  ·  Binance 永续合约   /   Market Brief", "Atlas · Binance perpetuals / Market brief"),
        )
        canvas.drawRightString(w - 44, 28, str(doc.page))

    doc.build(story, onFirstPage=frame, onLaterPages=frame)
    return buf.getvalue()
