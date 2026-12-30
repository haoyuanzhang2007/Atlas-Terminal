"""One language per self-hosted terminal. Only the API writes its persistent volume."""
import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict

Language = Literal["zh-CN", "en"]
PATH = Path("/state/language")
router = APIRouter(prefix="/settings")
LOG = logging.getLogger(__name__)


class Preference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Language


def read_language() -> Language:
    try:
        return Preference(language=PATH.read_text(encoding="utf-8").strip()).language
    except FileNotFoundError:
        return "zh-CN"
    except (ValueError, OSError) as exc:
        raise HTTPException(503, "Cannot read language preference") from exc


@router.get("/language")
def get_language(response: Response) -> Preference:
    response.headers["Cache-Control"] = "no-store"
    return Preference(language=read_language())


@router.put("/language")
def save_language(preference: Preference) -> Preference:
    temp = None
    try:
        with NamedTemporaryFile(mode="w", dir=PATH.parent, delete=False) as file:
            temp = Path(file.name)
            file.write(preference.language + "\n")
            file.flush()
            os.fsync(file.fileno())
        temp.replace(PATH)
    except OSError as exc:
        raise HTTPException(503, "Cannot save language preference") from exc
    finally:
        if temp:
            temp.unlink(missing_ok=True)
    return preference


# Workers can run outside the API container, without access to its writable volume.
# Fetch only when a job has been claimed, never during empty queue polling.
_last_known: Language = "zh-CN"
_current: ContextVar[Language | None] = ContextVar("atlas_language", default=None)


def worker_language() -> Language:
    global _last_known
    try:
        response = httpx.get("http://api:8000/api/v1/settings/language", timeout=2, trust_env=False)
        _last_known = Preference.model_validate(response.raise_for_status().json()).language
    except (httpx.HTTPError, ValueError):
        LOG.warning("Language service unavailable, using %s", _last_known)
    return _last_known


@contextmanager
def using_language(language: Language):
    token = _current.set(language)
    try:
        yield
    finally:
        _current.reset(token)


def localized_job(fn):
    """Pin a single language across all steps, including retries within a job."""
    @wraps(fn)
    def run(*args, **kwargs):
        with using_language(_current.get() or worker_language()):
            return fn(*args, **kwargs)
    return run


def current() -> Language:
    return _current.get() or "zh-CN"


def tr(zh: str, en: str) -> str:
    return en if current() == "en" else zh


def quote_status(status: str, language: Language) -> str:
    if language != "en":
        return status
    return {"及时": "Fresh", "过期或缺失，仅供历史分析": "Stale or missing · Historical only"}.get(
        status, status.replace("个合约报价及时", "contracts with fresh quotes")
    )


def instructions(prompt: str, language: Language) -> str:
    if language != "en":
        return prompt
    # Keep protocol fields stable so evidence matching and alert validation still work.
    return prompt.replace("中文", "英文") + """
Write all user-facing analysis, summaries, headlines, reasons and Markdown in concise English,
including replies to questions written in Chinese and follow-ups to older conversations.
Preserve schema keys, literal enums, symbols, URLs, timestamps and tool arguments exactly.
Keep verbatim evidence, source quotes and OCR in their original language. Do not translate
or rescale numbers or units in evidence. Use UTC+8 for Beijing time."""


# Translate only display values. The Chinese protocol enums stay stable in storage.
_TERMS = {
    "多单": "Long",
    "空单": "Short",
    "拟做多": "Planned long",
    "拟做空": "Planned short",
    "看多": "Bullish",
    "看空": "Bearish",
    "双向": "Both directions",
    "未说明": "Unspecified",
    "作者": "Author",
    "被引者": "Quoted account",
    "截图账户": "Pictured account",
    "未确认": "Unconfirmed",
    "正文记录": "Post record",
    "正文提及": "Post mention",
    "引用记录": "Quote record",
    "引用提及": "Quote mention",
    "图1": "Image 1",
    "图1记录": "Image 1 record",
    "图1提及": "Image 1 mention",
    "图2": "Image 2",
    "图2记录": "Image 2 record",
    "图2提及": "Image 2 mention",
    "图3": "Image 3",
    "图3记录": "Image 3 record",
    "图3提及": "Image 3 mention",
    "图4": "Image 4",
    "图4记录": "Image 4 record",
    "图4提及": "Image 4 mention",
    "价格再次触及或越过本次极值": "Price retested or crossed the previous extreme",
    "两根分钟线内未完成二次测试": "No retest within two 1m bars",
    "二次测试时缺少及时的分钟线": "No fresh 1m bar for the retest",
    "触发窗口已结束": "Trigger window closed",
    "确认窗口秒线不连续或曾延迟": "Missing or delayed 1s bars during confirmation",
    "本次触发超过30秒": "The signal is over 30 seconds old",
    "当前买卖价差过宽": "Bid-ask spread too wide",
    "当前报价已退回触发位以内": "Price has moved back inside the trigger level",
    "现价距失效位过远或到区间对侧的空间不足": "Too far from invalidation or too little room to the opposite boundary",
    "一分钟内未越过触发价": "No trigger within one minute",
    "抄底做多": "Long on dip",
    "反弹做空": "Short on rally",
    "等待": "Waiting",
    "等下探支撑后收回": "Waiting for a reclaim of support",
    "等上探压力后回落": "Waiting for rejection at resistance",
    "已收回支撑，等回踩守住": "Support reclaimed. Waiting for a retest.",
    "已跌回压力下方，等反抽受阻": "Below resistance. Waiting for rejection.",
    "失效": "Invalid",
    "过期": "Expired",
    "等连续3个有成交的秒收盘越过触发价": "Waiting for three consecutive traded seconds beyond the trigger",
    "数据不足": "Insufficient data",
    "等待新鲜有效的买一、卖一与价格档位": "Waiting for bid, ask and tick size",
    "等待新鲜的已收盘秒线": "Waiting for closed 1s bars",
    "连续的已收盘分钟线不足": "Insufficient consecutive closed bars",
    "该预警编号已用于其他设置": "Alert ID already used with different settings",
    "该预警编号已用于其他方向": "Alert ID already used for the opposite direction",
    "最新成交价暂不可用，请等行情更新后重试": "Last price unavailable. Retry after the next quote.",
    "这个价位已有相同方向的预警": "An alert already exists at this price in the same direction.",
    "偏涨": "Bullish", "偏跌": "Bearish", "震荡": "Range-bound", "证据不足": "Insufficient data",
    "利好": "Positive", "利空": "Negative", "中性": "Neutral", "暂不明确": "Unclear",
    "已公布": "Released", "计划中": "Planned", "机构预测": "Forecast", "市场报价": "Market quote",
    "待核实": "Unverified", "观点": "Opinion", "综合消息": "Roundup",
    "订阅动态": "Updates", "持仓动态": "Positions",
    "仓位动态": "Positions", "交易观点": "Trading views", "推广": "Promotion", "日常": "General",
    "已开仓": "Opened", "已加仓": "Added", "已减仓": "Reduced", "已平仓": "Closed",
    "已挂单": "Order placed", "已撤单": "Canceled", "市场观点": "Market view",
    "事后复盘": "Review", "风险提示": "Risk", "状态不明": "Unknown",
    "交易计划": "Trade plan", "条件观察": "Watch", "持仓": "Position", "开仓": "Open",
    "减仓": "Reduce", "加仓": "Add", "平仓": "Close", "做多": "Long", "做空": "Short",
    "多": "Long", "空": "Short", "正文": "Post", "引用": "Quote",
}


def term(value: str | None) -> str | None:
    return _TERMS.get(value, value) if current() == "en" else value
