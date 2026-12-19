"""The SQLite store (migrations, repository) and the token cipher."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from mcp_siebel_harness.crypto import TokenCipher, TokenCipherError
from mcp_siebel_harness.store import LoginState, SessionRecord, SessionStore, Store
from mcp_siebel_harness.store.db import MIGRATIONS
from mcp_siebel_harness.store.sessions import hash_session_id


def test_migrations_are_applied_once_and_idempotent(tmp_path: Path) -> None:
    path = str(tmp_path / "sub" / "dir" / "h.db")  # parent directories are created
    Store(path)
    Store(path)  # opening again must not re-run or fail
    conn = sqlite3.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"login_states", "sessions"} <= tables
    assert (Path(path).stat().st_mode & 0o777) == 0o600


def test_transaction_rolls_back_on_error(tmp_path: Path) -> None:
    store = Store(str(tmp_path / "h.db"))
    with pytest.raises(RuntimeError), store.connection() as conn:
        conn.execute("INSERT INTO login_states VALUES ('s','n','v','/',1)")
        raise RuntimeError("boom")
    with store.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM login_states").fetchone()[0] == 0


def test_login_state_is_single_use_and_expires(tmp_path: Path) -> None:
    sessions = SessionStore(Store(str(tmp_path / "h.db")))
    sessions.put_login_state(LoginState("s1", "n", "v", "/"), expires_at=1000)
    assert sessions.pop_login_state("s1", now=500) is not None
    assert sessions.pop_login_state("s1", now=500) is None  # spent
    sessions.put_login_state(LoginState("s2", "n", "v", "/"), expires_at=1000)
    assert sessions.pop_login_state("s2", now=1001) is None  # expired


def test_session_roundtrip_and_purge(tmp_path: Path) -> None:
    sessions = SessionStore(Store(str(tmp_path / "h.db")))
    record = SessionRecord(
        id_hash=hash_session_id("abc"),
        sub="u",
        username="cable",
        siebel_login="CABLE",
        roles=["siebel-reader"],
        tokens_enc=b"blob",
        access_expires_at=100,
        created_at=1,
        last_seen_at=1,
        absolute_expires_at=10_000,
    )
    sessions.create(record)
    assert sessions.get(record.id_hash) == record
    assert "blob" not in repr(record)  # the repr never shows token material
    sessions.purge_expired(now=2_000, idle_seconds=60)  # idle for far longer than 60 s
    assert sessions.get(record.id_hash) is None


def test_cipher_roundtrip_and_tamper() -> None:
    cipher = TokenCipher(Fernet.generate_key().decode())
    blob = cipher.encrypt({"access_token": "a", "refresh_token": "r"})
    assert b"refresh_token" not in blob
    assert cipher.decrypt(blob) == {"access_token": "a", "refresh_token": "r"}
    with pytest.raises(TokenCipherError):
        cipher.decrypt(blob[:-2] + b"xx")
    with pytest.raises(TokenCipherError):
        TokenCipher(Fernet.generate_key().decode()).decrypt(blob)  # other key


def test_cipher_rejects_a_bad_or_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(TokenCipherError, match="Fernet"):
        TokenCipher("change-me")
    monkeypatch.delenv("SOME_KEY_VAR", raising=False)
    with pytest.raises(TokenCipherError, match="SOME_KEY_VAR"):
        TokenCipher.from_env("SOME_KEY_VAR")
