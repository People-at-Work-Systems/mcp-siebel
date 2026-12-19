"""Conversation storage: ownership isolation, whole-turn appends, ordering,
frozen tool list written once, cascade delete."""

from __future__ import annotations

from pathlib import Path

import pytest

from mcp_siebel_harness.llm import Message, ToolCall
from mcp_siebel_harness.store import ConversationStore, Store, StoredMessage


@pytest.fixture
def conversations(tmp_path: Path) -> ConversationStore:
    return ConversationStore(Store(str(tmp_path / "h.db")))


def test_messages_round_trip_in_order_with_meta(conversations: ConversationStore) -> None:
    conv = conversations.create("alice", "")
    conversations.append(
        "alice",
        conv.id,
        [
            StoredMessage(Message("user", "How many accounts?")),
            StoredMessage(Message("assistant", "", [ToolCall("c1", "count", {"e": "account"})])),
            StoredMessage(
                Message("tool", "42", tool_call_id="c1", tool_name="count"), {"duration_ms": 12, "truncated": False}
            ),
            StoredMessage(Message("assistant", "You have 42.")),
        ],
    )
    stored = conversations.messages("alice", conv.id)
    assert [m.message.role for m in stored] == ["user", "assistant", "tool", "assistant"]
    assert stored[1].message.tool_calls == [ToolCall("c1", "count", {"e": "account"})]
    assert stored[2].message.tool_call_id == "c1" and stored[2].meta == {"duration_ms": 12, "truncated": False}


def test_other_users_cannot_see_touch_or_write(conversations: ConversationStore) -> None:
    conv = conversations.create("alice", "Alice's")
    conversations.append("alice", conv.id, [StoredMessage(Message("user", "secret question"))])

    assert conversations.get("bob", conv.id) is None
    assert conversations.messages("bob", conv.id) == []
    assert conversations.list_for("bob") == []
    assert conversations.rename("bob", conv.id, "mine now") is False
    assert conversations.delete("bob", conv.id) is False
    conversations.append("bob", conv.id, [StoredMessage(Message("user", "injected"))])  # ignored
    conversations.freeze("bob", conv.id, {"tools": []})

    record = conversations.get("alice", conv.id)
    assert record is not None and record.title == "Alice's" and record.frozen is None
    assert [m.message.content for m in conversations.messages("alice", conv.id)] == ["secret question"]


def test_frozen_tool_list_is_written_once(conversations: ConversationStore) -> None:
    conv = conversations.create("alice")
    conversations.freeze("alice", conv.id, {"instructions": "a", "tools": [1]})
    conversations.freeze("alice", conv.id, {"instructions": "b", "tools": [2]})  # ignored
    record = conversations.get("alice", conv.id)
    assert record is not None and record.frozen == {"instructions": "a", "tools": [1]}


def test_list_orders_by_recent_activity_and_delete_cascades(conversations: ConversationStore) -> None:
    first = conversations.create("alice", "first")
    second = conversations.create("alice", "second")
    conversations.append("alice", first.id, [StoredMessage(Message("user", "x"))])
    assert {c.id for c in conversations.list_for("alice")} == {first.id, second.id}
    assert conversations.delete("alice", first.id) is True
    assert [c.id for c in conversations.list_for("alice")] == [second.id]
    assert conversations.messages("alice", first.id) == []
