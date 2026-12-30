"""Build a fresh market context for the global desk and legacy scoped questions."""

import hashlib
import hmac
import json
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
import psycopg
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, UUID4

from .alert_language import english_alert
from .language import quote_status, read_language, term, using_language
from .chart_structure import FRAME_MS, LAYERS, chart_structure
from . import entry_timing, insights
from .market import INSTRUMENTS, LIMIT_MS, MarketSymbol, now
from .personal import position_context, account_view, require_local
from .reasoning import analysis_timeout
from .store import connect

router = APIRouter(prefix="/assistant")
BEIJING = ZoneInfo("Asia/Shanghai")


class Message(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=6000)


class Question(BaseModel):
    global_desk: bool = False
    prepare_trade: bool = False
    active_symbol: MarketSymbol | None = None
    conversation: UUID4 | Literal["new"] | None = None
    chart_frame: Literal["1s","1m","5m","15m","1h","4h","1d"] | None = None
    include_position: bool = False
    position_scope: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    manage_alerts: bool = False
    effort: str | None = Field(default=None, max_length=32)
    web_search: bool = True
    symbol: MarketSymbol | None = None
    question: str = Field(min_length=1, max_length=3000)
    history: list[Message] = Field(default_factory=list, max_length=8)
    model: str | None = Field(default=None, max_length=120)


def bridge(method, path, timeout=155, **kwargs):
    try:
        response = httpx.request(
            method,
            "http://codex-assistant:8001/" + path,
            timeout=httpx.Timeout(timeout, connect=4),
            **kwargs,
        )
        data = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "服务端 Codex 服务暂不可用") from None
    if not response.is_success:
        raise HTTPException(
            response.status_code, data.get("detail", "Codex 服务暂不可用")
        )
    return data


@router.get("/models")
def models(response: Response):
    # Only the isolated Codex adapter can invalidate a list on login changes.
    response.headers["Cache-Control"] = "private, no-store"
    return bridge("GET", "models", timeout=15)


def snapshot(symbol):
    from .api import candles
    from .status import MODE

    if MODE != "binance":
        raise HTTPException(503, "行情助手需要 Binance 实盘数据")
    with connect() as db:
        channels = {
            r["name"]: {"ts": r["ts"], **r["payload"]}
            for r in db.execute(
                "SELECT name,ts,payload FROM channels WHERE symbol=%s AND name=ANY(%s)",
                (symbol, ["tickers", "mark-price", "funding-rate", "open-interest"]),
            )
        }
        entry_at = now()
        inputs = entry_timing.read_inputs(db, symbol, entry_at)
        timing = entry_timing.assess(symbol, *inputs, entry_at)
        depth = db.execute(
            "SELECT book FROM market_depth WHERE symbol=%s", (symbol,)
        ).fetchone()
        events = db.execute(
            """WITH ranked AS (
                 SELECT e.source, left(e.title,1000) AS title, e.url, e.author, e.published,
                    a.result->'impacts'->%s::text AS impact, a.result->'links'->>%s AS relation,
                    a.result->>'score' AS importance,
                    row_number() OVER (PARTITION BY e.source ORDER BY e.published DESC,e.external_id) AS n
                 FROM event_items e JOIN event_ai a USING(source,external_id)
                 WHERE a.result->'links' ? %s::text AND e.published BETWEEN %s AND %s
               ) SELECT source,title,url,author,published,impact,relation,importance FROM ranked
                 WHERE n<=5 ORDER BY published DESC,title""",
            (symbol, symbol, symbol, now() - 7 * 86400000, now()),
        ).fetchall()
    for event in events:
        event["北京时间"] = datetime.fromtimestamp(
            event["published"] / 1000, BEIJING
        ).strftime("%Y-%m-%d %H:%M")
    frames = {}
    for frame in ("5m", "15m", "1h"):
        data = candles(symbol, frame, 16)
        frames[frame] = {
            "bars": [
                {k: row.get(k) for k in ("ts", "o", "h", "l", "c", "vol", "closed")}
                for row in data["bars"]
            ],
            "indicators": data["indicators"],
        }
    at = now()
    book = depth["book"] if depth else {}
    quote_age = at - channels.get("tickers", {}).get("ts", 0)
    clock = datetime.fromtimestamp(at / 1000, BEIJING).strftime("%Y-%m-%d %H:%M:%S")
    return {
        "source": "Binance",
        "symbol": symbol,
        "北京时间": clock,
        "at_ms": at,
        "报价状态": "及时"
        if 0 <= quote_age <= LIMIT_MS["tickers"]
        else "过期或缺失，仅供历史分析",
        "行情": channels,
        "盘口": {
            "ts": book.get("ts"),
            "asks": book.get("asks", [])[:5],
            "bids": book.get("bids", [])[:5],
        },
        "K线": frames,
        "15分钟入场择时": {"asof_ms": entry_at, **timing},
        "关联消息": events,
    }


