"""OpenAI-compatible adapter: request conversion, streaming parse, tool-call
assembly from fragments, error mapping. Responses are recorded-style SSE
bodies served through a mock transport."""

from __future__ import annotations

import asyncio
import json

import httpx2
import pytest

from mcp_siebel_harness.llm import Finished, LlmError, Message, TextDelta, ToolCall, ToolCallReady, ToolDef
from mcp_siebel_harness.llm.openai_compat import OpenAICompatProvider


def sse(*chunks: object) -> bytes:
    body = "".join(f"data: {c if isinstance(c, str) else json.dumps(c)}\n\n" for c in chunks)
    return body.encode()


def provider(handler, **kwargs) -> OpenAICompatProvider:  # type: ignore[no-untyped-def]
    return OpenAICompatProvider(
        "https://llm.test/v1", "m", "sk-test-key", max_tokens=100, temperature=0.1,
        transport=httpx2.MockTransport(handler), **kwargs,
    )  # fmt: skip


def collect(p: OpenAICompatProvider, messages: list[Message] | None = None, tools: list[ToolDef] | None = None):
    async def run():
        return [e async for e in p.stream("sys", messages or [Message("user", "hi")], tools or [])]

    return asyncio.run(run())


def test_text_stream_and_request_shape() -> None:
    seen: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200,
            content=sse(
                {"choices": [{"delta": {"role": "assistant", "content": "Hel"}}]},
                {"choices": [{"delta": {"content": "lo"}}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]},
                "[DONE]",
            ),
        )

    events = collect(provider(handler))
    assert events == [TextDelta("Hel"), TextDelta("lo"), Finished("end")]
    assert seen["url"] == "https://llm.test/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-test-key"
    body = seen["body"]
    assert body["stream"] is True and body["model"] == "m" and body["max_tokens"] == 100
    assert body["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]
    assert "tools" not in body


def test_tool_call_fragments_are_assembled() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            content=sse(
                {"choices": [{"delta": {"content": "Looking up. "}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "query_accounts", "arguments": ""}}]}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '{"page_'}}]}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'size": 5}'}}]}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 1, "id": "call_2", "function": {"name": "whoami", "arguments": "{}"}}]}}]},
                {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
                "[DONE]",
            ),
        )  # fmt: skip

    events = collect(provider(handler))
    assert events == [
        TextDelta("Looking up. "),
        ToolCallReady(ToolCall("call_1", "query_accounts", {"page_size": 5})),
        ToolCallReady(ToolCall("call_2", "whoami", {})),
        Finished("tool_calls"),
    ]


def test_history_with_tool_exchange_is_converted() -> None:
    seen: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["body"] = json.loads(request.content)
        return httpx2.Response(200, content=sse({"choices": [{"delta": {}, "finish_reason": "stop"}]}))

    history = [
        Message("user", "count"),
        Message("assistant", "", [ToolCall("c1", "count", {"x": 1})]),
        Message("tool", "42", tool_call_id="c1", tool_name="count"),
    ]
    tools = [ToolDef("count", "Counts", {"type": "object", "properties": {}})]
    collect(provider(handler), history, tools)
    messages = seen["body"]["messages"]
    assert messages[2] == {
        "role": "assistant",
        "content": None,
        "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "count", "arguments": '{"x": 1}'}}],
    }
    assert messages[3] == {"role": "tool", "tool_call_id": "c1", "content": "42"}
    assert seen["body"]["tools"] == [
        {"type": "function", "function": {"name": "count", "description": "Counts", "parameters": {"type": "object", "properties": {}}}}
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, "auth"),
        (403, "auth"),
        (429, "rate_limit"),
        (400, "bad_request"),
        (500, "unavailable"),
        (503, "unavailable"),
    ],
)
def test_http_errors_are_mapped_without_leaking_the_body(status: int, kind: str) -> None:
    secret_body = "echo of sk-test-key and internal detail"

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, text=secret_body)

    with pytest.raises(LlmError) as excinfo:
        collect(provider(handler))
    assert excinfo.value.kind == kind
    assert "sk-test-key" not in str(excinfo.value) and "internal detail" not in str(excinfo.value)


def test_unreachable_provider_is_unavailable() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("boom", request=request)

    with pytest.raises(LlmError) as excinfo:
        collect(provider(handler))
    assert excinfo.value.kind == "unavailable"


def test_garbage_stream_and_bad_tool_arguments_are_protocol_errors() -> None:
    def garbage(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=sse("not json"))

    with pytest.raises(LlmError) as excinfo:
        collect(provider(garbage))
    assert excinfo.value.kind == "protocol"

    def bad_args(request: httpx2.Request) -> httpx2.Response:
        call = {"index": 0, "id": "c", "function": {"name": "t", "arguments": "{broken"}}
        return httpx2.Response(200, content=sse({"choices": [{"delta": {"tool_calls": [call]}}]}, "[DONE]"))

    with pytest.raises(LlmError) as excinfo:
        collect(provider(bad_args))
    assert excinfo.value.kind == "protocol"


def test_complete_text() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        assert body["stream"] is False and "tools" not in body
        return httpx2.Response(200, json={"choices": [{"message": {"content": "ALLOW"}}]})

    assert asyncio.run(provider(handler).complete_text("classify", "hello")) == "ALLOW"
