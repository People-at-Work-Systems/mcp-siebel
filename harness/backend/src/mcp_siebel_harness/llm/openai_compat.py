"""OpenAI-compatible ``/chat/completions`` adapter (OpenAI, Azure-style
gateways, vLLM, Ollama, LiteLLM, the stack's llm-mock …).

Neutral messages → ``messages`` / ``tools`` of the Chat Completions API;
the streamed ``delta`` fragments → neutral events, with tool-call fragments
(``index``, partial ``arguments``) assembled into complete calls.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx2

from .sse import error_for_status, iter_sse, parse_arguments, parse_json
from .types import Finished, LlmError, LlmEvent, Message, TextDelta, ToolCall, ToolCallReady, ToolDef

log = logging.getLogger("mcp_siebel_harness.llm")

_STOP = {"stop": "end", "tool_calls": "tool_calls", "function_call": "tool_calls", "length": "length"}


def to_wire_messages(system: str, messages: list[Message]) -> list[dict[str, Any]]:
    wire: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        if m.role == "user":
            wire.append({"role": "user", "content": m.content})
        elif m.role == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": m.content or None}
            if m.tool_calls:
                entry["tool_calls"] = [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                    for c in m.tool_calls
                ]
            wire.append(entry)
        else:
            wire.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
    return wire


def to_wire_tools(tools: list[ToolDef]) -> list[dict[str, Any]]:
    return [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}}
        for t in tools
    ]


class OpenAICompatProvider:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        *,
        max_tokens: int,
        temperature: float,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._model = model
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._transport = transport

    def _body(self, system: str, messages: list[Message], tools: list[ToolDef], stream: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": to_wire_messages(system, messages),
            "max_tokens": self._max_tokens,
            "temperature": self._temperature,
            "stream": stream,
        }
        if tools:
            body["tools"] = to_wire_tools(tools)
        return body

    def _client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=self._transport, timeout=httpx2.Timeout(30, read=120))

    async def stream(self, system: str, messages: list[Message], tools: list[ToolDef]) -> AsyncIterator[LlmEvent]:
        partial: dict[int, dict[str, str]] = {}  # index -> id / name / arguments fragments
        stop = ""
        try:
            async with (
                self._client() as client,
                client.stream(
                    "POST", self._url, headers=self._headers, json=self._body(system, messages, tools, True)
                ) as response,
            ):
                if response.status_code != 200:
                    await response.aread()
                    log.warning("LLM request failed: HTTP %s", response.status_code)
                    raise error_for_status(response.status_code)
                async for _event, data in iter_sse(response):
                    if data.strip() == "[DONE]":
                        break
                    chunk = parse_json(data)
                    if "error" in chunk:
                        raise LlmError("unavailable", "The model provider reported an error.")
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            yield TextDelta(delta["content"])
                        for fragment in delta.get("tool_calls") or []:
                            slot = partial.setdefault(fragment.get("index", 0), {"id": "", "name": "", "args": ""})
                            function = fragment.get("function") or {}
                            slot["id"] = fragment.get("id") or slot["id"]
                            slot["name"] += function.get("name") or ""
                            slot["args"] += function.get("arguments") or ""
                        if choice.get("finish_reason"):
                            stop = choice["finish_reason"]
        except httpx2.HTTPError as exc:
            log.warning("LLM request failed: %s", type(exc).__name__)
            raise LlmError("unavailable", "The model provider is not reachable.") from exc

        for index in sorted(partial):
            slot = partial[index]
            if not slot["name"]:
                raise LlmError("protocol", "The model provider sent an incomplete tool call.")
            yield ToolCallReady(ToolCall(slot["id"] or f"call_{index}", slot["name"], parse_arguments(slot["args"])))
        yield Finished("tool_calls" if partial else _STOP.get(stop, "other"))

    async def complete_text(self, system: str, user: str) -> str:
        body = self._body(system, [Message("user", user)], [], False)
        try:
            async with self._client() as client:
                response = await client.post(self._url, headers=self._headers, json=body)
        except httpx2.HTTPError as exc:
            raise LlmError("unavailable", "The model provider is not reachable.") from exc
        if response.status_code != 200:
            raise error_for_status(response.status_code)
        choices = parse_json(response.text).get("choices") or [{}]
        return str((choices[0].get("message") or {}).get("content") or "")