def market_snapshot():
    from .status import MODE

    if MODE != "binance":
        raise HTTPException(503, "行情助手需要 Binance 实盘数据")
    at = now()
    clock = datetime.fromtimestamp(at / 1000, BEIJING).strftime("%Y-%m-%d %H:%M:%S")
    with connect() as db:
        quotes = {r["symbol"]: r for r in db.execute(
            "SELECT symbol,ts,payload FROM channels WHERE name='tickers' AND symbol=ANY(%s)",
            (list(INSTRUMENTS),),
        )}
        news = db.execute(
            """SELECT * FROM (
                 SELECT source,title,url,author,published,row_number() OVER (
                   PARTITION BY source ORDER BY published DESC,external_id) AS rank
                 FROM event_items WHERE source IN ('News','X') AND published BETWEEN %s AND %s
               ) items WHERE rank<=8 ORDER BY published DESC""",
            (at - 7 * 86400000, at),
        ).fetchall()
    markets = []
    for symbol, instrument in INSTRUMENTS.items():
        quote = quotes.get(symbol)
        recent = bool(quote and 0 <= at - quote["ts"] <= LIMIT_MS["tickers"])
        ticker = quote["payload"] if quote else {}
        markets.append(dict(symbol=symbol, 名称=instrument["name"], 最新价=ticker.get("last"),
                            过去24小时开盘价=ticker.get("open24h"), 报价及时=recent))
    for event in news:
        event["北京时间"] = datetime.fromtimestamp(event["published"] / 1000, BEIJING).strftime("%Y-%m-%d %H:%M")
    fresh = sum(m["报价及时"] for m in markets)
    return {"范围": "全市场概览", "source": "Binance", "北京时间": clock,
            "报价状态": f"{fresh}/{len(markets)} 个合约报价及时", "合约行情": markets,
            "关联消息": news}


def desk_scope(binding):
    return hashlib.sha256(f"atlas:global:{binding or 'unavailable'}".encode()).hexdigest()


@router.get("/history-access")
def history_access(req: Request, response: Response):
    """Key separation from account binding. Never persist a key on the browser."""
    require_local(req)
    response.headers["Cache-Control"] = "no-store"
    binding = account_view().get("history_binding")
    if not binding:
        return {"scope": None}
    return {
        "scope": desk_scope(binding),
        "key": hmac.digest(binding.encode(), b"atlas/desktop/session-history/v1", "sha256").hex(),
    }


@router.get("/context")
def public_context(symbol: MarketSymbol | None = None):
    return snapshot(symbol) if symbol else market_snapshot()


@router.get("/chart")
def structure(symbol: MarketSymbol, frame: str, layers: str = ",".join(LAYERS)):
    from .api import candles

    selected = list(dict.fromkeys(layers.split(",")))
    if frame not in FRAME_MS or set(selected) - set(LAYERS):
        raise HTTPException(422, "未知图表周期或标注类型")
    series = candles(symbol, frame, 128)
    return chart_structure(series, now(), selected)


