"""Repository for pending logins and browser sessions.

A *login state* is created when ``/auth/login`` sends the browser to the IdP
and consumed exactly once by ``/auth/callback`` (state, nonce and the PKCE
verifier never leave the server). A *session* is created at the callback; the
cookie holds a random id, the table only its sha256.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from .db import Store


def hash_session_id(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LoginState:
    state: str
    nonce: str
    code_verifier: str = field(repr=False)
    return_to: str


@dataclass(frozen=True)
class SessionRecord:
    id_hash: str
    sub: str
    username: str
    siebel_login: str
    roles: list[str]
    tokens_enc: bytes = field(repr=False)
    access_expires_at: int
    created_at: int
    last_seen_at: int
    absolute_expires_at: int


class SessionStore:
    def __init__(self, store: Store) -> None:
        self._store = store

    # -- pending logins ----------------------------------------------------

    def put_login_state(self, login: LoginState, expires_at: int) -> None:
        with self._store.connection() as conn:
            conn.execute(
                "INSERT INTO login_states (state, nonce, code_verifier, return_to, expires_at) VALUES (?, ?, ?, ?, ?)",
                (login.state, login.nonce, login.code_verifier, login.return_to, expires_at),
            )

    def pop_login_state(self, state: str, now: int) -> LoginState | None:
        """Single use: the row is deleted whether or not it is still valid."""
        with self._store.connection() as conn:
            row = conn.execute("SELECT * FROM login_states WHERE state = ?", (state,)).fetchone()
            conn.execute("DELETE FROM login_states WHERE state = ?", (state,))
        if row is None or row["expires_at"] < now:
            return None
        return LoginState(row["state"], row["nonce"], row["code_verifier"], row["return_to"])

    # -- sessions ----------------------------------------------------------

    def create(self, record: SessionRecord) -> None:
        with self._store.connection() as conn:
            conn.execute(
                "INSERT INTO sessions (id_hash, sub, username, siebel_login, roles, tokens_enc, access_expires_at,"
                " created_at, last_seen_at, absolute_expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.id_hash,
                    record.sub,
                    record.username,
                    record.siebel_login,
                    json.dumps(record.roles),
                    record.tokens_enc,
                    record.access_expires_at,
                    record.created_at,
                    record.last_seen_at,
                    record.absolute_expires_at,
                ),
            )

    def get(self, id_hash: str) -> SessionRecord | None:
        with self._store.connection() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id_hash = ?", (id_hash,)).fetchone()
        if row is None:
            return None
        return SessionRecord(
            id_hash=row["id_hash"],
            sub=row["sub"],
            username=row["username"],
            siebel_login=row["siebel_login"],
            roles=json.loads(row["roles"]),
            tokens_enc=row["tokens_enc"],
            access_expires_at=row["access_expires_at"],
            created_at=row["created_at"],
            last_seen_at=row["last_seen_at"],
            absolute_expires_at=row["absolute_expires_at"],
        )

    def touch(self, id_hash: str, now: int) -> None:
        with self._store.connection() as conn:
            conn.execute("UPDATE sessions SET last_seen_at = ? WHERE id_hash = ?", (now, id_hash))

    def update_tokens(
        self, id_hash: str, tokens_enc: bytes, access_expires_at: int, roles: list[str], siebel_login: str
    ) -> None:
        """After a refresh: the new tokens, and the roles/login re-read from
        the new access token (so a role change takes effect without a new
        sign-in)."""
        with self._store.connection() as conn:
            conn.execute(
                "UPDATE sessions SET tokens_enc = ?, access_expires_at = ?, roles = ?, siebel_login = ?"
                " WHERE id_hash = ?",
                (tokens_enc, access_expires_at, json.dumps(roles), siebel_login, id_hash),
            )

    def delete(self, id_hash: str) -> None:
        with self._store.connection() as conn:
            conn.execute("DELETE FROM sessions WHERE id_hash = ?", (id_hash,))

    def purge_expired(self, now: int, idle_seconds: int) -> None:
        with self._store.connection() as conn:
            conn.execute("DELETE FROM login_states WHERE expires_at < ?", (now,))
            conn.execute(
                "DELETE FROM sessions WHERE absolute_expires_at < ? OR last_seen_at < ?", (now, now - idle_seconds)
            )
