"""Tool-kind registry primitives.

A tool's ``kind`` (declared in the spec) selects an executor: a small, generic
piece of framework code that turns the spec entry + the runtime arguments into a
tool result. Each kind declares which spec options it requires/allows, so the
registry can validate kind-specific options at load time. This module holds only
the ``_KindSpec`` dataclass and the set of spec fields common to every kind; the
kinds themselves are registered in
``tools.py`` (the ``python`` escape hatch) and in ``executors/`` (the generic
executors).

Kept free of any import from ``tools`` or ``executors`` so there is no runtime
cycle: ``tools`` imports this module, and the executor modules import it too.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any


class _SpecError(Exception):
    """Raised when a tool-spec file is unreadable, unparseable, has bad $refs,
    fails validation, or names an unknown kind / unresolvable handler / invalid
    kind-specific option. The registry treats any _SpecError as a failed reload
    and keeps the last valid tool set (or, on the very first load, aborts startup
    so the process exits non-zero with a clear error)."""


# Spec fields every entry may carry, regardless of kind. Kind-specific options
# (e.g. ``handler`` for python, ``scope``/``result``/``render`` for bc_query) are
# everything else on the entry and are validated per-kind. ``establishes_session``
# was removed in 0.2.3 (sessions are created by the transport) — a spec carrying
# it is a load error, not an unknown option.
_COMMON_FIELDS: frozenset[str] = frozenset(
    {"description", "input_schema", "kind", "enabled", "annotations"}
)

# MCP tool annotation keys a spec entry's ``annotations`` object may carry (the
# MCP wire names). All are booleans except ``title``. They are hints to the
# client: ChatGPT, for one, asks the user to confirm every call to a tool that
# does not say ``readOnlyHint: true``.
_ANNOTATION_BOOL_KEYS: frozenset[str] = frozenset(
    {"readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"}
)
_ANNOTATION_KEYS: frozenset[str] = _ANNOTATION_BOOL_KEYS | {"title"}

# Kind defaults, merged under an entry's own ``annotations`` (the entry wins).
# ``openWorldHint: false``: every generic kind talks only to the configured
# Siebel, a closed system. The python kind has no default because its handlers'
# HTTP verbs vary; each python entry states its own.
READ_ONLY_ANNOTATIONS: Mapping[str, Any] = {"readOnlyHint": True, "openWorldHint": False}
WRITE_ANNOTATIONS: Mapping[str, Any] = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}
DESTRUCTIVE_ANNOTATIONS: Mapping[str, Any] = {
    "readOnlyHint": False,
    "destructiveHint": True,
    "openWorldHint": False,
}


def _validate_annotations(value: Any) -> str | None:
    """Shape check for an entry's ``annotations``. Returns a reason, or None."""
    if not isinstance(value, dict):
        return "'annotations' must be an object"
    unknown = set(value) - _ANNOTATION_KEYS
    if unknown:
        return f"unknown annotation key(s) {sorted(unknown)} (allowed: {sorted(_ANNOTATION_KEYS)})"
    for key, item in value.items():
        if key == "title":
            if not isinstance(item, str):
                return "annotation 'title' must be a string"
        elif not isinstance(item, bool):
            return f"annotation {key!r} must be a boolean"
    return None

# (entry, tool_name, resolved input_schema) -> None; raise on an invalid
# kind-specific option. Called once per entry at load time.
ValidateFn = Callable[[dict[str, Any], str, dict[str, Any]], None]

# (entry, tool_name) -> the ToolHandler ToolRegistry.call() will invoke. The
# executor is resolved/bound once at load time; the returned callable closes over
# the spec entry's kind-specific options.
AssembleFn = Callable[[dict[str, Any], str], Any]


@dataclass(frozen=True)
class _KindSpec:
    name: str
    # Kind-specific option keys the entry may carry.
    allowed_options: frozenset[str]
    # Kind-specific option keys the entry must carry.
    required_options: frozenset[str]
    validate: ValidateFn
    assemble: AssembleFn
    # MCP annotations every entry of this kind gets unless it overrides them.
    default_annotations: Mapping[str, Any] = field(default_factory=dict)
