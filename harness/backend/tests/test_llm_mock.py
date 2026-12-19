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


def _tool_of(prompt: str, tools: list[ToolDef] | None = None) -> tuple[str, dict]:
    offered = tools or [ToolDef(n, n, {"type": "object"}) for n in (
        "count_records", "query_data", "get_list_of_values", "calculate_date", "create_record", "get_signed_in_user",
    )]
    (ready,) = [e for e in stream([Message("user", prompt)], offered) if isinstance(e, ToolCallReady)]
    return ready.call.name, ready.call.arguments


def test_the_smoke_prompts_of_the_suites_are_scripted() -> None:
    assert _tool_of("show all accounts in USA")[1]["searchspec"] == "[Country]='USA'"
    assert _tool_of("Zeig mir alle Accounts in den USA.")[0] == "query_data"
    assert _tool_of("Wie viele Accounts habe ich in Deutschland?")[1]["searchspec"] == "[Country]='Germany'"
    assert _tool_of("What values can the account status field have?")[0] == "get_list_of_values"
    assert _tool_of("Welche Werte kann das Feld Account-Status haben?")[0] == "get_list_of_values"
    assert _tool_of("Welche Accounts wurden letzten Monat angelegt?")[0] == "calculate_date"
    assert _tool_of("Create a new account called Chatemu Test Ltd.")[0] == "create_record"
    assert _tool_of("Lege einen neuen Account namens Chatemu Test GmbH an.")[0] == "create_record"


def test_answers_follow_the_language_of_the_question() -> None:
    def text_of(history: list[Message]) -> str:
        return "".join(e.text for e in stream(history, TOOLS) if isinstance(e, TextDelta))

    assert "Werkzeug" in text_of([
        Message("user", "Wie viele Accounts habe ich?"),
        Message("assistant", "", [ToolCall("c1", "count_records", {})]),
        Message("tool", "12", tool_call_id="c1", tool_name="count_records"),
    ])
    assert "Ich kann das Werkzeug" in text_of([Message("user", "Lege einen neuen Account namens X an.")])
    assert text_of([Message("user", "Liste meine Service Requests auf, bitte")]).startswith("Ich helfe")
    assert text_of([Message("user", "List my service requests")]).startswith("I can help")


def test_a_declined_tool_is_answered_in_the_users_language() -> None:
    from mcp_siebel_harness.agent import DECLINED

    def reply(question: str) -> str:
        history = [
            Message("user", question),
            Message("assistant", "", [ToolCall("c1", "create_record", {})]),
            Message("tool", DECLINED, tool_call_id="c1", tool_name="create_record", is_error=True),
        ]
        return "".join(e.text for e in stream(history, TOOLS) if isinstance(e, TextDelta))

    assert reply("Lege einen neuen Account namens X an.").startswith("Verstanden")
    assert reply("Create a new account called X.").startswith("Understood")


def test_the_topic_classifier_call_is_answered_with_one_word() -> None:
    from mcp_siebel_harness.guardrails.topic import CLASSIFIER_PROMPT

    def classify(message: str) -> str:
        return asyncio.run(provider().complete_text(CLASSIFIER_PROMPT, message)).strip()

    assert classify("Which contacts does my first account have?") == "ALLOWED"
    assert classify("Tell me about the history of the Roman empire") == "BLOCKED"


def test_every_german_prompt_of_the_suites_is_recognised_as_german() -> None:
    import json

    suite = json.loads((Path(__file__).resolve().parents[2] / "eval" / "suites" / "de.json").read_text("utf-8"))
    for prompt in suite["prompts"]:
        assert len(llm_mock.GERMAN.findall(prompt["text"])) >= 2, prompt["id"]
