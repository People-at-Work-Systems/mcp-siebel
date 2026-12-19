"""Anthropic Messages API adapter.

Neutral messages → Messages API (system prompt at the top level; tool calls
as ``tool_use`` blocks of an assistant message; tool results as ``tool_result``
blocks of a user message, consecutive results merged into one); the streamed
content-block events → neutral events. Plain ``httpx`` against the documented
HTTP API — no vendor SDK, so the wire handling stays visible in this file.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx2

from .sse import error_for_status, iter_sse, parse_arguments, parse_json
from .types import Finished, LlmError, LlmEvent, Message, TextDelta, ToolCall, ToolCallReady, ToolDef

log = logging.getLogger("mcp_siebel_harness.llm")

API_VERSION = "2023-06-01"
DEFAULT_BASE_URL = "https://api.anthropic.com"
_STOP = {"end_turn": "end", "stop_sequence": "end", "tool_use": "tool_calls", "max_tokens": "length"}


def to_wire_messages(messages: list[Message]) -> list[dict[str, Any]]:
    wire: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "user":
            wire.append({"role": "user", "content": m.content})
        elif m.role == "assistant":
            blocks: list[dict[str, Any]] = []
            if m.content:
                blocks.append({"type": "text", "text": m.content})
            blocks += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments} for c in m.tool_calls]
            if blocks:
                wire.append({"role": "assistant", "content": blocks})
        else:
            result = {
                "type": "tool_result",
                "tool_use_id": m.tool_call_id,
                "content": m.content,
                "is_error": m.is_error,
            }
            previous = wire[-1] if wire else None
            if previous and previous["role"] == "user" and isinstance(previous["content"], list):
                previous["content"].append(result)  # all results of one assistant turn travel together
            else:
                wire.append({"role": "user", "content": [result]})
    return wire


def to_wire_tools(tools: list[ToolDef]) -> list[dict[str, Any]]:
    return [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools]


class AnthropicProvider:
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
        self._url = (base_url or DEFAULT_BASE_URL).rstrip("/") + "/v1/messages"
        self._model = model
        self._headers = {"x-api-key": api_key, "anthropic-version": API_VERSION}
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._transport = transport

    def _body(self, system: str, messages: list[Message], tools: list[ToolDef], stream: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "system": system,
            "messages": to_wire_messages(messages),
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
        blocks: dict[int, dict[str, str]] = {}  # index -> tool_use id / name / json fragments
        stop = ""
        saw_tool = False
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
                async for event, data in iter_sse(response):
                    payload = parse_json(data)
                    kind = event or str(payload.get("type", ""))
                    if kind == "error":
                        error_type = str((payload.get("error") or {}).get("type", ""))
                        raise (
                            LlmError("rate_limit", "The model provider is rate-limiting requests.")
                            if error_type == "rate_limit_error"
                            else LlmError("unavailable", "The model provider reported an error.")
                        )
                    if kind == "content_block_start":
                        block = payload.get("content_block") or {}
                        if block.get("type") == "tool_use":
                            blocks[payload["index"]] = {
                                "id": block.get("id", ""),
                                "name": block.get("name", ""),
                                "json": "",
                            }
                    elif kind == "content_block_delta":
                        delta = payload.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield TextDelta(delta["text"])
                        elif delta.get("type") == "input_json_delta" and payload.get("index") in blocks:
                            blocks[payload["index"]]["json"] += delta.get("partial_json", "")
                    elif kind == "content_block_stop":
                        block_state = blocks.pop(payload.get("index"), None)  # type: ignore[arg-type]
                        if block_state is not None:
                            saw_tool = True
                            yield ToolCallReady(
                                ToolCall(block_state["id"], block_state["name"], parse_arguments(block_state["json"]))
                            )
                    elif kind == "message_delta":
                        stop = (payload.get("delta") or {}).get("stop_reason") or stop
        except httpx2.HTTPError as exc:
            log.warning("LLM request failed: %s", type(exc).__name__)
            raise LlmError("unavailable", "The model provider is not reachable.") from exc
        yield Finished("tool_calls" if saw_tool else _STOP.get(stop, "other"))

    async def complete_text(self, system: str, user: str) -> str:
        body = self._body(system, [Message("user", user)], [], False)
        try:
            async with self._client() as client:
                response = await client.post(self._url, headers=self._headers, json=body)
        except httpx2.HTTPError as exc:
            raise LlmError("unavailable", "The model provider is not reachable.") from exc
        if response.status_code != 200:
            raise error_for_status(response.status_code)
        content = parse_json(response.text).get("content") or []
        return "".join(str(b.get("text", "")) for b in content if b.get("type") == "text")
