"""A pretend LLM provider with an off switch, so failures can be tested for free."""

import asyncio
import json
import os
import re
import time
from collections.abc import AsyncIterator
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from fake_provider.answers import answer

NAME = os.environ.get("PROVIDER_NAME", "fake")
WORD_DELAY_S = float(os.environ.get("WORD_DELAY_S", "0.04"))

app = FastAPI(title=f"Fake provider {NAME}")


class Control(BaseModel):
    # down: refuse requests and cut streams. hang: accept, then say nothing.
    mode: Literal["ok", "down", "hang"] = "ok"


control = Control()


@app.get("/control")
async def get_control() -> Control:
    return control


@app.post("/control")
async def set_control(new: Control) -> Control:
    control.mode = new.mode
    return control


def _answer(body: dict[str, Any]) -> tuple[list[str], dict[str, int]]:
    text = answer(str(body["messages"][-1].get("content", "")))
    words = re.findall(r"\s*\S+", text)  # each word keeps the space or line break before it
    prompt_tokens = sum(len(str(m.get("content", "")).split()) for m in body["messages"])
    usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": len(words),
        "total_tokens": prompt_tokens + len(words),
    }
    return words, usage


@app.post("/v1/chat/completions")
async def chat(body: dict[str, Any], x_fake_mode: Annotated[str | None, Header()] = None) -> Any:
    # The header breaks one request only, so demo visitors don't affect each other.
    mode = x_fake_mode or control.mode
    if mode == "down":
        raise HTTPException(503, "provider is down")
    if mode == "hang":
        await asyncio.sleep(60)
    words, usage = _answer(body)
    base = {"id": f"chatcmpl-{NAME}", "created": int(time.time()), "model": body["model"]}
    if body.get("stream"):
        return StreamingResponse(_stream(base, words, usage), media_type="text/event-stream")
    await asyncio.sleep(WORD_DELAY_S * 3)
    message = {"role": "assistant", "content": "".join(words)}
    choice = {"index": 0, "message": message, "finish_reason": "stop"}
    return {**base, "object": "chat.completion", "choices": [choice], "usage": usage}


async def _stream(
    base: dict[str, Any], words: list[str], usage: dict[str, int]
) -> AsyncIterator[str]:
    def event(delta: dict[str, str], finish: str | None = None) -> str:
        choice = {"index": 0, "delta": delta, "finish_reason": finish}
        chunk = {**base, "object": "chat.completion.chunk", "choices": [choice]}
        return f"data: {json.dumps(chunk)}\n\n"

    yield event({"role": "assistant", "content": ""})
    for word in words:
        await asyncio.sleep(WORD_DELAY_S)
        if control.mode == "down":
            return  # cut off mid-answer, like a crashed server
        yield event({"content": word})
    yield event({}, "stop")
    tail = {**base, "object": "chat.completion.chunk", "choices": [], "usage": usage}
    yield f"data: {json.dumps(tail)}\n\ndata: [DONE]\n\n"
