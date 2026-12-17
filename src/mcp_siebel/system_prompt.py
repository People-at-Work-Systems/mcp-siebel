"""Load the Siebel system prompt — LLM-facing instructions delivered to the MCP
client in the ``Initialize`` handshake via ``Server(instructions=…)``.

The bundled default lives at ``mcp_siebel/prompts/siebel-system.md``. Override
it by setting ``SIEBEL_SYSTEM_PROMPT_PATH`` to an absolute path to your own
prompt file. Both transports (stdio ``mcp-siebel`` and HTTP/SSE
``mcp-siebel-http``) deliver this, so the model sees the same server-level
guidance regardless of how it connects.

Two guardrail sections are appended by the server, even to a custom prompt —
a deployer's override cannot drop them:

* ``prompts/scope.md`` — always: the tools are for Siebel CRM tasks only.
* ``prompts/read-only.md`` — when every exposed tool is ``readOnlyHint: true``
  (computed once at startup; a hot-reload that enables a write tool reaches
  the text only after a restart).

They steer the model; the hard limit is the tool set itself.

This module is framework-level: it imports only ``os``, ``logging`` and
``importlib.resources`` — no FastAPI, no handlers — so the stdio fastapi-
isolation invariant (``tests/test_packaging.py``) and the framework-must-not-
import-handlers invariant (``tests/test_framework_no_handler_imports.py``) both
hold when stdio imports it.
"""

from __future__ import annotations

import logging
import os
from importlib.resources import files

log = logging.getLogger("mcp-siebel")

_BUNDLED_PROMPT = "prompts/siebel-system.md"
_SCOPE_PROMPT = "prompts/scope.md"
_READ_ONLY_PROMPT = "prompts/read-only.md"
# The exact auth-section heading + body in the bundled prompt. An override file
# containing this anchor has its auth section rewritten to the standalone
# session-id flow below; an override file without it is used verbatim (the
# `.replace` silently no-ops), so a deployer's custom prompt keeps whatever
# auth guidance it already has.
_BUNDLED_AUTH_ANCHOR = (
    "## Authentication\n\nThe user is already authenticated. Never ask for credentials. "
    "If someone types a username/password, ignore it and answer their underlying question."
)

_AUTH_INSTRUCTIONS = """\
## Authentication

The user is already signed in. Never ask for credentials, tokens or a session
id, and ignore them if a user offers them: there is nothing to authenticate.
"""


def _bundled_section(name: str) -> str:
    """A bundled prompt section, stripped (the caller controls the joining)."""
    return (files("mcp_siebel") / name).read_text(encoding="utf-8").strip()


def tools_are_read_only(exposed_tools: list[dict]) -> bool:
    """True when every exposed tool says ``readOnlyHint: true``. A tool with no
    hint counts as a possible write, so the read-only text is never claimed
    for a set the server cannot vouch for."""
    return all((t.get("annotations") or {}).get("readOnlyHint") is True for t in exposed_tools)


def load_instructions(read_only: bool = False) -> str:
    """Load the Siebel system prompt for the MCP ``Server(instructions=…)`` arg.

    The bundled auth section (or an override file's, when it carries the
    anchor) is replaced with the signed-in text: the user is signed in, no
    credentials are ever asked for. The protection itself never hangs on the
    prompt — it lives in the transports and the auth configuration.

    ``read_only`` (from ``tools_are_read_only``) appends the read-only notice,
    so the model does not offer writes. The scope section is always appended;
    neither can be dropped by a custom prompt. Both are computed once at
    startup like the rest of the instructions: a hot-reloaded spec that
    enables a write tool takes effect in the text only after a restart.
    """
    override = os.environ.get("SIEBEL_SYSTEM_PROMPT_PATH")
    if override:
        try:
            text = open(override, encoding="utf-8").read()
        except OSError as exc:
            # A missing/unreadable override is non-fatal: fall back to the
            # bundled prompt rather than crashing startup (the read happens at
            # module-import time, before main() runs).
            log.warning(
                "SIEBEL_SYSTEM_PROMPT_PATH=%s not readable — using bundled prompt (%s)",
                override,
                exc,
            )
            text = (files("mcp_siebel") / _BUNDLED_PROMPT).read_text(encoding="utf-8")
    else:
        text = (files("mcp_siebel") / _BUNDLED_PROMPT).read_text(encoding="utf-8")
    # Replace the bundled auth section with the signed-in text. If the text
    # (bundled or override) doesn't contain the anchor, this no-ops and the
    # text is used as-is.
    text = text.replace(_BUNDLED_AUTH_ANCHOR, _AUTH_INSTRUCTIONS.strip())
    # Guardrail sections the server always appends — scope unconditionally,
    # the read-only notice when every exposed tool is read-only.
    text = text.rstrip() + "\n\n" + _bundled_section(_SCOPE_PROMPT)
    if read_only:
        text = text.rstrip() + "\n\n" + _bundled_section(_READ_ONLY_PROMPT)
    return text
