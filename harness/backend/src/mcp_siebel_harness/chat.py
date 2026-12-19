"""The chat service: runs one turn as a background task and streams its
events to the browser as Server-Sent Events (PLAN.md sections 6.2 and 8.4).

Why a task and a queue: an MCP session and its transport live inside one
asyncio task, and a turn can pause for a long time (waiting for the user to
confirm a write). The turn therefore runs in its own task, pushing events into
a queue; the HTTP response only drains the queue. When the browser goes away,
the response generator cancels the task, and whatever complete exchanges the
turn had produced are still stored.

Confirmations: the task parks on a future per tool call; the UI answers with a
separate POST (``resolve_confirmation``). Nobody but the owner of the
conversation can resolve it, and a confirmation nobody answers counts as a
denial after ``CONFIRMATION_TIMEOUT`` seconds.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from .agent import AgentLimits, TurnRecorder, run_turn
from .audit import AuditLog
from .auth import AuthService, SessionContext
from .config import HarnessSettings
from .guardrails import RateLimiter, TopicFilter, filter_tools, known_roles
from .llm import LlmError, LlmProvider, Message, ToolCall
from .mcp_client import McpUnavailableError, TokenProvider, ToolBackend, ToolInfo
from .store import ConversationRecord, ConversationStore, StoredMessage

log = logging.getLogger("mcp_siebel_harness.chat")

CONFIRMATION_TIMEOUT = 300  # seconds
KEEPALIVE_SECONDS = 15  # SSE comment frames while a turn is quiet (proxies close idle streams)
TITLE_CHARS = 60

# What the person is told when a guardrail stops a request. The UI shows its
# own localized text for these codes; this is the fallback and what API
# clients see.
GUARD_MESSAGES = {
    "rate_limited": "You are sending messages too quickly. Please wait a moment and try again.",
    "no_role": "Your account has no role that allows the Siebel tools in this chat. Ask an administrator for access.",
    "topic_blocked": "This assistant only helps with Siebel CRM work, so this message was not sent to the model.",
    "topic_unavailable": "This message could not be checked right now. Please try again in a moment.",
}

McpOpener = Callable[[TokenProvider], AbstractAsyncContextManager[ToolBackend]]


class TurnInProgressError(Exception):
    """The conversation already has a running turn."""


def load_harness_prompt(path: str) -> str:
    if path:
        return Path(path).read_text(encoding="utf-8")
    return resources.files("mcp_siebel_harness").joinpath("prompts/harness-system.md").read_text(encoding="utf-8")


def sse_frame(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def freeze_tools(tools: list[ToolInfo]) -> list[dict[str, Any]]:
    return [
        {
            "name": t.name,
            "description": t.description,
            "input_schema": t.input_schema,
            "read_only": t.read_only,
            "destructive": t.destructive,
        }
        for t in tools
    ]


def thaw_tools(frozen: dict[str, Any]) -> list[ToolInfo]:
    return [ToolInfo(**t) for t in frozen["tools"]]


@dataclass
class _ActiveTurn:
    task: asyncio.Task[None] | None = None
    pending: dict[str, asyncio.Future[bool]] = field(default_factory=dict)


class ChatService:
    def __init__(
        self,
        settings: HarnessSettings,
        auth: AuthService,
        conversations: ConversationStore,
        open_mcp: McpOpener,
        llm_factory: Callable[[], LlmProvider],
        audit: AuditLog,
        topic_filter: TopicFilter,
    ) -> None:
        self._settings = settings
        self._auth = auth
        self.conversations = conversations
        self._open_mcp = open_mcp
        self._llm_factory = llm_factory
        self._llm: LlmProvider | None = None
        self._audit = audit
        self._topic = topic_filter
        self._limiter = RateLimiter(settings.guardrails.limits.requests_per_minute_per_user)
        self._harness_prompt = load_harness_prompt(settings.guardrails.system_prompt_path)
        self._active: dict[tuple[str, str], _ActiveTurn] = {}

    # -- confirmations ---------------------------------------------------------

    def resolve_confirmation(self, sub: str, conversation_id: str, call_id: str, approve: bool) -> bool:
        """Answer a pending confirmation. False when there is none (unknown
        call, already answered, or not this user's conversation)."""
        active = self._active.get((sub, conversation_id))
        future = active.pending.get(call_id) if active else None
        if future is None or future.done():
            return False
        future.set_result(approve)
        return True

    # -- turns -------------------------------------------------------------------

    async def stream_turn(
        self, session: SessionContext, conversation: ConversationRecord, text: str
    ) -> AsyncIterator[bytes]:
        """Start a turn and return its SSE byte stream. Raises
        ``TurnInProgressError`` before streaming when one is already running."""
        key = (session.sub, conversation.id)
        if key in self._active:
            raise TurnInProgressError
        active = self._active[key] = _ActiveTurn()
        queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()

        async def emit(event: str, data: dict[str, Any]) -> None:
            await queue.put((event, data))

        active.task = asyncio.create_task(self._run(session, conversation, text, active, emit, queue))
        return self._drain(active, queue)

    async def _drain(
        self, active: _ActiveTurn, queue: asyncio.Queue[tuple[str, dict[str, Any]] | None]
    ) -> AsyncIterator[bytes]:
        assert active.task is not None
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), KEEPALIVE_SECONDS)
                except TimeoutError:
                    yield b": keep-alive\n\n"
                    continue
                if item is None:
                    return
                yield sse_frame(*item)
        finally:
            # The browser went away (or we are done): stop the turn.
            if not active.task.done():
                active.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await active.task

    async def _run(
        self,
        session: SessionContext,
        conversation: ConversationRecord,
        text: str,
        active: _ActiveTurn,
        emit: Any,
        queue: asyncio.Queue[tuple[str, dict[str, Any]] | None],
    ) -> None:
        sub = session.sub
        recorder = TurnRecorder()
        try:
            history = [m.message for m in self.conversations.messages(sub, conversation.id)]
            await emit("turn", {"conversation_id": conversation.id})
            if await self._guard(session, conversation, text, emit):
                return

            async def token() -> str:
                return await self._auth.fresh_access_token(session.id_hash)

            async def confirm(call: ToolCall, tool: ToolInfo) -> bool:
                future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
                active.pending[call.id] = future
                try:
                    return await asyncio.wait_for(future, CONFIRMATION_TIMEOUT)
                except TimeoutError:
                    return False
                finally:
                    active.pending.pop(call.id, None)

            try:
                async with self._open_mcp(token) as backend:
                    frozen = conversation.frozen
                    if frozen is None:
                        frozen = {
                            "instructions": await backend.instructions(),
                            "tools": freeze_tools(await backend.list_tools()),
                        }
                        self.conversations.freeze(sub, conversation.id, frozen)
                    llm = self._provider()
                    limits = self._settings.guardrails.limits
                    await run_turn(
                        llm=llm,
                        backend=backend,
                        system=f"{frozen['instructions']}\n\n{self._harness_prompt}".strip(),
                        history=history,
                        user_text=text,
                        # The server's list is frozen per conversation; what this
                        # person may use of it is decided per turn, so a role
                        # change (new token) applies at once.
                        tools=filter_tools(thaw_tools(frozen), session.roles, self._settings.guardrails.roles),
                        limits=AgentLimits(limits.max_tool_rounds, limits.max_tool_result_chars),
                        confirm=confirm,
                        emit=emit,
                        recorder=recorder,
                        audit=lambda call, outcome, ms: self._audit.tool_call(
                            sub=sub,
                            siebel_login=session.siebel_login,
                            conversation_id=conversation.id,
                            tool=call.name,
                            arguments=call.arguments,
                            outcome=outcome,
                            duration_ms=ms,
                        ),
                    )
            except McpUnavailableError as exc:
                # Connecting or listing tools failed before the loop started.
                self._record_failure(recorder, text, str(exc))
                await emit("error", {"code": "mcp_unavailable", "message": str(exc)})
            except (LlmError, ValueError) as exc:
                # The provider could not be built (missing base_url) or failed
                # before the loop's own handling.
                message = str(exc) if isinstance(exc, LlmError) else "The model provider is not configured."
                self._record_failure(recorder, text, message)
                await emit("error", {"code": "llm_unavailable", "message": message})
        except asyncio.CancelledError:
            self._record_failure(recorder, text, "The turn was interrupted.")
            raise
        except Exception:
            log.exception("chat turn failed")
            self._record_failure(recorder, text, "Something went wrong while answering.")
            await emit("error", {"code": "internal", "message": "Something went wrong while answering."})
        finally:
            self._persist(sub, conversation, text, recorder)
            self._active.pop((sub, conversation.id), None)
            await queue.put(None)

    async def _guard(self, session: SessionContext, conversation: ConversationRecord, text: str, emit: Any) -> bool:
        """The checks in front of the model: rate limit, role, topic. True when
        the request was stopped (an error event was sent, an audit row written,
        nothing stored in the conversation)."""

        async def stop(code: str, outcome: str, detail: str = "") -> bool:
            self._audit.guardrail(
                sub=session.sub,
                siebel_login=session.siebel_login,
                conversation_id=conversation.id,
                name=code,
                outcome=outcome,
                detail=detail,
            )
            await emit("error", {"code": code, "message": GUARD_MESSAGES[code]})
            return True

        if not self._limiter.allow(session.sub):
            return await stop("rate_limited", "limited")
        if not known_roles(session.roles, self._settings.guardrails.roles):
            return await stop("no_role", "no_role", ",".join(session.roles))
        decision = await self._topic.check(text)
        if decision == "block":
            return await stop("topic_blocked", "blocked", " ".join(text.split()))
        if decision == "unavailable":
            return await stop("topic_unavailable", "unavailable")
        return False

    def _provider(self) -> LlmProvider:
        if self._llm is None:
            self._llm = self._llm_factory()
        return self._llm

    @staticmethod
    def _record_failure(recorder: TurnRecorder, user_text: str, message: str) -> None:
        if not any(m.message.role == "user" for m in recorder.committed):
            recorder.committed.append(StoredMessage(Message("user", user_text)))
        recorder.committed.append(StoredMessage(Message("assistant", f"⚠ {message}"), {"note": True}))

    def _persist(self, sub: str, conversation: ConversationRecord, text: str, recorder: TurnRecorder) -> None:
        if not recorder.committed:
            return
        self.conversations.append(sub, conversation.id, recorder.committed)
        if not conversation.title:
            self.conversations.rename(sub, conversation.id, " ".join(text.split())[:TITLE_CHARS])
