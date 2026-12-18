"""The agent loop (PLAN.md section 8.4): one chat turn.

A turn is: the user's message → the model (streamed) → zero or more rounds of
tool calls → the model's final answer. Per round every requested tool is
checked, confirmed with the user when it is not read-only, run through the MCP
backend, size-limited and fed back to the model. The loop stops at the round
limit.

The module knows nothing of HTTP, SSE or SQLite: it talks to an ``LlmProvider``
and a ``ToolBackend``, reports progress through an ``emit`` callback and
records what should be persisted in a ``TurnRecorder``. That keeps it testable
with a fake model and a fake tool server.

Failure rule: only complete exchanges are recorded. A model or MCP failure
mid-round discards that round's half-finished messages (a dangling assistant
message with unanswered tool calls would make the stored history unusable for
the next turn) and records a short assistant note instead.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from .llm import LlmError, LlmProvider, Message, TextDelta, ToolCall, ToolCallReady, ToolDef
from .mcp_client import McpUnavailableError, ToolBackend, ToolInfo
from .store import StoredMessage

log = logging.getLogger("mcp_siebel_harness.agent")

Emit = Callable[[str, dict[str, Any]], Awaitable[None]]
Confirm = Callable[[ToolCall, ToolInfo], Awaitable[bool]]
# Audit hook: (call, outcome, duration_ms). Outcomes: ok, error, declined
# (the user said no), refused (not on the offered list).
ToolAudit = Callable[[ToolCall, str, int | None], None]

DECLINED = "The user declined to run this tool. Do not retry it; tell the user what you could not do."
NOT_AVAILABLE = "This tool is not available in this conversation."


@dataclass(frozen=True)
class AgentLimits:
    max_tool_rounds: int
    max_tool_result_chars: int


@dataclass
class TurnRecorder:
    """What a turn produced that is safe to store. ``committed`` only ever
    holds complete exchanges."""

    committed: list[StoredMessage] = field(default_factory=list)


def truncate(text: str, limit: int) -> tuple[str, bool]:
    """Cut a tool result to ``limit`` characters and say so — the model must
    know the data is incomplete."""
    if len(text) <= limit:
        return text, False
    return f"{text[:limit]}\n[truncated: {limit} of {len(text)} characters shown]", True


def _note(text: str) -> StoredMessage:
    return StoredMessage(Message("assistant", text), {"note": True})


async def run_turn(
    *,
    llm: LlmProvider,
    backend: ToolBackend,
    system: str,
    history: list[Message],
    user_text: str,
    tools: list[ToolInfo],
    limits: AgentLimits,
    confirm: Confirm,
    emit: Emit,
    recorder: TurnRecorder,
    audit: ToolAudit | None = None,
) -> None:
    """Run one turn. Progress goes to ``emit``; results to ``recorder``.
    Provider and MCP failures are reported (``error`` event, an assistant note
    in the record) and end the turn normally; cancellation propagates."""
    by_name = {t.name: t for t in tools}
    defs = [ToolDef(t.name, t.description, t.input_schema) for t in tools]
    user = Message("user", user_text)
    recorder.committed.append(StoredMessage(user))
    messages = [*history, user]
    rounds = 0

    try:
        while True:
            text, calls = "", []
            async for event in llm.stream(system, messages, defs):
                if isinstance(event, TextDelta):
                    text += event.text
                    await emit("text", {"delta": event.text})
                elif isinstance(event, ToolCallReady):
                    calls.append(event.call)
            assistant = Message("assistant", text, calls)

            if not calls:
                recorder.committed.append(StoredMessage(assistant))
                await emit("done", {})
                return

            if rounds >= limits.max_tool_rounds:
                limit_note = f"Stopped: the tool round limit ({limits.max_tool_rounds}) was reached."
                stopped = Message("assistant", f"{text}\n\n{limit_note}".strip())
                recorder.committed.append(StoredMessage(stopped, {"note": True}))
                await emit("error", {"code": "round_limit", "message": limit_note})
                return
            rounds += 1

            round_messages = [StoredMessage(assistant)]
            for call in calls:
                round_messages.append(await _run_tool(call, by_name, backend, limits, confirm, emit, audit))
            # The round is complete: record it and let the model see the results.
            recorder.committed.extend(round_messages)
            messages.extend(m.message for m in round_messages)
    except LlmError as exc:
        await _fail(recorder, emit, f"llm_{exc.kind}", str(exc))
    except McpUnavailableError as exc:
        await _fail(recorder, emit, "mcp_unavailable", str(exc))


async def _fail(recorder: TurnRecorder, emit: Emit, code: str, message: str) -> None:
    recorder.committed.append(_note(f"⚠ {message}"))
    await emit("error", {"code": code, "message": message})


async def _run_tool(
    call: ToolCall,
    by_name: dict[str, ToolInfo],
    backend: ToolBackend,
    limits: AgentLimits,
    confirm: Confirm,
    emit: Emit,
    audit: ToolAudit | None = None,
) -> StoredMessage:
    def audited(outcome: str, duration_ms: int | None = None) -> None:
        if audit is not None:
            audit(call, outcome, duration_ms)

    tool = by_name.get(call.name)
    await emit(
        "tool_call",
        {
            "id": call.id,
            "name": call.name,
            "arguments": call.arguments,
            "needs_confirmation": bool(tool and not tool.read_only),
        },
    )

    def result(content: str, is_error: bool, **meta: Any) -> StoredMessage:
        message = Message("tool", content, tool_call_id=call.id, tool_name=call.name, is_error=is_error)
        return StoredMessage(message, meta)

    async def reported(message: StoredMessage) -> StoredMessage:
        await emit(
            "tool_result",
            {
                "id": call.id,
                "name": call.name,
                "content": message.message.content,
                "is_error": message.message.is_error,
                **message.meta,
            },
        )
        return message

    # A tool the model was never offered (or that is not on the frozen list)
    # is refused even though the model asked for it.
    if tool is None:
        audited("refused")
        return await reported(result(NOT_AVAILABLE, True, refused=True))

    if not tool.read_only:
        await emit("confirmation_required", {"id": call.id, "name": call.name, "arguments": call.arguments})
        if not await confirm(call, tool):
            audited("declined")
            return await reported(result(DECLINED, True, confirmation="denied"))

    started = time.monotonic()
    try:
        output = await backend.call_tool(call.name, call.arguments)
    except McpUnavailableError:
        audited("error", int((time.monotonic() - started) * 1000))
        raise
    duration_ms = int((time.monotonic() - started) * 1000)
    content, truncated = truncate(output.text, limits.max_tool_result_chars)
    meta: dict[str, Any] = {"duration_ms": duration_ms, "truncated": truncated}
    if not tool.read_only:
        meta["confirmation"] = "approved"
    audited("error" if output.is_error else "ok", duration_ms)
    return await reported(result(content, output.is_error, **meta))
