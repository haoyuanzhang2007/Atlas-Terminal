"""Owner-only publication history. Historical files are read as published, never re-rated."""

import re
from functools import lru_cache
from io import BytesIO
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response

from . import reader
from .digest_data import aggregate
from .market import MINUTE, SYMBOLS
from .reader_pool import read as read_info
from .store import connect

router = APIRouter(prefix="/digests")
EDITION = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}-(early|open)$"
Key = Annotated[str, Path(pattern=EDITION, max_length=18)]
LIMIT = 30
HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


def public_report(evidence, brief):
    """Allowlist only the finished brief, never the full source pack or raw account data."""
    sources = {r["id"]: r for r in evidence["news"]}
    news = []
    for item in brief.news:
        data = item.model_dump()
        ref = sources[item.id]
        for key in (
            "source",
            "channel",
            "time",
            "available",
            "late",
            "published",
            "kind",
            "importance",
            "external_id",
        ):
            if key in ref:
                data[key] = ref[key]
        url = ref.get("url") or ""
        try:
            parsed = urlsplit(url)
            if (
                parsed.scheme in {"https", "http"}
                and parsed.hostname
                and not parsed.username
                and len(url) < 1800
            ):
                data["url"] = url
        except ValueError:
            pass
        news.append(data)
    return {
        "version": 1,
        "start": evidence["start"],
        "lead": brief.lead,
        "moves": brief.moves,
        "news": news,
        "agenda": evidence.get("agenda", []),
        "charts": {
            r.symbol: evidence["candles"][r.symbol]["5m"]
            for r in brief.outlook
            if r.symbol in evidence.get("candles", {})
        },
        "outlook": [x.model_dump() for x in brief.outlook],
        "markets": [
            {
                key: r.get(key)
                for key in (
                    "symbol",
                    "fresh",
                    "price",
                    "asof",
                    "change",
                    "hour",
                    "vol_ratio",
                    "oi_hour",
                )
            }
            for r in evidence["markets"]
        ],
    }


def _clean(text):
    # Keep every word. Remove only the wrapping inserted for the original page width.
    return re.sub(r"(?<=[a-zA-Z])\n(?=[a-zA-Z])", " ", text).replace("\n", "").strip()


def _page(page):
    # Atlas' pre-archive ReportLab layout used separate transformation matrices
    # for paragraphs and one common matrix plus individual text offsets for tables.
    blocks = []
    table = []
    previous = None
    styles = {
        28: "title",
        20: "section",
        14: "lead",
        13: "heading",
        11: "text",
        9: "note",
    }

    def visit(text, cm, tm, font, size):
        nonlocal previous
        points = round(size)
        if points <= 8 or not text.strip() or (cm[4] == 0 and cm[5] == 0):
            return
        pos = (points, round(cm[4], 1), round(cm[5], 1))
        if points == 10:
            if previous != pos:
                blocks.append({"kind": "grid", "rows": []})
                table.clear()
            cell = round(tm[4], 1), round(tm[5], 1)
            if not table or cell[1] != table[-1][1]:
                blocks[-1]["rows"].append([])
            if table and cell == table[-1]:
                blocks[-1]["rows"][-1][-1] += _clean(text)
            else:
                blocks[-1]["rows"][-1].append(_clean(text))
            table.append(cell)
        else:
            if previous != pos:
                blocks.append({"kind": styles.get(points, "text"), "text": ""})
            blocks[-1]["text"] += text
        previous = pos

    page.extract_text(visitor_text=visit)
    for item in blocks:
        if "text" in item:
            item["text"] = _clean(item["text"])
        else:
            rows = item["rows"]
            # Prefer unaligned text over shifting a column under the wrong header.
            if not rows or not all(len(row) == 6 for row in rows):
                item.clear()
                item.update(kind="note", text="合约表格请查看本期 PDF 原件。")
    return blocks


