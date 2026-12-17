"""Shared tool-result and auth helpers used across the framework.

These small helpers build the MCP tool-result dicts (``_text`` / ``_json_text``
/ ``_error`` / ``_error_result``), gate on an established session
(``_require_auth``), resolve a Business Object/Component name
(``_resolve_bo_bc``), shape query results (``_result_dict`` / ``_empty_result``),
format records (``_format_record`` / ``_format_hierarchical_record``), and
validate the ``fields`` argument (``_validate_fields_arg``). Nothing here is
tool-specific — no tool names, no per-tool branching.

This module is the framework-level home for these helpers. The generic
executors (``executors/``), the renderers (``renderers.py``), the registry
(``tools.py``) and the ``python``-kind handler modules (``handlers/``) all
import from here, so framework code never reaches into ``mcp_siebel.handlers``
for a shared helper. The layering invariant (framework must not import from
handlers) is pinned by ``tests/test_framework_no_handler_imports.py``.
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

from .siebel_client import SiebelError, SiebelRecord

if TYPE_CHECKING:
    # Framework type referenced only in annotations; importing it at runtime
    # would create a cycle (tools.py imports this module for _error_result).
    # ``from __future__ import annotations`` keeps the name unevaluated, so a
    # TYPE_CHECKING-only import satisfies type checkers without pulling tools.py
    # at runtime.
    from .tools import ToolContext

log = logging.getLogger("mcp-siebel")


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def _json_text(data: Any) -> dict[str, Any]:
    return _text(json.dumps(data, default=str))


def _error(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": True}


def _business_object_not_found(name: Any) -> dict[str, Any]:
    # isError, not _text: a plain "not found" read as a successful empty answer,
    # and the model went on to answer from a different Business Object.
    return _error(
        f'Business Object "{name}" not found or not REST-enabled. '
        "List the available Business Objects to see the options."
    )


def _error_result(exc: Exception, tool_name: str = "") -> dict[str, Any]:
    if isinstance(exc, SiebelError):
        log.error(
            "Siebel error in tool %s: HTTP %s — %s",
            tool_name,
            exc.status_code,
            exc.response_body[:500] if exc.response_body else "(no body)",
        )
        if exc.status_code == 401:
            return _error("The Siebel session has expired. Refresh the page or log in again.")
        # Errors the model can act on get a specific (still masked) text; the
        # generic one made it give up on a call it could have corrected.
        body = exc.response_body or ""
        if "SBL-EAI-50297" in body:
            return _error(
                "[INTERNAL - do not display verbatim] This Business Object is not enabled for REST access on "
                "this installation. Tell the user this data is not available through this connection."
            )
        if "SBL-DAT-00501" in body:
            return _error(
                "[INTERNAL - do not display verbatim] Siebel rejected the searchspec as invalid. Check it against "
                "the query syntax reference (there is no IN, NOT IN or !=) and retry once."
            )
        if "SBL-DAT-00416" in body:
            return _error(
                "[INTERNAL - do not display verbatim] The searchspec, sort_spec or fields name a field this "
                "Business Component does not have. Check the names against the Business Component's field list "
                "and retry once."
            )
    else:
        log.error("Unexpected error in tool %s: %s", tool_name, exc, exc_info=True)
    # isError (not _text) so the agent loop knows the tool call failed and can
    # surface a user-friendly message instead of treating the masked text as a
    # successful result.
    return _error("[INTERNAL - do not display verbatim] The Siebel operation could not be completed.")


def _require_auth(ctx: ToolContext) -> Any:
    if ctx.session and ctx.session.client and ctx.session.cache:
        return ctx.session
    # The session-establishment tool's name comes from the spec (injected into
    # ToolContext by ToolRegistry.call), so this framework helper holds no
    # tool-name literal. Byte-identical to the old hard-coded message when the
    # session tool is named "authenticate".
    return _error(f"Not authenticated. Call the {ctx.session_tool_name} tool first.")


async def _resolve_bo_bc(args: dict[str, Any], auth: Any) -> tuple[str | None, str]:
    resolved = await auth.cache.resolve_business_object(str(args["business_object"]))
    return resolved, str(args.get("business_component") or resolved or args["business_object"])


def _result_dict(result: Any) -> dict[str, Any]:
    return {
        "items": result.items,
        "totalCount": result.total_count,
        "hasMore": result.has_more,
        "nextStartRow": result.next_start_row,
        "offset": result.offset,
        "pageSize": result.page_size,
    }


# def _empty_result(args: dict[str, Any]) -> dict[str, Any]:
def _empty_result(args: dict[str, Any], default_page_size: int = 20) -> dict[str, Any]:
    return {
        "items": [],
        "totalCount": 0,
        "hasMore": False,
        "offset": int(args.get("offset") or 0),
        # "pageSize": int(args.get("page_size") or 20),
        "pageSize": int(args.get("page_size") or default_page_size),
    }


def _format_record(record: SiebelRecord) -> str:
    lines = []
    for key, value in record.items():
        if value in (None, ""):
            continue
        if key == "Link" and isinstance(value, list):
            children = [item.get("name") for item in value if isinstance(item, dict) and item.get("rel") == "child"]
            if children:
                lines.append(f"  Children: {', '.join(str(c) for c in children)}")
            continue
        lines.append(f"  {key}: {value}")
    return "\n".join(lines)


def _format_hierarchical_record(record: SiebelRecord) -> str:
    visible = {key: value for key, value in record.items() if not key.startswith("__")}
    return _format_record(visible)


# Tokens the LLM emits as placeholders when it doesn't know a real value.
# Rejecting them up front (instead of forwarding to Siebel) avoids the
# SBL-EAI-50258 "Invalid fields: '<?>'" round-trip and the broken-default
# retry that follows (see the bc_read executor). Compared case-insensitively.
_PLACEHOLDER_FIELD_TOKENS = {
    "<?>",
    "?",
    "??",
    "unknown",
    "n/a",
    "<field>",
    "<fields>",
    "<name>",
    "<value>",
    "<placeholder>",
    "...",
}


def _validate_fields_arg(raw: Any) -> str | None:
    """Return a guidance error if `fields` contains placeholder tokens the
    LLM emits when it doesn't know real field names; None when the arg is
    absent or looks like real field names."""
    if raw is None:
        return None
    parts = [p.strip() for p in (raw.split(",") if isinstance(raw, str) else raw)]
    bad = [p for p in parts if p and p.lower() in _PLACEHOLDER_FIELD_TOKENS]
    if not bad:
        return None
    return (
        f"'fields' must be real Siebel field names, but got placeholder(s) {bad!r}. "
        "Call describe_business_object first to get valid field names, then pass them "
        "comma-separated — or omit 'fields' to use the default set. Do not guess and "
        "do not pass placeholders like '<?>'."
    )


def _format_arg_errors(errors: Any) -> str:
    """Format ``jsonschema.ValidationError`` objects into a specific, user-facing
    argument-error message (one line per error). Callers wrap this with
    ``_error`` so the result is an ``isError`` tool result. Mirrors the
    ``_validate_fields_arg`` ``str``-message pattern: a concrete param/expected/
    received diagnosis instead of the generic internal mask.

    ``errors`` is typed ``Any`` to keep this module decoupled from jsonschema at
    import time (it only duck-types ``err.path``, ``err.message``, ``err.instance``).
    """
    lines: list[str] = []
    for err in errors:
        param = ".".join(str(p) for p in err.path) or "<root>"
        lines.append(f"{param}: expected {err.message}; received {err.instance!r}")
    return "Invalid arguments:\n" + "\n".join(lines)
