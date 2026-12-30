"""Jin10 official MCP flash pagination and event normalization."""

import json
import re
from datetime import datetime

from .news import collect_pages

ENDPOINT = "https://mcp.jin10.com/mcp"


def rpc_message(response, request_id):
    if response.headers.get("content-type", "").startswith("text/event-stream"):
        parts = []
        for line in response.iter_lines():
            if line.startswith("data:"):
                parts.append(line[5:].lstrip(" "))
            elif not line and parts:
                message = json.loads("\n".join(parts))
                if message.get("id") == request_id:
                    return message
                parts.clear()
        raise ValueError("MCP 响应缺少请求回执")
    return json.loads(response.read())


class ProtocolError(ValueError):
    """An invalid or rejected JSON-RPC exchange."""


class ToolError(ValueError):
    """The server processed the request but rejected the tool operation."""


class DailyQuota(ToolError):
    """The tool is unavailable until the next Beijing day."""


class Jin10Adapter:
    def __init__(self, client, token, *, reserve=None):
        self.client = client
        self.headers = {
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        self.sequence = 0
        self.tools = {}
        self.resources = set()
        self.reserve = reserve

    def request(self, method, params=None, *, notification=False):
        payload = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        if not notification:
            self.sequence += 1
            payload["id"] = self.sequence
        with self.client.stream(
            "POST", ENDPOINT, headers=self.headers, json=payload
        ) as r:
            r.raise_for_status()
            if notification:
                return
            msg = rpc_message(r, self.sequence)
            if "error" in msg:
                raise ProtocolError(f"MCP {method} 错误 {msg['error'].get('code')}")
            if msg.get("id") != self.sequence or not isinstance(
                msg.get("result"), dict
            ):
                raise ProtocolError("MCP 请求失败")
            if method == "initialize" and r.headers.get("mcp-session-id"):
                self.headers["Mcp-Session-Id"] = r.headers["mcp-session-id"]
            return msg["result"]

    def initialize(self):
        self.headers.pop("Mcp-Session-Id", None)
        self.headers.pop("MCP-Protocol-Version", None)
        result = self.request(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "atlas-terminal", "version": "1"},
            },
        )
        version = result["protocolVersion"]
        if version not in ("2025-03-26", "2025-06-18", "2025-11-25"):
            raise ValueError("不支持的 MCP 版本")
        self.headers["MCP-Protocol-Version"] = version
        self.request("notifications/initialized", notification=True)
        self.tools = {t["name"]: t["inputSchema"] for t in self.discover("tools")}
        self.resources = {r["uri"] for r in self.discover("resources")}

    def discover(self, kind):
        cursor = None
        visited = set()
        while True:
            page = self.request(kind + "/list", {"cursor": cursor} if cursor else {})
            yield from page[kind]
            cursor = page.get("nextCursor")
            if not cursor:
                return
            if cursor in visited:
                raise ProtocolError("MCP 发现游标未推进")
            visited.add(cursor)

    def codes(self):
        uri = "quote://codes"
        if uri not in self.resources:
            raise ProtocolError("未发现报价品种资源")
        result = self.request("resources/read", {"uri": uri})
        for part in result["contents"]:
            if part.get("uri") == uri and "text" in part:
                payload = json.loads(part["text"])
                if payload.get("status") == 200 and isinstance(
                    payload.get("data"), list
                ):
                    return payload["data"]
        raise ProtocolError("报价品种资源格式异常")

    def call(self, name, arguments):
        schema = self.tools.get(name)
        if schema is None or set(arguments) - schema.get("properties", {}).keys():
            raise ValueError("工具或参数未声明")
        if set(schema.get("required", [])) - arguments.keys():
            raise ValueError("缺少必需工具参数")
        if name in ("get_quote", "get_kline") and arguments.get("code") not in {
            item["code"] for item in self.codes()
        }:
            raise ValueError("品种不在官方代码列表")
        if self.reserve:
            self.reserve(name)
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        body = result.get("structuredContent")
        if result.get("isError") or (
            isinstance(body, dict) and body.get("status") != 200
        ):
            # Human-readable content is only consulted to classify the quota error.
            message = (body or {}).get("message", "") if isinstance(body, dict) else ""
            details = " ".join(
                str(part.get("text", "")) for part in result.get("content", [])
            )
            if "今日该工具调用次数已达上限" in str(message) + details:
                raise DailyQuota("工具当日额度已用完")
            raise ToolError("金十工具业务错误")
        if not isinstance(body, dict) or "data" not in body:
            raise ProtocolError("工具缺少结构化数据")
        return body["data"]

    def page(self, name, cursor):
        data = self.call(name, {"cursor": cursor} if cursor is not None else {})
        if (
            not isinstance(data.get("items"), list)
            or type(data.get("has_more")) is not bool
        ):
            raise ProtocolError("金十列表格式异常")
        return data


def event(item, feed="list_flash"):
    url = item["url"]
    pattern, prefix = {
        "list_flash": (r"https://flash\.jin10\.com/detail/([0-9]{1,40})", "jin10:"),
        "list_news": (
            r"https://xnews\.jin10\.com/details/([0-9]{1,40})",
            "jin10:news:",
        ),
    }[feed]
    match = re.fullmatch(pattern, url)
    if not match:
        raise ValueError("无效快讯编号")
    ident = match[1]
    date = datetime.fromisoformat(item["time"])
    if date.utcoffset() is None:
        raise ValueError("快讯时间缺少时区")
    if str(item.get("id", ident)) != ident:
        raise ValueError("快讯原文地址与编号不符")
    title = (item.get("title") or item.get("content") or "").strip()
    if not title:
        raise ValueError("快讯缺少标题和内容")
    detail = item.get("content") or item.get("introduction") or ""
    return (
        prefix + ident,
        title,
        int(date.timestamp() * 1000),
        url,
        detail if detail != title else "",
    )


def collect(page_request, floor, feed="list_flash", *, head_since=None, clock=None):
    return collect_pages(
        page_request,
        floor,
        lambda item: event(item, feed),
        head_since=head_since,
        clock=clock,
    )
