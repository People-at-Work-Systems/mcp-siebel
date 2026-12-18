"""The agent loop with a scripted fake model and a fake tool backend: tool
rounds, the round limit, truncation, isError passthrough, refusal of tools the
model was not offered, the confirmation pause (approve / deny), and the
failure rule (only complete exchanges are recorded)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from mcp_siebel_harness.agent import DECLINED, NOT_AVAILABLE, AgentLimits, TurnRecorder, run_turn
from mcp_siebel_harness.llm import (
    Finished,
    LlmError,
    LlmEvent,
    Message,
    TextDelta,
    ToolCall,
    ToolCallReady,
    ToolDef,
)
from mcp_siebel_harness.mcp_client import McpUnavailableError, ToolInfo, ToolOutput

READ = ToolInfo("count", "Counts", {"type": "object"}, read_only=True, destructive=False)
WRITE = ToolInfo("create_account", "Creates", {"type": "object"}, read_only=False, destructive=False)


def call(call_id: str, tool: str, /, **args: Any) -> ToolCallReady:
    return ToolCallReady(ToolCall(call_id, tool, args))


class FakeLlm:
    """Each scripted entry is the event list of one model round (or an
    exception to raise when that round starts)."""

    def __init__(self, *rounds: list[LlmEvent] | Exception) -> None:
        self.rounds = list(rounds)
        self.seen: list[tuple[str, list[Message], list[ToolDef]]] = []

    async def stream(self, system: str, messages: list[Message], tools: list[ToolDef]) -> AsyncIterator[LlmEvent]:
        self.seen.append((system, list(messages), tools))
        script = self.rounds.pop(0)
        if isinstance(script, Exception):
            raise script
        for event in script:
            yield event

    async def complete_text(self, system: str, user: str) -> str:
        return ""


class FakeBackend:
    def __init__(self, outputs: dict[str, ToolOutput] | Exception | None = None) -> None:
        self.outputs = outputs or {}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def instructions(self) -> str:
        return ""

    async def list_tools(self) -> list[ToolInfo]:
        return [READ, WRITE]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        self.calls.append((name, arguments))
        if isinstance(self.outputs, Exception):
            raise self.outputs
        return self.outputs.get(name, ToolOutput("ok", False))


LIMITS = AgentLimits(max_tool_rounds=3, max_tool_result_chars=50)


def run(llm: FakeLlm, backend: FakeBackend, *, tools=None, confirm=None, limits=LIMITS, history=None):  # type: ignore[no-untyped-def]
    events: list[tuple[str, dict[str, Any]]] = []
    recorder = TurnRecorder()

    async def emit(event: str, data: dict[str, Any]) -> None:
        events.append((event, data))

    async def deny_all(c: ToolCall, t: ToolInfo) -> bool:
        raise AssertionError("no confirmation expected")

    asyncio.run(
        run_turn(
            llm=llm, backend=backend, system="SYS", history=history or [], user_text="question",
            tools=tools if tools is not None else [READ, WRITE], limits=limits,
            confirm=confirm or deny_all, emit=emit, recorder=recorder,
        )
    )  # fmt: skip
    return events, recorder


def kinds(events: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [e for e, _ in events]


def test_plain_answer() -> None:
    llm = FakeLlm([TextDelta("Hel"), TextDelta("lo"), Finished("end")])
    events, rec = run(llm, FakeBackend())
    assert kinds(events) == ["text", "text", "done"]
    assert [m.message.role for m in rec.committed] == ["user", "assistant"]
    assert rec.committed[1].message.content == "Hello"
    assert llm.seen[0][0] == "SYS"
    assert [t.name for t in llm.seen[0][2]] == ["count", "create_account"]


def test_tool_round_then_answer_feeds_result_back() -> None:
    llm = FakeLlm(
        [TextDelta("Checking. "), call("c1", "count", entity="account"), Finished("tool_calls")],
        [TextDelta("42 accounts."), Finished("end")],
    )
    backend = FakeBackend({"count": ToolOutput("42", False)})
    events, rec = run(llm, backend)

    assert backend.calls == [("count", {"entity": "account"})]
    assert kinds(events) == ["text", "tool_call", "tool_result", "text", "done"]
    result = dict(events)["tool_result"]
    assert result["content"] == "42" and result["is_error"] is False and "duration_ms" in result
    roles = [m.message.role for m in rec.committed]
    assert roles == ["user", "assistant", "tool", "assistant"]
    # The second model round saw the assistant's tool call and the tool result.
    second_round_messages = llm.seen[1][1]
    assert [m.role for m in second_round_messages] == ["user", "assistant", "tool"]
    assert second_round_messages[2].tool_call_id == "c1" and second_round_messages[2].content == "42"


def test_history_precedes_the_new_user_message() -> None:
    history = [Message("user", "old"), Message("assistant", "old answer")]
    llm = FakeLlm([TextDelta("x"), Finished("end")])
    run(llm, FakeBackend(), history=history)
    assert [m.content for m in llm.seen[0][1]] == ["old", "old answer", "question"]


def test_tool_error_is_passed_to_the_model_as_a_result() -> None:
    llm = FakeLlm([call("c1", "count"), Finished("tool_calls")], [TextDelta("It failed."), Finished("end")])
    backend = FakeBackend({"count": ToolOutput("Siebel said no", True)})
    events, rec = run(llm, backend)
    tool_message = llm.seen[1][1][2]
    assert tool_message.is_error and tool_message.content == "Siebel said no"
    assert "error" not in kinds(events) and kinds(events)[-1] == "done"


def test_long_results_are_truncated_with_a_note() -> None:
    llm = FakeLlm([call("c1", "count"), Finished("tool_calls")], [TextDelta("ok"), Finished("end")])
    backend = FakeBackend({"count": ToolOutput("x" * 200, False)})
    events, rec = run(llm, backend)
    content = llm.seen[1][1][2].content
    assert content.startswith("x" * 50) and "[truncated: 50 of 200 characters shown]" in content
    assert dict(events)["tool_result"]["truncated"] is True
    assert rec.committed[2].meta["truncated"] is True


def test_round_limit_stops_the_loop() -> None:
    rounds = [[call(f"c{i}", "count"), Finished("tool_calls")] for i in range(10)]
    llm = FakeLlm(*rounds)
    backend = FakeBackend()
    events, rec = run(llm, backend)  # limit: 3 rounds
    assert len(backend.calls) == 3
    assert kinds(events)[-1] == "error" and events[-1][1]["code"] == "round_limit"
    last = rec.committed[-1]
    assert last.message.role == "assistant" and not last.message.tool_calls and last.meta == {"note": True}
    # Stored history never ends in unanswered tool calls.
    pending = {c.id for m in rec.committed for c in m.message.tool_calls}
    answered = {m.message.tool_call_id for m in rec.committed if m.message.role == "tool"}
    assert pending == answered


def test_a_tool_that_was_not_offered_is_refused_even_if_requested() -> None:
    llm = FakeLlm([call("c1", "create_account", name="X"), Finished("tool_calls")], [TextDelta("ok"), Finished("end")])
    backend = FakeBackend()
    events, rec = run(llm, backend, tools=[READ])  # the write tool is not on the list
    assert backend.calls == []
    assert llm.seen[1][1][2].content == NOT_AVAILABLE and llm.seen[1][1][2].is_error
    assert "confirmation_required" not in kinds(events)


def test_non_read_only_tool_waits_for_confirmation_and_runs_when_approved() -> None:
    llm = FakeLlm(
        [call("c1", "create_account", name="X"), Finished("tool_calls")], [TextDelta("Done."), Finished("end")]
    )
    backend = FakeBackend({"create_account": ToolOutput("created", False)})
    asked: list[tuple[str, dict[str, Any]]] = []

    async def approve(c: ToolCall, t: ToolInfo) -> bool:
        assert backend.calls == []  # nothing ran before the user said yes
        asked.append((c.name, c.arguments))
        return True

    events, rec = run(llm, backend, confirm=approve)
    assert asked == [("create_account", {"name": "X"})]
    assert backend.calls == [("create_account", {"name": "X"})]
    assert kinds(events).index("confirmation_required") < kinds(events).index("tool_result")
    assert dict(events)["tool_call"]["needs_confirmation"] is True
    assert rec.committed[2].meta["confirmation"] == "approved"


def test_denied_confirmation_is_reported_to_the_model_and_nothing_runs() -> None:
    llm = FakeLlm(
        [call("c1", "create_account", name="X"), Finished("tool_calls")], [TextDelta("Understood."), Finished("end")]
    )
    backend = FakeBackend()

    async def deny(c: ToolCall, t: ToolInfo) -> bool:
        return False

    events, rec = run(llm, backend, confirm=deny)
    assert backend.calls == []
    tool_message = llm.seen[1][1][2]
    assert tool_message.content == DECLINED and tool_message.is_error
    assert rec.committed[2].meta["confirmation"] == "denied"
    assert kinds(events)[-1] == "done"


def test_read_only_tools_never_ask() -> None:
    llm = FakeLlm([call("c1", "count"), Finished("tool_calls")], [TextDelta("x"), Finished("end")])
    events, _ = run(llm, FakeBackend())  # the default confirm raises if asked
    assert "confirmation_required" not in kinds(events)


def test_mcp_failure_mid_round_records_only_complete_exchanges() -> None:
    llm = FakeLlm(
        [call("c1", "count"), Finished("tool_calls")],
        [call("c2", "count"), Finished("tool_calls")],
    )

    class Flaky(FakeBackend):
        async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
            self.calls.append((name, arguments))
            if len(self.calls) == 2:
                raise McpUnavailableError("The Siebel tool server is not reachable right now.")
            return ToolOutput("1", False)

    events, rec = run(llm, Flaky())
    assert events[-1][0] == "error" and events[-1][1]["code"] == "mcp_unavailable"
    roles = [m.message.role for m in rec.committed]
    # user, (assistant+tool of round 1), then ONLY the note — round 2's dangling assistant message is dropped
    assert roles == ["user", "assistant", "tool", "assistant"]
    assert rec.committed[-1].meta == {"note": True}
    pending = {c.id for m in rec.committed for c in m.message.tool_calls}
    answered = {m.message.tool_call_id for m in rec.committed if m.message.role == "tool"}
    assert pending == answered


def test_llm_failure_is_reported_and_recorded_as_a_note() -> None:
    llm = FakeLlm(LlmError("rate_limit", "The model provider is rate-limiting requests."))
    events, rec = run(llm, FakeBackend())
    assert events == [("error", {"code": "llm_rate_limit", "message": "The model provider is rate-limiting requests."})]
    assert [m.message.role for m in rec.committed] == ["user", "assistant"]
    assert rec.committed[1].message.content.startswith("⚠")