@router.get("/chart-timing")
def chart_timing(symbol: MarketSymbol):
    """Refresh the chart's short-lived rules independently from model latency."""
    from .api import market_connection

    with market_connection() as db:
        at = now()
        minutes, seconds, quote = entry_timing.read_inputs(db, symbol, at)
    plans = entry_timing.assess(symbol, minutes, seconds, quote, at)
    expires = at + 3500
    if seconds:
        expires = min(expires, seconds[-1]["ts"] + 1000 + entry_timing.FRESH_MS)
    rows = []
    for side in entry_timing.SIDES:
        plan = plans[side]
        row = dict(direction=side, status=plan["status"], reason=plan["reason"])
        if plan["status"] == "入场候选":
            for key in (
                "entry_low",
                "entry_high",
                "invalidation",
                "reference_target",
                "trigger_at",
                "valid_until",
                "space_ratio",
                "quote",
            ):
                row[key] = plan[key]
        rows.append(row)
    return dict(symbol=symbol, asof_ms=at, expires_ms=expires, sides=rows)


def recheck_entry(answer, symbol, data, language="zh-CN"):
    initial = data.get("15分钟入场择时", {})
    sides = [s for s in entry_timing.SIDES if initial.get(s, {}).get("status") == "入场候选"]
    if not sides:
        return answer
    at = now()
    try:
        with connect() as db:
            plans = entry_timing.assess(symbol, *entry_timing.read_inputs(db, symbol, at), at)
    except psycopg.Error:
        if language == "en":
            return "Live check unavailable. Analysis uses the earlier snapshot.\n\n" + answer
        return "择时复核暂缺最新行情。以下是取数时的分析。\n\n" + answer
    notes = []
    with using_language(language):
        for side in sides:
            plan = plans[side]
            if plan["status"] == "入场候选":
                note = entry_timing.notification(symbol, plan, terminal_link=False)
                notes.append(english_alert(note) if language == "en" else note)
            elif language == "en":
                notes.append(f"{term(entry_timing.NAMES[side])} · {term(plan['status'])} · {term(plan['reason'])}")
            else:
                notes.append(f"{entry_timing.NAMES[side]} · {plan['status']}：{plan['reason']}。")
    if language == "en":
        return "Latest check\n" + "\n".join(notes) + "\n\nOriginal snapshot\n\n" + answer
    return "答复前择时复核\n" + "\n".join(notes) + "\n\n以下为原快照分析。\n\n" + answer


