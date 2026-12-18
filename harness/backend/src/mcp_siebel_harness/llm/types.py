"""Provider-neutral types of the LLM layer.

The agent and the conversation store speak only these types; each provider
adapter converts them to and from its wire format. Conversations are stored in
this neutral form, so switching the configured provider never breaks stored
history.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class ToolDef:
    """A tool offered to the model: name, description and a JSON Schema."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    """A tool call requested by the model. ``id`` is the provider's call id —
    the matching tool message must carry the same one."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class Message:
    """One conversation message in neutral form.

    * ``user`` — ``content`` is the user's text.
    * ``assistant`` — ``content`` is the text (possibly empty when the model
      only called tools) and ``tool_calls`` the calls it requested.
    * ``tool`` — the result of one call: ``tool_call_id``, ``tool_name``,
      ``content`` (what the model sees, already size-limited), ``is_error``.
    """

    role: Literal["user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str = ""
    tool_name: str = ""
    is_error: bool = False


# -- streamed events ----------------------------------------------------------


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ToolCallReady:
    """A complete tool call (the adapter assembles streamed fragments)."""

    call: ToolCall


@dataclass(frozen=True)
class Finished:
    stop_reason: str  # "end" | "tool_calls" | "length" | "other"


LlmEvent = TextDelta | ToolCallReady | Finished


class LlmError(Exception):
    """A provider failure, mapped to a small fixed set of kinds so the agent
    and the UI never depend on provider-specific error bodies. The message is
    safe to show to the user: it never contains a key or a response body."""

    def __init__(self, kind: Literal["auth", "rate_limit", "unavailable", "bad_request", "protocol"], message: str):
        super().__init__(message)
        self.kind = kind


class LlmProvider(Protocol):
    def stream(self, system: str, messages: list[Message], tools: list[ToolDef]) -> AsyncIterator[LlmEvent]:
        """Stream one model response: ``TextDelta``s, then each complete
        ``ToolCallReady``, then exactly one ``Finished``."""
        ...

    async def complete_text(self, system: str, user: str) -> str:
        """One short non-streaming call without tools (used by the WP6 topic
        classifier)."""
        ...
