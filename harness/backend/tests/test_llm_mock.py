"""The stack's llm-mock, driven through the harness's own OpenAI-compatible
adapter (over ASGI, no network): scripted tool calls with fragmented
arguments, text answers after a tool result, and the rule that a tool is only
called when the request offers it."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import httpx2

from mcp_siebel_harness.llm import Finished, Message, TextDelta, ToolCall, ToolCallReady, ToolDef
from mcp_siebel_harness.llm.openai_compat import OpenAICompatProvider

_PATH = Path(__file__).resolve().parents[2] / "deploy" / "llm-mock" / "llm_mock.py"
_spec = importlib.util.spec_from_file_location("llm_mock", _PATH)
assert _spec and _spec.loader
llm_mock = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(llm_mock)

TOOLS = [
    ToolDef("count_records", "Counts", {"type": "object"}),
    ToolDef("get_signed_in_user", "Who", {"type": "object"}),
]


def provider() -> OpenAICompatProvider:
    return OpenAICompatProvider(
        "http://llm-mock/v1", "mock-model", "", max_tokens=100, temperature=0.0,
        transport=httpx2.ASGITransport(app=llm_mock.app),
    )  # fmt: skip


def stream(messages: list[Message], tools: list[ToolDef]):  # type: ignore[no-untyped-def]
    async def run():  # type: ignore[no-untyped-def]
        return [e async for e in provider().stream("sys", messages, tools)]

    return asyncio.run(run())


def test_question_becomes_a_tool_call_with_assembled_arguments() -> None:
    events = stream([Message("user", "How many accounts do I have?")], TOOLS)
    assert events[-1] == Finished("tool_calls")
    (ready,) = [e for e in events if isinstance(e, ToolCallReady)]
    assert ready.call.name == "count_records"
    assert ready.call.arguments == {"business_object": "Account", "business_component": "Account"}
    assert ready.call.id.startswith("call_")


def test_german_prompt_and_whoami() -> None:
    (german,) = [
        e for e in stream([Message("user", "Wie viele Konten habe ich?")], TOOLS) if isinstance(e, ToolCallReady)
    ]
    assert german.call.name == "count_records"
    (whoami,) = [e for e in stream([Message("user", "Who am I signed in as?")], TOOLS) if isinstance(e, ToolCallReady)]
    assert whoami.call.name == "get_signed_in_user"


def test_tool_result_becomes_a_text_answer() -> None:
    history = [
        Message("user", "How many accounts do I have?"),
        Message("assistant", "", [ToolCall("c1", "count_records", {})]),
        Message("tool", "42", tool_call_id="c1", tool_name="count_records"),
    ]
    events = stream(history, TOOLS)
    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert "42" in text and events[-1] == Finished("end")


def test_a_tool_that_is_not_offered_is_not_called() -> None:
    events = stream([Message("user", "Please create an account")], TOOLS)  # create_record not offered
    assert not any(isinstance(e, ToolCallReady) for e in events)
    assert "not able to use" in "".join(e.text for e in events if isinstance(e, TextDelta))


def test_unscripted_prompt_and_non_streaming_call() -> None:
    text = "".join(e.text for e in stream([Message("user", "What is the weather?")], TOOLS) if isinstance(e, TextDelta))
    assert "llm-mock" in text
    assert asyncio.run(provider().complete_text("classify", "hello")).startswith("I can help")