def answer_events(req: Question, stream=False):
    language = read_language()
    if not req.question.strip():
        raise HTTPException(422, "请输入问题")
    yield {"type": "stage", "text": "Loading market data and related stories" if language == "en" else "正在读取行情和关联合约消息"}
    if req.global_desk and (
        req.conversation or req.symbol or req.include_position or req.manage_alerts
    ):
        raise HTTPException(422, "全局对话不能附加旧会话或范围")
    if req.include_position and req.symbol is None:
        raise HTTPException(422, "参考个人仓位时请选择具体合约")
    if req.manage_alerts and req.symbol is None:
        raise HTTPException(422, "管理预警和监控时请选择具体合约")
    data = market_snapshot() if req.symbol is None else snapshot(req.symbol)
    yield {"type": "stage", "text": f"Snapshot ready · {len(data['关联消息'])} related stories" if language == "en" else f"已读取行情快照，关联消息 {len(data['关联消息'])} 条"}

    def analyze(context, question, history, web, conversation=None):
        payload = dict(language=language, context=context, model=req.model, effort=req.effort, web_search=web,
                       question=question, history=history)
        if conversation is not None:
            payload["conversation"] = str(conversation)
        timeout = analysis_timeout(req.effort) + 10
        if not stream:
            return bridge("POST", "analysis", timeout=timeout, json=payload)
        try:
            with httpx.stream("POST", "http://codex-assistant:8001/analysis/stream",
                              json=payload, timeout=httpx.Timeout(timeout, connect=4)) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line:
                        continue
                    event = json.loads(line)
                    if event["type"] == "error":
                        raise HTTPException(event["status"], event["text"])
                    if event["type"] == "result":
                        return event["value"]
                    yield event
        except (httpx.HTTPError, ValueError):
            raise HTTPException(503, "行情 AI 连接中断，请重试") from None
        raise HTTPException(502, "模型回复未完成，请重试")

    public_research = None
    position_scope = None
    history = [m.model_dump() for m in req.history]
    if req.global_desk:
        view = account_view()
        binding = view.get("history_binding")
        position_scope = desk_scope(binding)
        if position_scope != req.position_scope:
            history = []
        data.update(
            {
                "全局工作台": True,
                "当前合约": req.active_symbol,
                "当前图表周期": req.chart_frame or "15m",
                "允许管理预警和监控": True,
                "允许委托草稿": req.prepare_trade,
                "允许公开检索": req.web_search,
                "账户代次": binding,
                "用户本轮原问": req.question,
            }
        )
    if req.include_position:
        if req.web_search:
            # Only public market inputs reach the search-enabled process.
            public_research = yield from analyze(
                data,
                f"联网核实 {req.symbol} 最近的重要公开消息，简述事实和来源链接。",
                [],
                True,
            )
            data = snapshot(req.symbol)
            data["公开消息核实"] = public_research["answer"]
        try:
            private = position_context(req.symbol)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            # Keep this turn ephemeral even when the account cannot be read.
            private = {"合约": req.symbol, "current_error": "当前持仓暂不可用，不能据此判断是否持仓"}
        binding = private.get("history_binding")
        if binding:
            position_scope = hashlib.sha256(f"atlas:turn:{req.symbol}:{binding}".encode()).hexdigest()
        if not position_scope or position_scope != req.position_scope:
            history = []
        data["用户授权参考的当前合约仓位"] = private
    if req.manage_alerts:
        data["允许管理预警和监控"] = True
    if req.chart_frame and req.symbol:
        data["当前图表周期"] = req.chart_frame
    result = yield from analyze(
        data,
        req.question,
        history,
        req.web_search and not req.include_position and not req.global_desk,
        req.conversation,
    )
    checks = result.pop("timing_checks", {})
    if req.global_desk:
        for s, timing in checks.items():
            if s in INSTRUMENTS and isinstance(timing, dict):
                result["answer"] = recheck_entry(result["answer"], s, {"15分钟入场择时": timing}, language)
    else:
        result["answer"] = recheck_entry(result["answer"], req.symbol, data, language)
    if public_research:
        result["web_searched"] = public_research["web_searched"]
    freshness = quote_status(data["报价状态"], language)
    yield {
        "type": "result",
        "value": {
            **result,
            **(
                {"position_scope": position_scope}
                if req.include_position or req.global_desk
                else {}
            ),
            "symbol": req.symbol,
            "asof": data["北京时间"],
            "freshness": freshness,
            "evidence": insights.evidence(data) if req.symbol else None,
            "news": [
                {
                    "source": e["source"],
                    "author": e.get("author"),
                    "title": e["title"],
                    "url": e["url"],
                    "time": e["北京时间"],
                }
                for e in data["关联消息"]
            ],
        },
    }

@router.post("/ask")
def ask(req: Question):
    for event in answer_events(req):
        if event["type"] == "result":
            return event["value"]


@router.post("/ask/stream")
def stream_answer(req: Question):
    def messages():
        try:
            for event in answer_events(req, stream=True):
                yield "data: " + json.dumps(event) + "\n\n"
        except (psycopg.Error, KeyError, TypeError):
            yield 'data: {"type":"error","text":"行情证据暂不可用，请稍后重试"}\n\n'
        except HTTPException as exc:
            yield "data: " + json.dumps({"type": "error", "text": exc.detail}) + "\n\n"
    return StreamingResponse(messages(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})
