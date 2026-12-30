"""Telegram destinations by content; P0–P4 still express severity."""

import json

TOPICS = {
    "x": "X",
    "news": "News",
    "market": "常规市场异动",
    "watched": "监控市场异动",
    "system": "系统故障",
    "digest": "日常摘要",
}

# Approved Telegram forum icon stickers, in the same order as the routes.
ICONS = {
    "x": "5417915203100613993",  # 💬
    "news": "5434144690511290129",  # 📰
    "market": "5350305691942788490",  # 📈
    "watched": "5368585403467048206",  # 🔭
    "system": "5379748062124056162",  # ❗
    "digest": "5373251851074415873",  # 📝
}

LEGACY = {"P0": "system", "P1": "news", "P2": "market", "P3": "watched", "P4": "digest"}


def event_topic(event):
    severity = event.get("severity")
    if severity == "P0":
        return "system"
    if severity == "P4":
        return "digest"
    source = event.get("source")
    if source == "X":
        return "x"
    if source in ("News", "Official", "Calendar") or severity == "P1":
        return "news"
    if severity in ("P2", "P3"):
        return "watched" if event.get("monitored") else "market"
    return None


def configured_topics(chat, encoded):
    if not encoded:
        if str(chat).startswith("-"):
            raise ValueError("群组缺少话题配置")
        return {}
    config = json.loads(encoded)
    if not isinstance(config, dict) or str(config.get("chat_id")) != str(chat):
        raise ValueError("话题配置与目标聊天不符")
    topics = config.get("topics")
    if (
        not isinstance(topics, dict)
        or topics.keys() != TOPICS.keys()
        or any(type(v) is not int or v <= 1 for v in topics.values())
        or len(set(topics.values())) != len(TOPICS)
    ):
        raise ValueError("话题配置不完整或编号重复")
    return topics
