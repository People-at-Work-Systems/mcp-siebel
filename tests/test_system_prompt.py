"""Tests for the shared system-prompt loader (``system_prompt.load_instructions``).

The loader is LLM-facing instructions delivered to the MCP ``Server(instructions=…)``.
It reads ``SIEBEL_SYSTEM_PROMPT_PATH`` from the process environment, falls back to
the bundled ``prompts/siebel-system.md`` when unset or unreadable, and rewrites
the bundled auth section to the signed-in text (no credentials, no session id,
naming no tool — sessions are created by the transport).
"""

from __future__ import annotations

import logging

import pytest

from mcp_siebel.system_prompt import load_instructions

_BUNDLED_AUTH_ANCHOR = (
    "## Authentication\n\nThe user is already authenticated. Never ask for credentials. "
    "If someone types a username/password, ignore it and answer their underlying question."
)
_SIGNED_IN = "The user is already signed in."
_SCOPE_SECTION = (
    "## Scope\n\n"
    "This server's tools are for Siebel CRM tasks only: finding and reading Siebel records for "
    "the signed-in user and, where such tools are enabled, changing them. Do not use these tools "
    "for anything else, including general date arithmetic, web research or tasks about other "
    "systems. If the user asks for something that is not about their Siebel data, say that this "
    "Siebel connection cannot help with it."
)
_READ_ONLY_SECTION = (
    "## Read-only connection\n\n"
    "This connection can only read Siebel data. It cannot create, update or delete records. "
    "If the user asks for such a change, say that it is not possible through this connection. "
    "Do not offer to make the change and do not ask for confirmation."
)


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_bundled_prompt_loads_and_auth_section_is_replaced() -> None:
    text = load_instructions()
    flat = " ".join(text.split())  # line-wrap-insensitive assertions
    # the bundled auth anchor is gone…
    assert _BUNDLED_AUTH_ANCHOR not in text
    # …replaced by the signed-in text; no credentials, no session id, no tool name.
    assert _SIGNED_IN in text
    assert "Never ask for credentials" in flat
    assert "session id" in flat
    # No session tool is named; "authenticate" survives only as the verb in
    # "nothing to authenticate".
    assert "authenticate tool" not in text
    assert "session_id" not in text
    # The scope guardrail is always appended.
    assert _flat(_SCOPE_SECTION) in flat
    # Without read_only=True the read-only notice is absent.
    assert "## Read-only connection" not in text


def test_scope_and_read_only_sections_are_appended() -> None:
    text = load_instructions(read_only=True)
    flat = _flat(text)
    assert _flat(_SCOPE_SECTION) in flat
    assert _flat(_READ_ONLY_SECTION) in flat


def test_override_file_is_used_with_guardrails_appended(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """A custom prompt keeps its own content, but the server appends the
    guardrail sections anyway — a custom prompt cannot drop them."""
    custom = tmp_path / "prompt.md"
    custom.write_text("# My custom Siebel prompt.\n", encoding="utf-8")
    monkeypatch.setenv("SIEBEL_SYSTEM_PROMPT_PATH", str(custom))
    text = load_instructions()
    assert text.startswith("# My custom Siebel prompt.")
    assert _flat(_SCOPE_SECTION) in _flat(text)
    assert "## Read-only connection" not in text
    text_ro = load_instructions(read_only=True)
    assert _flat(_SCOPE_SECTION) in _flat(text_ro)
    assert _flat(_READ_ONLY_SECTION) in _flat(text_ro)


def test_override_with_auth_anchor_has_signed_in_text(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    custom = tmp_path / "prompt.md"
    custom.write_text(
        "# My prompt.\n\n"
        + _BUNDLED_AUTH_ANCHOR
        + "\n\nMore guidance.\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SIEBEL_SYSTEM_PROMPT_PATH", str(custom))
    text = load_instructions()
    # the anchor was present, so the auth section is rewritten.
    assert _BUNDLED_AUTH_ANCHOR not in text
    assert _SIGNED_IN in text
    assert "More guidance." in text  # the rest of the override is preserved


def test_override_without_auth_anchor_keeps_own_auth_guidance(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """An override file that doesn't contain the bundled auth anchor keeps its
    own auth guidance (the `.replace` no-ops) — but the guardrails are still
    appended by the server."""
    custom = tmp_path / "prompt.md"
    custom.write_text("# My prompt.\n\n## Authentication\n\nDo it my way.\n", encoding="utf-8")
    monkeypatch.setenv("SIEBEL_SYSTEM_PROMPT_PATH", str(custom))
    text = load_instructions()
    assert "Do it my way." in text
    assert _SIGNED_IN not in text
    assert _flat(_SCOPE_SECTION) in _flat(text)


def test_missing_override_falls_back_to_bundled(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A non-existent override file is non-fatal: log a warning and use the bundled prompt."""
    monkeypatch.setenv("SIEBEL_SYSTEM_PROMPT_PATH", "/does/not/exist/prompt.md")
    with caplog.at_level(logging.WARNING, logger="mcp-siebel"):
        text = load_instructions()
    # the bundled prompt was used (auth section replaced with the signed-in text).
    assert _BUNDLED_AUTH_ANCHOR not in text
    assert _SIGNED_IN in text
    # a warning was logged naming the bad path.
    assert any("/does/not/exist/prompt.md" in r.getMessage() for r in caplog.records)


def test_unset_uses_bundled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIEBEL_SYSTEM_PROMPT_PATH", raising=False)
    text = load_instructions()
    assert _SIGNED_IN in text


def test_prompt_does_not_urge_web_search() -> None:
    """The bundled prompt must not contradict the scope guardrail: it never
    tells the model it MUST use web_search (the scope rule appended by the
    server forbids web research)."""
    text = load_instructions()
    assert "MUST use this tool" not in text
    assert "do not refuse web searches" not in text
