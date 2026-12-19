"""Repository for conversations and their messages (PLAN.md section 8.1).

Messages are stored in the provider-neutral form (``llm.types.Message``) plus a
``meta`` object for what only the UI needs (tool duration, truncation,
confirmation outcome). Every method takes the owner's ``sub`` and filters on
it: a conversation that belongs to someone else is indistinguishable from one
that does not exist.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from ..llm.types import Message, ToolCall
from .db import Store


@dataclass(frozen=True)
class ConversationRecord:
    id: str
    title: str
    created_at: int
    updated_at: int
    frozen: dict[str, Any] | None = None


@dataclass
class StoredMessage:
    """A message with its UI-only metadata."""

    message: Message
    meta: dict[str, Any] = field(default_factory=dict)
    created_at: int = 0


class ConversationStore:
    def __init__(self, store: Store) -> None:
        self._store = store

    # -- conversations -----------------------------------------------------

    def create(self, sub: str, title: str = "") -> ConversationRecord:
        now = int(time.time())
        record = ConversationRecord(uuid.uuid4().hex, title, now, now)
        with self._store.connection() as conn:
            conn.execute(
                "INSERT INTO conversations (id, sub, title, frozen, created_at, updated_at)"
                " VALUES (?, ?, ?, NULL, ?, ?)",
                (record.id, sub, title, now, now),
            )
        return record

    def get(self, sub: str, conversation_id: str) -> ConversationRecord | None:
        with self._store.connection() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE id = ? AND sub = ?", (conversation_id, sub)
            ).fetchone()
        return _record(row) if row else None

    def list_for(self, sub: str) -> list[ConversationRecord]:
        with self._store.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM conversations WHERE sub = ? ORDER BY updated_at DESC, created_at DESC", (sub,)
            ).fetchall()
        return [_record(r) for r in rows]

    def rename(self, sub: str, conversation_id: str, title: str) -> bool:
        with self._store.connection() as conn:
            cur = conn.execute(
                "UPDATE conversations SET title = ? WHERE id = ? AND sub = ?", (title, conversation_id, sub)
            )
        return cur.rowcount > 0

    def delete(self, sub: str, conversation_id: str) -> bool:
        with self._store.connection() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE id = ? AND sub = ?", (conversation_id, sub))
        return cur.rowcount > 0

    def freeze(self, sub: str, conversation_id: str, frozen: dict[str, Any]) -> None:
        with self._store.connection() as conn:
            conn.execute(
                "UPDATE conversations SET frozen = ? WHERE id = ? AND sub = ? AND frozen IS NULL",
                (json.dumps(frozen), conversation_id, sub),
            )

    # -- messages ----------------------------------------------------------

    def append(self, sub: str, conversation_id: str, items: list[StoredMessage]) -> None:
        """Append in one transaction (a turn is stored whole or not at all),
        and bump the conversation's ``updated_at``. Ignored for a
        conversation that is not the caller's."""
        now = int(time.time())
        with self._store.connection() as conn:
            owned = conn.execute(
                "SELECT 1 FROM conversations WHERE id = ? AND sub = ?", (conversation_id, sub)
            ).fetchone()
            if not owned:
                return
            for item in items:
                m = item.message
                conn.execute(
                    "INSERT INTO messages (conversation_id, role, content, tool_calls, tool_call_id, tool_name,"
                    " is_error, meta, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        conversation_id,
                        m.role,
                        m.content,
                        json.dumps([{"id": c.id, "name": c.name, "arguments": c.arguments} for c in m.tool_calls]),
                        m.tool_call_id,
                        m.tool_name,
                        int(m.is_error),
                        json.dumps(item.meta),
                        now,
                    ),
                )
            conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))

    def messages(self, sub: str, conversation_id: str) -> list[StoredMessage]:
        with self._store.connection() as conn:
            rows = conn.execute(
                "SELECT m.* FROM messages m JOIN conversations c ON c.id = m.conversation_id"
                " WHERE m.conversation_id = ? AND c.sub = ? ORDER BY m.id",
                (conversation_id, sub),
            ).fetchall()
        return [
            StoredMessage(
                message=Message(
                    role=r["role"],
                    content=r["content"],
                    tool_calls=[ToolCall(c["id"], c["name"], c["arguments"]) for c in json.loads(r["tool_calls"])],
                    tool_call_id=r["tool_call_id"],
                    tool_name=r["tool_name"],
                    is_error=bool(r["is_error"]),
                ),
                meta=json.loads(r["meta"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]


def _record(row: Any) -> ConversationRecord:
    return ConversationRecord(
        id=row["id"],
        title=row["title"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        frozen=json.loads(row["frozen"]) if row["frozen"] else None,
    )
