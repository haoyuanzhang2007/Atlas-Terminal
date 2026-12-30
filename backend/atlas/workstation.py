"""Private workstation endpoints. No Codex auth or server secrets cross the tunnel."""

import asyncio
import json
import os
import sys

import uvicorn
from fastapi import FastAPI, HTTPException

from .model_settings import MODELS
from .codex_backend import app as desk, fail, session

jobs = FastAPI(openapi_url=None)
slots = asyncio.Semaphore(4)


async def turn(model, effort, instructions, content, schema, *, search=False):
    if model not in MODELS or effort not in {"low", "medium", "high", "xhigh"}:
        raise HTTPException(422, "模型或思考档位无效")
    if slots.locked():
        raise HTTPException(503, "本机 Codex 正忙")
    async with slots, session(search, 600 if effort == "xhigh" else 150) as (rpc, receive):
        thread = await rpc("thread/start", {
            "model": model, "modelProvider": "openai", "ephemeral": True,
            "config": {"model_reasoning_effort": effort, "web_search": "live" if search else "disabled"},
            "sandbox": "read-only", "approvalPolicy": "never", "environments": [],
            "dynamicTools": [], "allowProviderModelFallback": False,
            "baseInstructions": instructions,
        })
        if thread["model"] != model:
            raise HTTPException(502, "Codex 模型不匹配")
        params = dict(threadId=thread["thread"]["id"], environments=[], effort=effort, input=content)
        if schema is not None:
            params["outputSchema"] = schema
        await rpc("turn/start", params)
        answer = None
        searched = False
        while True:
            notice = await receive()
            if "id" in notice:
                raise HTTPException(502, "禁止工具请求")
            data = notice.get("params", {})
            method = notice.get("method")
            if method in ("item/started", "item/completed"):
                item = data["item"]
                kind = item["type"]
                if kind == "webSearch" and search:
                    searched = True
                elif kind in {"webSearch", "commandExecution", "mcpToolCall", "fileChange", "dynamicToolCall"}:
                    raise HTTPException(502, "禁止工具调用")
                if method == "item/completed" and kind == "agentMessage" and item.get("phase") != "commentary":
                    answer = item["text"]
            if method == "turn/completed":
                if data["turn"]["status"] != "completed":
                    raise fail(data["turn"].get("error"))
                if not answer:
                    raise HTTPException(502, "结果为空")
                return answer, searched


@jobs.post("/v1/responses")
async def complete(body: dict):
    try:
        model, effort = body["model"], body["reasoning"]["effort"]
        schema = body.get("text", {}).get("format", {}).get("schema")
        prompt = body["instructions"]
        if schema is None:
            if body.get("tools") != [{"type": "web_search"}] or not isinstance(body["input"], str):
                raise ValueError
            content = [{"type": "text", "text": body["input"]}]
        else:
            parts = body["input"][0]["content"]
            if len(parts) > 5 or parts[0]["type"] != "input_text":
                raise ValueError
            content = [{"type": "text", "text": parts[0]["text"]}]
            for part in parts[1:]:
                url = part["image_url"]
                if not url.startswith(("data:image/jpeg;base64,", "data:image/png;base64,", "data:image/webp;base64,")):
                    raise ValueError
                content.append({"type": "image", "url": url})
        answer, searched = await turn(model, effort, prompt, content, schema, search=schema is None)
        if schema is not None and not isinstance(json.loads(answer), dict):
            raise ValueError
    except (TypeError, ValueError, IndexError, KeyError):
        raise HTTPException(422, "结构化任务无效") from None
    output = [{"type": "message", "content": [{"type": "output_text", "text": answer}]}]
    if searched:
        output.append({"type": "web_search_call"})
    return dict(model=model, status="completed", output=output)


if __name__ == "__main__":
    role = sys.argv[1]
    if os.getenv("ATLAS_WORKSTATION") != "1" or os.getenv("OPENAI_API_KEY") or os.getenv("CODEX_API_KEY"):
        raise SystemExit("ChatGPT workstation login required")
    uvicorn.run({"desk": desk, "jobs": jobs}[role], uds=f"/run/atlas-local-{role}/in.sock",
                access_log=False, log_level="warning", proxy_headers=False)
