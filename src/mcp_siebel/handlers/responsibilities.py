"""``get_employee_responsibilities`` — the signed-in user's visible responsibilities.

An operator-enabled, read-only ``python``-kind tool (``enabled: false`` in the
bundled spec — an operator flips it on via ``SIEBEL_TOOLS_SPEC_PATH``). The
call takes **no arguments**: "my" responsibilities means the ones visible to
the identity of the verified session — never a login chosen by the caller. A
lookup of another employee would be a separately enabled capability running
with the caller's permissions; it is deliberately absent from the standard
profile.

Identity comes only from the session: the human principal of the verified
access token in oauth2 mode, the trusted-header username in sso_header mode
(labelled ``identity_kind: "trusted_header"`` in the result).

Search flow (the mapping lives in the spec entry's ``options`` block —
maintained with the tool, hot-reloaded with the spec, and to be verified
against the target installation; no guessing, no visibility try-out):

1. exact match on the login field (``Employee ERM / Employee / Login Name``),
   reading only the id and login fields, uniqueness established before use
   (never a blind first-hit);
2. the child rows under ``/data/{bo}/{bc}/{id}/Responsibility`` with the name
   field, paginated with a diagnostic cursor (``complete`` / ``truncated`` /
   ``cursor_error`` — never silently "no more pages"), bounded by
   ``query_max_records`` and a fixed page cap.

The names inform the user; they are no substitute for Siebel authorization —
the output makes no authorization decisions.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from ..common import _error, _json_text, _require_auth
from ..siebel_client import SiebelError

if TYPE_CHECKING:
    from ..tools import ToolContext

log = logging.getLogger("mcp-siebel")

# Hard cap on child pages per lookup, so even pathological servers that return
# empty pages with a never-advancing-but-"valid" cursor terminate. query_max_records
# caps the raw row count; this caps the request count.
_MAX_CHILD_PAGES = 50

# The mapping keys this handler defines (see the spec entry's ``options``
# block). Every key except ``view_mode`` is required; ``view_mode`` may be an
# empty string, which omits the ViewMode parameter (the 0.2.2 request shape).
_REQUIRED_OPTION_KEYS = (
    "business_object",
    "business_component",
    "child_component",
    "login_field",
    "id_field",
    "name_field",
)
_OPTIONAL_OPTION_KEYS = ("view_mode",)


def validate_options(options: dict[str, Any]) -> None:
    """Load-time validation of the spec entry's ``options`` block (fail closed).

    Called by the spec loader on every (re)load; a ValueError fails the load
    (first load aborts startup, a reload keeps the last valid set). Unknown
    keys are rejected so a typo can't silently switch a mapping key off.
    """
    if not isinstance(options, dict):
        raise ValueError("'options' must be a JSON object")
    for key in _REQUIRED_OPTION_KEYS:
        value = options.get(key)
        if not isinstance(value, str) or not value:
            raise ValueError(f"'options.{key}' must be a non-empty string")
    view_mode = options.get("view_mode")
    if view_mode is not None and (not isinstance(view_mode, str)):
        raise ValueError("'options.view_mode' must be a string (empty omits the parameter)")
    unknown = set(options) - set(_REQUIRED_OPTION_KEYS) - set(_OPTIONAL_OPTION_KEYS)
    if unknown:
        raise ValueError(f"unknown option(s) {sorted(unknown)}")


async def _get_employee_responsibilities(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    if args:
        # The registry's empty schema + additionalProperties:false already
        # rejects any argument; this is defence in depth for direct calls.
        return _error("This tool takes no arguments — it always returns the signed-in user's own responsibilities.")
    auth = _require_auth(ctx)
    if isinstance(auth, dict):
        return auth
    session = auth
    identity = session.identity
    if identity is None or not identity.login_hint:
        return _error("No verified identity on this session — sign in first.")
    # The mapping comes exclusively from the spec entry's options block
    # (ctx.tool_options), never from settings or arguments. validate_options
    # guaranteed the required keys at load time; a spec without them cannot
    # load, so direct indexing is safe here.
    opts = ctx.tool_options
    bo = opts["business_object"]
    bc = opts["business_component"]
    child = opts["child_component"]
    login_field = opts["login_field"]
    id_field = opts["id_field"]
    name_field = opts["name_field"]
    view_mode = opts.get("view_mode") or None
    settings = ctx.settings

    login = identity.login_hint
    # Reuse the searchspec literal handling of the query executor: single
    # quotes doubled, characters with no escaping rule rejected. Local helper
    # (executors/query.py holds the template renderer; this is the literal half).
    safe_login = _siebel_literal(login)
    if safe_login is None:
        return _error("The login contains a character that is not allowed in a Siebel searchspec.")

    # 1. The employee record: exact login match, only id + login fields, two-row
    #    page so a duplicate is detected, no BO-name fallback (parent id and
    #    child path must belong to the same business object).
    try:
        employee = await session.client.query(  # type: ignore[union-attr]
            bo,
            bc,
            search_spec=f"[{login_field}] = '{safe_login}'",
            fields=[id_field, login_field],
            page_size=2,
            view_mode=view_mode,
            bo_fallback=False,
        )
    except SiebelError as exc:
        return _lookup_error(exc, stage="employee lookup")
    items = employee.items or []
    if not items:
        # An invisible employee stays invisible: no statement about existence.
        return _error("No employee visible for this login.")
    if len(items) > 1 or employee.has_more:
        return _error("The login is ambiguous in the visible data — the responsibilities cannot be determined.")
    record = items[0]
    employee_id = record.get(id_field)
    if not employee_id:
        return _error("The employee record carries no Id — the responsibility lookup cannot continue.")

    # 2. The child responsibility names, with a diagnostic pagination walk.
    names: list[str] = []
    truncated = False
    seen_cursors: set[str] = set()
    offset = 0
    for page_index in range(_MAX_CHILD_PAGES):
        try:
            page = await session.client.query_child_records(  # type: ignore[union-attr]
                bo,
                bc,
                str(employee_id),
                child,
                fields=[name_field],
                page_size=min(settings.query_max_records, 100),
                offset=offset,
                view_mode=view_mode,
            )
        except SiebelError as exc:
            return _lookup_error(exc, stage="responsibility lookup")
        names.extend(_names_of(page.items, name_field))
        if len(names) > settings.query_max_records:
            truncated = True
            names = names[: settings.query_max_records]
            break
        if not page.has_more:
            break
        cursor = page.next_start_row
        if cursor is None:
            # has_more without a usable cursor: B8's silent "no more pages"
            # must not happen here — the result is explicitly incomplete.
            truncated = True
            log.warning("Responsibility pagination: nextSet without a usable cursor at offset %s", offset)
            break
        cursor_key = str(cursor)
        if cursor_key in seen_cursors or cursor <= offset:
            return _error("The responsibility pagination returned a broken cursor — the result cannot be trusted.")
        seen_cursors.add(cursor_key)
        offset = cursor
    else:
        # Page cap reached with still-more pending: a documented truncation.
        truncated = True

    if session.siebel_confirmed is False:
        # Every successful call above has now spoken to Siebel.
        session.siebel_confirmed = True

    unique = sorted(set(names))
    return _json_text(
        {
            "login": login,
            "responsibilities": unique,
            "count": len(unique),
            "truncated": truncated,
            "identity_kind": identity.kind,
        }
    )


def _names_of(items: list[dict[str, Any]] | None, name_field: str) -> list[str]:
    """The child name values in original spelling; a missing name is a mapping
    or response problem, not an empty assignment."""
    names: list[str] = []
    for item in items or []:
        value = item.get(name_field)
        if value is None or value == "":
            log.warning("Responsibility row without a '%s' value — mapping problem?", name_field)
            continue
        names.append(str(value))
    return names


def _siebel_literal(value: str) -> str | None:
    """Escape a value for a Siebel searchspec single-quoted literal. ``'`` is
    doubled; ``"``, ``[``, ``]`` have no safe escaping rule and are rejected
    (mirrors executors/query.py's template rendering)."""
    if any(ch in value for ch in ('"', "[", "]")):
        return None
    return value.replace("'", "''")


def _lookup_error(exc: SiebelError, *, stage: str) -> dict[str, Any]:
    """Distinguish the failure classes of the error contract. No broadening
    fallback, no partial result presented as complete, no "user not found"
    claimed from an ambiguous 404."""
    if exc.status_code == 404:
        return _error(f"The {stage} endpoint is not available (Siebel HTTP 404).")
    if exc.status_code == 401:
        return _error("The Siebel session has expired. Refresh the page or log in again.")
    if exc.status_code == 403:
        return _error(f"The {stage} was denied by Siebel — the signed-in user lacks the required access.")
    return _error(f"The {stage} could not be completed (Siebel HTTP {exc.status_code}).")
