"""SQLite access and schema migrations.

One SQLite file (``storage.sqlite_path``) holds everything the harness
persists: browser sessions and pending logins now (WP3), conversations and
messages (WP4), the audit log (WP6). Plain ``sqlite3`` from the standard
library, a fresh connection per operation (cheap for SQLite, and it keeps the
code free of cross-thread connection sharing), WAL mode.

Migrations are an append-only list of SQL scripts applied in order; the
applied count lives in ``PRAGMA user_version``. Never edit an entry that has
shipped — add a new one.
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path

MIGRATIONS: list[str] = [
    # 1 — browser sessions and pending logins (WP3)
    """
    CREATE TABLE login_states (
        state        TEXT PRIMARY KEY,
        nonce        TEXT NOT NULL,
        code_verifier TEXT NOT NULL,
        return_to    TEXT NOT NULL,
        expires_at   INTEGER NOT NULL
    );
    CREATE TABLE sessions (
        -- sha256 of the cookie value: a copy of the database does not yield
        -- usable cookies.
        id_hash             TEXT PRIMARY KEY,
        sub                 TEXT NOT NULL,
        username            TEXT NOT NULL,
        siebel_login        TEXT NOT NULL,
        roles               TEXT NOT NULL,      -- JSON array
        tokens_enc          BLOB NOT NULL,      -- Fernet(access/refresh/id token)
        access_expires_at   INTEGER NOT NULL,
        created_at          INTEGER NOT NULL,
        last_seen_at        INTEGER NOT NULL,
        absolute_expires_at INTEGER NOT NULL
    );
    CREATE INDEX sessions_sub ON sessions (sub);
    """,
    # 2 — conversations and messages (WP4). `sub` is the owner: every query
    # filters on it, so one user never reaches another's conversation.
    """
    CREATE TABLE conversations (
        id          TEXT PRIMARY KEY,
        sub         TEXT NOT NULL,
        title       TEXT NOT NULL,
        -- The server instructions and the tool list, frozen when the first
        -- turn starts (JSON): the model sees the same tools for the whole
        -- conversation. NULL until then.
        frozen      TEXT,
        created_at  INTEGER NOT NULL,
        updated_at  INTEGER NOT NULL
    );
    CREATE INDEX conversations_sub ON conversations (sub, updated_at);
    CREATE TABLE messages (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
        role            TEXT NOT NULL,
        content         TEXT NOT NULL,
        tool_calls      TEXT NOT NULL,      -- JSON array (assistant messages)
        tool_call_id    TEXT NOT NULL,
        tool_name       TEXT NOT NULL,
        is_error        INTEGER NOT NULL,
        meta            TEXT NOT NULL,      -- JSON object: duration_ms, truncated, confirmation outcome, ...
        created_at      INTEGER NOT NULL
    );
    CREATE INDEX messages_conversation ON messages (conversation_id, id);
    """,
    # 3 — audit log (WP6): one row per tool call and per guardrail decision.
    # `summary` holds a redacted, truncated argument summary — never a token,
    # a password or a full result. `sub`/`siebel_login` identify the person.
    """
    CREATE TABLE audit (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        ts              INTEGER NOT NULL,
        kind            TEXT NOT NULL,      -- 'tool' | 'guardrail'
        sub             TEXT NOT NULL,
        siebel_login    TEXT NOT NULL,
        conversation_id TEXT NOT NULL,
        name            TEXT NOT NULL,      -- tool name, or the guardrail that decided
        outcome         TEXT NOT NULL,      -- ok | error | declined | refused | blocked | limited | no_role
        summary         TEXT NOT NULL,
        duration_ms     INTEGER
    );
    CREATE INDEX audit_ts ON audit (ts);
    CREATE INDEX audit_sub ON audit (sub, ts);
    """,
]


class Store:
    """The SQLite file. ``connection()`` yields a connection that commits on a
    clean exit and rolls back on an exception."""

    def __init__(self, path: str) -> None:
        self.path = path
        parent = Path(path).parent
        parent.mkdir(parents=True, exist_ok=True)
        self._migrate()
        # The file holds (encrypted) tokens and the audit trail: owner only.
        with contextlib.suppress(OSError):
            os.chmod(path, 0o600)

    @contextlib.contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")
        finally:
            conn.close()

    def _migrate(self) -> None:
        with self.connection() as conn:
            applied = conn.execute("PRAGMA user_version").fetchone()[0]
            for number, script in enumerate(MIGRATIONS, start=1):
                if number <= applied:
                    continue
                for statement in script.split(";"):
                    if statement.strip():
                        conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {number}")
