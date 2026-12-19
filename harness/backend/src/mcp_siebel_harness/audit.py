"""The audit log (PLAN.md section 8.5): who did what through the harness.

Two kinds of rows share one table:

- ``tool``       a tool call the model made: tool, a short argument summary,
                 outcome (``ok``, ``error``, ``declined`` by the user,
                 ``refused`` because the tool was not allowed), duration;
- ``guardrail``  a decision that stopped or shaped a request: topic filter
                 (``blocked``, ``unavailable``), rate limit (``limited``),
                 missing role (``no_role``).

What is deliberately *not* here: tokens, passwords, full tool results, the
text of ordinary messages. Argument values are truncated and anything under a
secret-looking key is replaced. The blocked message itself is kept (truncated)
because "what was refused" is the point of the entry. Retention: rows older
than ``audit.retention_days`` are deleted at startup and then at most hourly.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

from .store import Store

VALUE_CHARS = 80  # per argument value
SUMMARY_CHARS = 500  # whole summary
PURGE_EVERY_SECONDS = 3600
_SECRET_WORDS = ("password", "passwd", "secret", "token", "authorization", "credential", "api_key", "apikey")


@dataclass(frozen=True)
class AuditEntry:
    id: int
    ts: int
    kind: str
    sub: str
    siebel_login: str
    conversation_id: str
    name: str
    outcome: str
    summary: str
    duration_ms: int | None


def summarize_arguments(arguments: Any) -> str:
    """A short, secret-free rendering of tool arguments: long strings are cut,
    values under secret-looking keys are replaced, the whole is bounded."""

    def clean(value: Any, key: str = "") -> Any:
        if any(word in key.lower() for word in _SECRET_WORDS):
            return "[redacted]"
        if isinstance(value, dict):
            return {k: clean(v, str(k)) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v, key) for v in value[:20]]
        if isinstance(value, str) and len(value) > VALUE_CHARS:
            return value[:VALUE_CHARS] + "…"
        return value

    text = json.dumps(clean(arguments), ensure_ascii=False, separators=(",", ":"))
    return text if len(text) <= SUMMARY_CHARS else text[:SUMMARY_CHARS] + "…"


class AuditLog:
    def __init__(self, store: Store, retention_days: int) -> None:
        self._store = store
        self._retention_seconds = retention_days * 86_400
        self._last_purge = 0.0
        self.purge()

    # -- writing -------------------------------------------------------------

    def tool_call(
        self,
        *,
        sub: str,
        siebel_login: str,
        conversation_id: str,
        tool: str,
        arguments: Any,
        outcome: str,
        duration_ms: int | None,
    ) -> None:
        summary = summarize_arguments(arguments)
        self._insert("tool", sub, siebel_login, conversation_id, tool, outcome, summary, duration_ms)

    def guardrail(
        self, *, sub: str, siebel_login: str, conversation_id: str, name: str, outcome: str, detail: str = ""
    ) -> None:
        shown = detail if len(detail) <= VALUE_CHARS * 2 else detail[: VALUE_CHARS * 2] + "…"
        self._insert("guardrail", sub, siebel_login, conversation_id, name, outcome, shown, None)

    def _insert(
        self,
        kind: str,
        sub: str,
        siebel_login: str,
        conversation_id: str,
        name: str,
        outcome: str,
        summary: str,
        duration_ms: int | None,
    ) -> None:
        with self._store.connection() as conn:
            conn.execute(
                "INSERT INTO audit (ts, kind, sub, siebel_login, conversation_id, name, outcome, summary, duration_ms)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (int(time.time()), kind, sub, siebel_login, conversation_id, name, outcome, summary, duration_ms),
            )
        if time.monotonic() - self._last_purge > PURGE_EVERY_SECONDS:
            self.purge()

    # -- retention -----------------------------------------------------------

    def purge(self) -> int:
        """Delete rows older than the retention period; returns how many."""
        self._last_purge = time.monotonic()
        cutoff = int(time.time()) - self._retention_seconds
        with self._store.connection() as conn:
            return conn.execute("DELETE FROM audit WHERE ts < ?", (cutoff,)).rowcount

    # -- reading (admin view) --------------------------------------------------

    def query(
        self,
        *,
        kind: str = "",
        user: str = "",
        tool: str = "",
        outcome: str = "",
        conversation_id: str = "",
        since: int | None = None,
        until: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditEntry], int]:
        """Newest first. ``user`` matches the Siebel login or the subject
        (exact, case-insensitive for the login). Returns the page and the total
        number of matching rows."""
        where: list[str] = []
        args: list[str | int] = []
        exact = (("kind", kind), ("name", tool), ("outcome", outcome), ("conversation_id", conversation_id))
        for column, value in exact:
            if value:
                where.append(f"{column} = ?")
                args.append(value)
        if user:
            where.append("(sub = ? OR siebel_login = ? COLLATE NOCASE)")
            args += [user, user]
        if since is not None:
            where.append("ts >= ?")
            args.append(since)
        if until is not None:
            where.append("ts <= ?")
            args.append(until)
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        with self._store.connection() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM audit{clause}", args).fetchone()[0]  # noqa: S608
            rows = conn.execute(
                f"SELECT * FROM audit{clause} ORDER BY id DESC LIMIT ? OFFSET ?",  # noqa: S608
                [*args, limit, offset],
            ).fetchall()
        return [AuditEntry(**{k: r[k] for k in r.keys()}) for r in rows], total
