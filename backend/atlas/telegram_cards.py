"""Short Telegram cards. Style only generated labels, never parse source posts as HTML."""

import re
from urllib.parse import urlsplit

from .language import current, localized_job, tr
from .telegram_reader import Lines, compact, units

TERMINAL = re.compile(
    r"(?:本机终端 )?(http://127\.0\.0\.1:8780/chart/\?symbol=[A-Z0-9-]+)"
)
PRIVATE_MARKER = re.compile(r"\ue200(?:cite|navlist)\ue202[^\ue201\n]*\ue201")


@localized_job
def market_card(detail, caption):
    card = Lines()
    link = None
    from .alert_language import english_alert

    localize = english_alert if current() == "en" else lambda value: value
    rows = detail.splitlines()
    card.add(localize(rows[0]) if rows else tr("行情提醒", "Market alert"), "bold")
    for line in rows[1:]:
        if found := TERMINAL.fullmatch(line):
            link = found[1]
            continue
        if line.startswith(("同窗未跟随", "候选区间", "观察", "若")):
            card.add("\n")
        card.add("\n")
        if line.startswith("同窗未跟随"):
            card.add(localize(line), "bold")
        else:
            card.add(localize(line))
    card.add("\n\n")
    head, _, body = localize(caption).partition("\n")
    card.add(head, "bold")
    if body:
        card.add("\n" + body)
    if link:
        card.add("\n")
        card.add(tr("在本机终端查看 K 线", "Open chart in Atlas"), "text_link", url=link)
    return "".join(card.parts), card.entities


def _safe_source(url):
    if (
        not isinstance(url, str)
        or len(url) > 1700
        or re.search(r"[\x00-\x20\\<>\x7f]", url)
    ):
        return None
    try:
        parts = urlsplit(url)
        if (
            not parts.hostname
            or parts.username is not None
            or parts.scheme not in {"https", "http"}
        ):
            return None
        host = parts.hostname.removeprefix("www.")
        if not re.fullmatch(r"[a-z0-9.-]{1,110}", host):
            return None
        return host, url.replace("(", "%28").replace(")", "%29")
    except ValueError:
        return None


def cited_answer(output):
    paragraphs = []
    used = set()
    for message in output:
        if message.get("type") != "message":
            continue
        for part in message.get("content", []):
            if part.get("type") != "output_text":
                continue
            text = PRIVATE_MARKER.sub("", part.get("text", "")).strip()
            if not text:
                continue
            insertions = {}
            for annotation in part.get("annotations") or ():
                if annotation.get("type") != "url_citation":
                    continue
                link = _safe_source(annotation.get("url"))
                if (
                    not link
                    or link[1] in used
                    or len(used) >= 8
                    or "](" + link[1] + ")" in text
                ):
                    continue
                used.add(link[1])
                end = annotation.get("end_index")
                # Use the paragraph boundary to avoid splitting Markdown or a number.
                position = -1
                if (
                    type(end) is int
                    and 0 < end <= len(text)
                    and text == part.get("text")
                ):
                    position = text.find("\n", end)
                if position < 0:
                    position = len(text)
                insertions.setdefault(position, []).append(f"[{link[0]}]({link[1]})")
            for index in sorted(insertions, reverse=True):
                text = (
                    text[:index] + "  " + " · ".join(insertions[index]) + text[index:]
                )
            paragraphs.append(text)
    return "\n\n".join(paragraphs)


@localized_job
def long_answer_caption(text, entities):
    # Entire answer and all citations remain in the one attached document.
    card = Lines()
    card.add(tr("行情 AI · 研究摘要", "Market AI · Research"), "bold")
    remaining = 650
    picked = []
    for line in text.splitlines():
        if not line.strip():
            continue
        line = line.strip()
        if units(line) > remaining:
            if remaining >= 150 and len(picked) < 2:
                picked.append(compact(line, remaining))
            break
        picked.append(line)
        remaining -= units(line) + 1
        if len(picked) >= 5:
            break
    if picked:
        card.add("\n\n" + "\n".join(picked))
    used = set()
    for cite in entities:
        if cite["type"] != "text_link" or not (link := _safe_source(cite.get("url"))):
            continue
        host, url = link
        if host in used or len(host) > 55:
            continue
        card.add(tr("\n\n来源　", "\n\nSources  ") if not used else "  ·  ")
        card.add(host, "text_link", url=url)
        used.add(host)
        if len(used) == 3:
            break
    card.add(tr("\n\n完整分析、适用条件和依据见附件。", "\n\nFull analysis and sources in the attachment."))
    return "".join(card.parts), card.entities
