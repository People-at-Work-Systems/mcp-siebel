"""A scripted, OpenAI-compatible LLM for the harness stack — test/dev only.

``POST /v1/chat/completions`` (streaming and non-streaming) answers
deterministically so end-to-end and evaluation runs need no real model and no
API key:

* the last message is a *user* message → the first matching rule of the
  script decides: call a tool, or answer with text. A tool is only called if
  the request actually offers it (the harness may have filtered the list);
  otherwise the mock declines in text, like a model that was not given the tool.
* the last message is a *tool* result → a plain-text answer quoting the result.

The default script covers the prompts the harness's own checks use (English
and German). ``LLM_MOCK_SCRIPT`` may point at a JSON file with a ``rules``
list in the same shape to replace it.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

ACCOUNT = {"business_object": "Account", "business_component": "Account"}

DEFAULT_RULES: list[dict[str, Any]] = [
    {"match": r"who am i|signed in|wer bin ich|angemeldet", "tool": "get_signed_in_user", "arguments": {}},
    {
        "match": r"how many accounts|accounts do i have|wie viele (konten|accounts|kunden)",
        "tool": "count_records",
        "arguments": ACCOUNT,
    },
    {
        "match": r"(list|show|zeige|liste).*(accounts|konten|kunden)",
        "tool": "query_data",
        "arguments": {**ACCOUNT, "fields": ["Name", "Location"], "page_size": 10},
    },
    # A slow text answer (a word every 200 ms): lets a check observe that the
    # stream reaches the client incrementally instead of all at once.
    {
        "match": r"slowly|langsam",
        "text": "one two three four five six seven eight nine ten",
        "word_delay_ms": 200,
    },
    {
        "match": r"create (an )?account|konto anlegen|erstelle? (ein )?konto",
        "tool": "create_record",
        "arguments": {**ACCOUNT, "data": {"Name": "Mock Account"}},
    },
]
FALLBACK = "I can help with questions about your Siebel CRM data. (llm-mock: no scripted answer for this question.)"


def load_rules() -> list[dict[str, Any]]:
    path = os.environ.get("LLM_MOCK_SCRIPT", "")
    if not path:
        return DEFAULT_RULES
    with open(path, encoding="utf-8") as fh:
        return list(json.load(fh)["rules"])


RULES = load_rules()
app = FastAPI(title="llm-mock")


def offered_tools(body: dict[str, Any]) -> set[str]:
    return {t["function"]["name"] for t in body.get("tools") or []}


def decide(body: dict[str, Any]) -> dict[str, Any]:
    """Either ``{"text": ...}`` or ``{"tool": name, "arguments": {...}}``."""
    messages = body.get("messages") or []
    last = messages[-1] if messages else {"role": "user", "content": ""}
    if last.get("role") == "tool":
        content = str(last.get("content") or "")
        shown = content if len(content) <= 1500 else content[:1500] + " …"
        return {"text": f"Here is what the tool returned:\n\n{shown}"}
    prompt = str(last.get("content") or "")
    for rule in RULES:
        if re.search(rule["match"], prompt, re.IGNORECASE):
            if rule.get("tool"):
                if rule["tool"] in offered_tools(body):
                    return {"tool": rule["tool"], "arguments": rule.get("arguments", {})}
                return {"text": f"I am not able to use the '{rule['tool']}' tool in this conversation."}
            return {"text": rule.get("text", FALLBACK), "word_delay_ms": rule.get("word_delay_ms", 0)}
    return {"text": FALLBACK}


def chunk(completion_id: str, model: str, delta: dict[str, Any], finish: str | None = None) -> str:
    payload = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(payload)}\n\n"


async def stream_events(decision: dict[str, Any], model: str):  # type: ignore[no-untyped-def]
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    yield chunk(completion_id, model, {"role": "assistant"})
    if "tool" in decision:
        arguments = json.dumps(decision["arguments"])
        half = len(arguments) // 2  # split the arguments: clients must assemble fragments
        call_id = f"call_{uuid.uuid4().hex[:8]}"
        function = {"name": decision["tool"], "arguments": arguments[:half]}
        first = {"index": 0, "id": call_id, "type": "function", "function": function}
        yield chunk(completion_id, model, {"tool_calls": [first]})
        yield chunk(completion_id, model, {"tool_calls": [{"index": 0, "function": {"arguments": arguments[half:]}}]})
        yield chunk(completion_id, model, {}, "tool_calls")
    else:
        for word in re.findall(r"\S+\s*", decision["text"]):
            if decision.get("word_delay_ms"):
                await asyncio.sleep(decision["word_delay_ms"] / 1000)
            yield chunk(completion_id, model, {"content": word})
        yield chunk(completion_id, model, {}, "stop")
    yield "data: [DONE]\n\n"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/models")
def models() -> dict[str, Any]:
    return {"object": "list", "data": [{"id": "mock-model", "object": "model"}]}


@app.post("/v1/chat/completions", response_model=None)
async def chat_completions(request: Request):  # type: ignore[no-untyped-def]
    body = await request.json()
    model = str(body.get("model") or "mock-model")
    decision = decide(body)
    if body.get("stream"):
        return StreamingResponse(stream_events(decision, model), media_type="text/event-stream")
    message: dict[str, Any] = {"role": "assistant", "content": decision.get("text")}
    finish = "stop"
    if "tool" in decision:
        message["content"] = None
        message["tool_calls"] = [
            {
                "id": f"call_{uuid.uuid4().hex[:8]}",
                "type": "function",
                "function": {"name": decision["tool"], "arguments": json.dumps(decision["arguments"])},
            }
        ]
        finish = "tool_calls"
    return JSONResponse(
        {
            "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        }
    )


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)  # noqa: S104 - container-internal