@lru_cache(maxsize=6)
def extract(body):
    """Only read bounded internal exports, no uploads, file names, links or scripts."""
    if not body.startswith(b"%PDF-") or len(body) > 2_000_000:
        return []
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        doc = PdfReader(BytesIO(body), strict=True)
        if doc.is_encrypted or not 1 <= len(doc.pages) <= 40:
            return []
        pages = []
        for n, page in enumerate(doc.pages, 1):
            blocks = _page(page)
            if blocks:
                pages.append({"number": n, "blocks": blocks})
        return pages if len(str(pages)) <= 160000 else []
    except (
        PyPdfError,
        OSError,
        TypeError,
        ValueError,
        IndexError,
        OverflowError,
        KeyError,
        RecursionError,
    ):
        # Older files that don't follow the layout remain available verbatim.
        return []


def _access(req, demo):
    reader.owner(req)
    reader.available(demo)


@router.get("")
def editions(
    req: Request,
    response: Response,
    before: Annotated[int, Query(ge=0, le=4102444800000)] = 4102444800000,
    demo: bool = False,
    opening: bool = False,
):
    _access(req, demo)
    response.headers.update(HEADERS)
    with read_info(connect) as db:
        rows = db.execute(
            """SELECT id,cutoff,state,octet_length(pdf) AS bytes,
                    report IS NOT NULL AS structured
              FROM daily_digests WHERE id ~ %s AND cutoff < %s ORDER BY cutoff DESC LIMIT %s""",
            (EDITION, before, LIMIT + 1),
        ).fetchall()
        first = _selected(db, rows[0]["id"]) if rows and opening else None
    result = {
        "items": rows[:LIMIT],
        "next": rows[LIMIT - 1]["cutoff"] if len(rows) > LIMIT else None,
    }
    if opening:
        result["opening"] = _present(first) if first else None
    return result


def chart_history(db, pages, cutoff):
    # Legacy reports saved their chart only as a vector drawing. Reconstruct
    # the same closed-bar window, preserving holes and excluding later repairs.
    names = {
        symbol
        for page in pages
        for block in page["blocks"][:3]
        if block["kind"] == "note"
        for symbol in SYMBOLS
        if block.get("text", "").startswith(symbol)
    }
    if not names:
        return {}
    end = cutoff // (5 * MINUTE) * (5 * MINUTE)
    rows = db.execute(
        """SELECT symbol,ts,o,h,l,c,vol FROM candles
            WHERE symbol=ANY(%s) AND closed AND ts>=%s AND ts<%s AND received<=%s
            ORDER BY symbol,ts""",
        (sorted(names), end - 180 * MINUTE, end, cutoff),
    ).fetchall()
    groups = {s: [] for s in names}
    for row in rows:
        groups[row["symbol"]].append(row)
    return {s: aggregate(group, cutoff, 5, 36) for s, group in groups.items() if group}


def _selected(db, key):
    return db.execute(
        """SELECT id,cutoff,state,caption,report,
                   CASE WHEN report IS NULL THEN pdf END AS old_pdf
             FROM daily_digests WHERE id=%s""",
        (key,),
    ).fetchone()


def _present(item):
    # Release the database session before decoding a historical PDF.
    pdf = item.pop("old_pdf")
    if pdf:
        item["pages"] = extract(bytes(pdf))
        if item["pages"]:
            with read_info(connect) as db:
                item["charts"] = chart_history(db, item["pages"], item["cutoff"])
    return item


@router.get("/{key}")
def issue(key: Key, req: Request, response: Response, demo: bool = False):
    _access(req, demo)
    response.headers.update(HEADERS)
    with read_info(connect) as db:
        item = _selected(db, key)
    if not item:
        raise HTTPException(404, "该期简报尚未生成")
    return _present(item)


@router.get("/{key}/pdf")
def original(key: Key, req: Request, demo: bool = False):
    _access(req, demo)
    with read_info(connect) as db:
        row = db.execute("SELECT pdf FROM daily_digests WHERE id=%s", (key,)).fetchone()
    if not row or not bytes(row["pdf"]).startswith(b"%PDF-"):
        raise HTTPException(404, "本期 PDF 未保存")
    return Response(
        bytes(row["pdf"]),
        media_type="application/pdf",
        headers=HEADERS
        | {"Content-Disposition": f'attachment; filename="Atlas-{key}.pdf"'},
    )
