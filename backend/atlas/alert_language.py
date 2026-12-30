"""Localize the server's persisted preview text at delivery, before computing UTF-16 offsets.

Only internal alert templates pass through here. User text, news, OCR and model
responses never do. Older queued previews use the same canonical Chinese wording.
"""
import re

_LABELS = {
    "价格到达预警": "Price alert", "条件：成交价涨至或高于": "Last price at or above",
    "条件：成交价跌至或低于": "Last price at or below", "触发行情价": "Trigger price",
    "已收盘 1m 成交量为此前 20 根均量的": "1m volume vs. 20-bar average",
    "，实体": ", body", "下轨回收候选 · 下探": "Lower band retest · Low",
    "后阳线收回，": "then a bullish recovery, ", "，失效价": ", invalidation",
    "北京时间收盘": "UTC+8 close", "北京时间": "UTC+8",
    "强趋势上涨": "Strong upward trend", "强趋势下跌": "Strong downward trend",
    "突破边界": "Breakout level", "位移": "Move", "倍分钟 ATR": "× 1m ATR",
    "同窗成交量": "Relative volume", "倍": "×",
    "同窗未跟随 · 实际 / 历史联动估算（非预测）": "Divergence · Actual / historical estimate",
    "另有": "Plus", "项，详见跨资产": "more in Macro",
    "看涨": "Bullish", "看跌": "Bearish", "只看大波动": "Large moves",
    "向上": "Upward ", "向下": "Downward ", "蓄势": "setup",
    "启动突破": "breakout", "快速启动": "impulse", "关键位收回": "reclaim", "反向破位": "reversal",
    "持仓数量约5分钟变化": "5m OI change", "现价": "Last", "参考价": "Level",
    "10秒量": "10s volume", "距参考价": "Distance",
    "观察边界能否放量突破；退回区间内部则解除蓄势。": "Watch for a breakout on volume. A return inside cancels the setup.",
    "观察能否维持加速；回到起动价格附近则动量减弱。": "Momentum weakens if price returns to the starting level.",
    "若重新收回关键价，可重新评估此次反向破位。": "Reassess the reversal if price reclaims the key level.",
    "若重新回到关键价": "If price moves back ", "若再次回到关键价": "If price returns ",
    "下方": "below the level", "上方": "above the level",
    "，复核这次突破。": ", reassess the breakout.", "，复核本次收回。": ", reassess the reclaim.",
    "抄底做多": "Long", "反弹做空": "Short", "候选区间": "Entry range", "候选": " setup",
    "二次测试后连续3个成交秒越过触发位": "Three consecutive traded seconds beyond the trigger after a retest",
    "触发价": "Trigger", "，当时报价": ", quote", "对侧参考位": "Opposite level",
    "空间 / 失效距离": "Room / risk", "本次触发有效 30 秒。": "Valid for 30 seconds.",
    "当前缺少最新的 1 分钟 K 线": "Latest 1m chart unavailable",
    "分钟 K 线 · 最近": "min chart · Last", "分钟": "min", "根": "bars", "最新 K 线": "Latest bar",
    "形成中": "Live", "已收盘": "Closed", "收盘/最新价": "Close/last",
    "。": ". ",
}
_PATTERN = re.compile("|".join(map(re.escape, sorted(_LABELS, key=len, reverse=True))))


def english_alert(text):
    return _PATTERN.sub(lambda match: _LABELS[match[0]], text).strip()
