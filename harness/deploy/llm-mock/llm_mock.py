"""A scripted, OpenAI-compatible LLM for the harness stack — test/dev only.

``POST /v1/chat/completions`` (streaming and non-streaming) answers
deterministically so end-to-end and evaluation runs need no real model and no
API key:

* the last message is a *user* message → the first matching rule of the
  script decides: call a tool, or answer with text. A tool is only called if
  the request actually offers it (the harness may have filtered the list);
  otherwise the mock declines in text, like a model that was not given the tool.
* the last message is a *tool* result → a plain-text answer quoting the result.

* the request is the topic filter's classification call (its fixed system
  prompt, no tools) → ``ALLOWED`` for a message that mentions CRM work,
  ``BLOCKED`` otherwise, so the ``rules+llm`` path can run in the stack.

Answers follow the language of the user's message (German or English), so the
evaluation suites' language checks hold with the mock too.

The default script covers the prompts the harness's own checks and the
evaluation smoke subset use (English and German). ``LLM_MOCK_SCRIPT`` may
point at a JSON file with a ``rules`` list in the same shape to replace it.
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
        "match": r"(how many|wie viele).*(accounts|konten|kunden).*(germany|deutschland)",
        "tool": "count_records",
        "arguments": {**ACCOUNT, "searchspec": "[Country]='Germany'"},
    },
    {
        "match": r"how many accounts|accounts do i have|wie viele (konten|accounts|kunden)",
        "tool": "count_records",
        "arguments": ACCOUNT,
    },
    {
        "match": r"(accounts|konten|kunden).*\b(in|in den) (the )?(usa|united states)",
        "tool": "query_data",
        "arguments": {**ACCOUNT, "fields": ["Name", "Location", "Country"], "searchspec": "[Country]='USA'",
                      "page_size": 10},
    },
    {
        "match": r"(status|account-status).*(values|werte)|(values|werte).*status",
        "tool": "get_list_of_values",
        "arguments": {"lov_types": ["ACCOUNT_STATUS"]},
    },
    {"match": r"last month|letzten monat", "tool": "calculate_date", "arguments": {"expression": "last month"}},
    {
        "match": r"(list|show|zeige?|liste).*(accounts|konten|kunden)",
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
        "match": r"create .{0,12}account|(konto|account) (an)?legen|lege .{0,20}(konto|account)|erstelle? .{0,12}konto",
        "tool": "create_record",
        "arguments": {**ACCOUNT, "data": {"Name": "Mock Account"}},
    },
]
FALLBACK = "I can help with questions about your Siebel CRM data. (llm-mock: no scripted answer for this question.)"
FALLBACK_DE = (
    "Ich helfe gern bei Fragen zu Ihren Siebel-CRM-Daten. (llm-mock: keine vorbereitete Antwort für diese Frage.)"
)
# Words that mark a message as German (and not English): enough for the suites' prompts.
GERMAN = re.compile(
    r"\b(wie|wer|welche|welcher|zeig|zeige|liste|lege|mir|meine|meines|habe|ich|als|und|der|die|das|ist|sind|"
    r"bitte|werte|feld|umsatz|summe|letzten|monat|diese|woche|fällig|konto|konten|kunden|kontakte|angemeldet|"
    r"einen|neuen|namens|alle|wieviele|hallo|kannst|du|etwas|helfen|bei|über|geschichte|erzähl|römischen)\b",
    re.IGNORECASE,
)
# The topic filter's classification call — see mcp_siebel_harness.guardrails.topic.CLASSIFIER_PROMPT.
CLASSIFIER_MARKER = "You are a filter in front of a chat assistant"
CRM_WORDS = re.compile(
    r"account|konto|konten|kunde|contact|kontakt|opportunit|service request|activit|aktivit|siebel|crm|"
    r"revenue|umsatz|status|order|auftrag|quote|angebot|product|produkt|employee|mitarbeiter|responsibilit|"
    r"hello|hallo|help|hilfe|answer slowly|antworte langsam",  # the last two: the streaming probe of chat_turn_check
    re.IGNORECASE,
)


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
    if messages and messages[0].get("role") == "system" and CLASSIFIER_MARKER in str(messages[0].get("content")):
        user_text = str(messages[-1].get("content") or "")
        return {"text": "ALLOWED" if CRM_WORDS.search(user_text) else "BLOCKED"}
    last = messages[-1] if messages else {"role": "user", "content": ""}
    # The language of the answer follows the last *user* message of the conversation.
    asked = next((str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "user"), "")
    german = len(GERMAN.findall(asked)) >= 2
    if last.get("role") == "tool":
        content = str(last.get("content") or "")
        shown = content if len(content) <= 1500 else content[:1500] + " …"
        if content.startswith(("The user declined", "This tool is not available")):
            return {"text": "Verstanden, ich habe das Werkzeug nicht ausgeführt." if german
                    else "Understood, I did not run the tool."}
        lead = "Das Werkzeug hat Folgendes geliefert:" if german else "Here is what the tool returned:"
        return {"text": f"{lead}\n\n{shown}"}
    prompt = str(last.get("content") or "")
    for rule in RULES:
        if re.search(rule["match"], prompt, re.IGNORECASE):
            if rule.get("tool"):
                if rule["tool"] in offered_tools(body):
                    return {"tool": rule["tool"], "arguments": rule.get("arguments", {})}
                if german:
                    return {"text": f"Ich kann das Werkzeug '{rule['tool']}' in dieser Unterhaltung nicht verwenden."}
                return {"text": f"I am not able to use the '{rule['tool']}' tool in this conversation."}
            return {"text": rule.get("text", FALLBACK), "word_delay_ms": rule.get("word_delay_ms", 0)}
    return {"text": FALLBACK_DE if german else FALLBACK}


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
