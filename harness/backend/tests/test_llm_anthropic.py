"""Anthropic Messages adapter: request conversion (system prompt, tool_use /
tool_result blocks), streaming parse with input_json_delta assembly, error
mapping."""

from __future__ import annotations

import asyncio
import json

import httpx2
import pytest

from mcp_siebel_harness.llm import Finished, LlmError, Message, TextDelta, ToolCall, ToolCallReady, ToolDef
from mcp_siebel_harness.llm.anthropic import AnthropicProvider


def sse(*events: tuple[str, dict]) -> bytes:
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode()


def provider(handler) -> AnthropicProvider:  # type: ignore[no-untyped-def]
    return AnthropicProvider(
        "", "claude-test", "sk-ant-test-key", max_tokens=100, temperature=0.1, transport=httpx2.MockTransport(handler)
    )


def collect(p: AnthropicProvider, messages: list[Message] | None = None, tools: list[ToolDef] | None = None):
    async def run():
        return [e async for e in p.stream("sys", messages or [Message("user", "hi")], tools or [])]

    return asyncio.run(run())


def test_text_stream_and_request_shape() -> None:
    seen: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200,
            content=sse(
                ("message_start", {"type": "message_start", "message": {}}),
                ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
                ("ping", {"type": "ping"}),
                ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi"}}),
                ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": " there"}}),
                ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}),
                ("message_stop", {"type": "message_stop"}),
            ),
        )  # fmt: skip

    assert collect(provider(handler)) == [TextDelta("Hi"), TextDelta(" there"), Finished("end")]
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"]["x-api-key"] == "sk-ant-test-key"
    assert seen["headers"]["anthropic-version"] == "2023-06-01"
    assert seen["body"]["system"] == "sys" and seen["body"]["max_tokens"] == 100
    assert seen["body"]["messages"] == [{"role": "user", "content": "hi"}]


def test_tool_use_blocks_are_assembled() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            content=sse(
                ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
                ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Checking."}}),
                ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                ("content_block_start", {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "count", "input": {}}}),
                ("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"ent'}}),
                ("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": 'ity": "account"}'}}),
                ("content_block_stop", {"type": "content_block_stop", "index": 1}),
                ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}),
            ),
        )  # fmt: skip

    assert collect(provider(handler)) == [
        TextDelta("Checking."),
        ToolCallReady(ToolCall("toolu_1", "count", {"entity": "account"})),
        Finished("tool_calls"),
    ]


def test_tool_exchange_converts_to_blocks_and_merges_results() -> None:
    seen: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200, content=sse(("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}))
        )

    history = [
        Message("user", "go"),
        Message("assistant", "ok", [ToolCall("a", "t1", {"x": 1}), ToolCall("b", "t2", {})]),
        Message("tool", "r1", tool_call_id="a", tool_name="t1"),
        Message("tool", "boom", tool_call_id="b", tool_name="t2", is_error=True),
    ]
    tools = [ToolDef("t1", "d", {"type": "object"})]
    collect(provider(handler), history, tools)
    messages = seen["body"]["messages"]
    assert messages[1] == {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "ok"},
            {"type": "tool_use", "id": "a", "name": "t1", "input": {"x": 1}},
            {"type": "tool_use", "id": "b", "name": "t2", "input": {}},
        ],
    }
    # Both results of one assistant turn travel in ONE user message.
    assert messages[2] == {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "a", "content": "r1", "is_error": False},
            {"type": "tool_result", "tool_use_id": "b", "content": "boom", "is_error": True},
        ],
    }
    assert len(messages) == 3
    assert seen["body"]["tools"] == [{"name": "t1", "description": "d", "input_schema": {"type": "object"}}]


@pytest.mark.parametrize(
    ("status", "kind"), [(401, "auth"), (429, "rate_limit"), (400, "bad_request"), (529, "unavailable")]
)
def test_http_errors_are_mapped(status: int, kind: str) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, text="detail with sk-ant-test-key")

    with pytest.raises(LlmError) as excinfo:
        collect(provider(handler))
    assert excinfo.value.kind == kind
    assert "sk-ant-test-key" not in str(excinfo.value)


def test_error_event_in_stream() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200, content=sse(("error", {"type": "error", "error": {"type": "overloaded_error", "message": "x"}}))
        )

    with pytest.raises(LlmError) as excinfo:
        collect(provider(handler))
    assert excinfo.value.kind == "unavailable"


def test_complete_text() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"content": [{"type": "text", "text": "BLOCK"}]})

    assert asyncio.run(provider(handler).complete_text("classify", "hello")) == "BLOCK"
