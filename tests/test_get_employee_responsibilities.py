"""get_employee_responsibilities — the documented error contract (WP7).

Self-derived identity (no arguments), the exact-login search with ViewMode,
uniqueness before use, the diagnostic child pagination (two pages, duplicate/
regressing cursors, truncation), the error classes (404/401/403 distinguished,
no blanket "user not found"), the literal escaping, and the operator opt-in.
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest

from mcp_siebel.config import AppSettings
from mcp_siebel.identity import CallerIdentity
from mcp_siebel.siebel_client import SiebelError, SiebelQueryResult
from mcp_siebel.tools import SessionContext, ToolRegistry

pytestmark = pytest.mark.asyncio

BO, BC, CHILD = "Employee ERM", "Employee", "Responsibility"


@pytest.fixture
def registry(tmp_path) -> ToolRegistry:
    """The bundled spec ships the tool disabled (operator opt-in). These tests
    enable it the documented way: an operator spec layered over the bundled
    one with ``enabled: true``."""
    from importlib.resources import files

    bundled = json.loads(files("mcp_siebel").joinpath("specs", "tool_specs.json").read_text(encoding="utf-8"))
    bundled["tools"]["get_employee_responsibilities"]["enabled"] = True
    path = tmp_path / "operator_spec.json"
    path.write_text(json.dumps(bundled), encoding="utf-8")
    return ToolRegistry(AppSettings(_env_file=None, tools_spec_path=str(path)))


def _session(client: AsyncMock, identity_kind: str = "human", login: str = "EMP_TEST") -> SessionContext:
    cache = AsyncMock()
    return SessionContext(
        session_id="s1",
        client=client,
        cache=cache,
        identity=CallerIdentity(kind=identity_kind, login_hint=login, subject="sub-a", issuer="iss"),  # type: ignore[arg-type]
    )


def _result(items: list[dict], *, has_more: bool = False, next_start_row: int | None = None) -> SiebelQueryResult:
    return SiebelQueryResult(items=items, total_count=len(items), has_more=has_more, offset=0, page_size=100,
                             next_start_row=next_start_row)


def _make_client(employee_result: SiebelQueryResult, child_pages: list[SiebelQueryResult]) -> AsyncMock:
    client = AsyncMock()
    client.query = AsyncMock(return_value=employee_result)
    client.query_child_records = AsyncMock(side_effect=list(child_pages))
    return client


def _text_of(result: dict) -> str:
    return result["content"][0]["text"]


async def _call(registry: ToolRegistry, session: SessionContext) -> dict:
    return await registry.call("get_employee_responsibilities", {}, session)


async def test_self_lookup_returns_sorted_unique_names(registry) -> None:
    """The happy path: self identity from the session, exact-login search with
    ViewMode and no BO fallback, child names deduplicated and sorted."""
    client = _make_client(
        _result([{"Id": "E1", "Login Name": "EMP_TEST"}]),
        [_result([{"Name": "Sales"}, {"Name": "Admin"}, {"Name": "Sales"}])],
    )
    result = await _call(registry, _session(client))
    payload = json.loads(_text_of(result))
    assert payload["login"] == "EMP_TEST"
    assert payload["responsibilities"] == ["Admin", "Sales"]
    assert payload["count"] == 2
    assert payload["truncated"] is False
    assert payload["identity_kind"] == "human"
    # The employee search: exact login, id+login fields only, no BO fallback.
    _, kwargs = client.query.call_args
    assert kwargs["search_spec"] == "[Login Name] = 'EMP_TEST'"
    assert kwargs["fields"] == ["Id", "Login Name"]
    assert kwargs["view_mode"] == "Organization"
    assert kwargs["bo_fallback"] is False
    # The child call runs under the same mapping.
    child_call = client.query_child_records.call_args
    assert child_call.args[2] == "E1"
    assert child_call.args[3] == CHILD
    assert child_call.kwargs["view_mode"] == "Organization"


async def test_trusted_header_identity_is_labelled(registry) -> None:
    client = _make_client(
        _result([{"Id": "E1", "Login Name": "DEV_USER"}]),
        [_result([{"Name": "X"}])],
    )
    result = await _call(registry, _session(client, identity_kind="trusted_header", login="DEV_USER"))
    assert json.loads(_text_of(result))["identity_kind"] == "trusted_header"


async def test_caller_supplied_login_is_rejected(registry) -> None:
    """No lookup of another employee in the standard profile: any argument is
    rejected by the (empty) schema."""
    session = _session(_make_client(_result([]), []))
    result = await registry.call("get_employee_responsibilities", {"login": "someone-else"}, session)
    assert result.get("isError") is True
    assert "Invalid arguments" in _text_of(result)


async def test_zero_hits_means_no_visible_employee(registry) -> None:
    """An invisible employee stays invisible — no statement about existence."""
    client = _make_client(_result([]), [])
    result = await _call(registry, _session(client))
    assert result.get("isError") is True
    assert "No employee visible for this login" in _text_of(result)
    client.query_child_records.assert_not_called()


async def test_ambiguous_login_is_an_error_without_child_call(registry) -> None:
    client = _make_client(_result([{"Id": "E1"}, {"Id": "E2"}]), [])
    result = await _call(registry, _session(client))
    assert result.get("isError") is True
    assert "ambiguous" in _text_of(result)
    client.query_child_records.assert_not_called()


async def test_empty_child_result_is_a_valid_empty_list(registry) -> None:
    client = _make_client(_result([{"Id": "E1", "Login Name": "EMP_TEST"}]), [_result([])])
    result = await _call(registry, _session(client))
    payload = json.loads(_text_of(result))
    assert payload["responsibilities"] == []
    assert payload["count"] == 0
    assert payload["truncated"] is False


async def test_two_pages_are_followed(registry) -> None:
    client = _make_client(
        _result([{"Id": "E1", "Login Name": "EMP_TEST"}]),
        [
            _result([{"Name": "A"}], has_more=True, next_start_row=100),
            _result([{"Name": "B"}]),
        ],
    )
    result = await _call(registry, _session(client))
    payload = json.loads(_text_of(result))
    assert payload["responsibilities"] == ["A", "B"]
    assert payload["truncated"] is False
    offsets = [call.kwargs["offset"] for call in client.query_child_records.call_args_list]
    assert offsets[1] == 100


async def test_duplicate_or_regressing_cursor_is_an_error(registry) -> None:
    for bad_cursor in (100, 0):
        client = _make_client(
            _result([{"Id": "E1", "Login Name": "EMP_TEST"}]),
            [
                _result([{"Name": "A"}], has_more=True, next_start_row=bad_cursor),
                _result([{"Name": "A"}], has_more=True, next_start_row=bad_cursor),
            ],
        )
        result = await _call(registry, _session(client))
        assert result.get("isError") is True, bad_cursor
        assert "broken cursor" in _text_of(result) or "cannot be trusted" in _text_of(result)


async def test_unusable_cursor_marks_truncated_not_complete(registry) -> None:
    """has_more without a usable cursor is explicitly incomplete (B8), never a
    silent 'no more pages'."""
    client = _make_client(
        _result([{"Id": "E1", "Login Name": "EMP_TEST"}]),
        [_result([{"Name": "A"}], has_more=True, next_start_row=None)],
    )
    result = await _call(registry, _session(client))
    payload = json.loads(_text_of(result))
    assert payload["truncated"] is True


async def test_limit_reached_marks_truncation(registry) -> None:
    """More rows than query_max_records allows: truncated=true with the cap."""
    settings = AppSettings(_env_file=None, query_max_records=3, tools_spec_path=registry.spec_path)
    registry = ToolRegistry(settings)
    many = [{"Name": f"N{i}"} for i in range(10)]
    client = _make_client(_result([{"Id": "E1", "Login Name": "EMP_TEST"}]), [_result(many)])
    result = await _call(registry, _session(client))
    payload = json.loads(_text_of(result))
    assert payload["truncated"] is True
    assert len(payload["responsibilities"]) == 3


async def test_404_distinguishes_the_stage_without_user_claim(registry) -> None:
    client = AsyncMock()
    client.query = AsyncMock(side_effect=SiebelError("404", 404, "not found"))
    result = await _call(registry, _session(client))
    assert result.get("isError") is True
    assert "employee lookup" in _text_of(result)
    assert "user not found" not in _text_of(result).lower()


async def test_401_403_and_other_errors_are_distinguished(registry) -> None:
    for status, expected in ((401, "expired"), (403, "denied"), (500, "could not be completed")):
        client = AsyncMock()
        client.query = AsyncMock(side_effect=SiebelError(str(status), status, "body"))
        result = await _call(registry, _session(client))
        assert expected in _text_of(result), status


async def test_login_literal_escaping(registry) -> None:
    client = _make_client(_result([]), [])
    session = _session(client, login="O'BRIEN")
    await _call(registry, session)
    _, kwargs = client.query.call_args
    assert kwargs["search_spec"] == "[Login Name] = 'O''BRIEN'"
    # Characters with no escaping rule are rejected up front.
    session2 = _session(_make_client(_result([]), []), login='BAD"LOGIN')
    result = await _call(registry, session2)
    assert result.get("isError") is True
    assert "not allowed" in _text_of(result)


async def test_missing_identity_is_an_error(registry) -> None:
    session = _session(_make_client(_result([]), []))
    session.identity = None
    result = await _call(registry, session)
    assert result.get("isError") is True
    assert "No verified identity" in _text_of(result)


async def test_disabled_by_default_and_enabled_by_operator_spec(tmp_path) -> None:
    """The bundled spec ships the tool disabled; an operator spec enables it
    (the documented delivery path for the read-only profile)."""
    bundled_registry = ToolRegistry(AppSettings(_env_file=None))
    result = await _call(bundled_registry, _session(_make_client(_result([]), [])))
    assert result.get("isError") is True
    assert "disabled" in _text_of(result)

    from importlib.resources import files

    bundled = json.loads(files("mcp_siebel").joinpath("specs", "tool_specs.json").read_text(encoding="utf-8"))
    entry = bundled["tools"]["get_employee_responsibilities"]
    assert entry["enabled"] is False
    assert entry["input_schema"]["properties"] == {}

    spec = {**bundled, "tools": {**bundled["tools"], "get_employee_responsibilities": {**entry, "enabled": True}}}
    path = tmp_path / "operator.json"
    path.write_text(json.dumps(spec))
    operator_registry = ToolRegistry(AppSettings(_env_file=None, tools_spec_path=str(path)))
    result = await _call(operator_registry, _session(_make_client(
        _result([{"Id": "E1", "Login Name": "EMP_TEST"}]), [_result([{"Name": "Sales"}])]
    )))
    assert json.loads(_text_of(result))["responsibilities"] == ["Sales"]


async def test_deviant_mapping_from_spec_reaches_the_client(registry, tmp_path) -> None:
    """The mapping comes from the spec entry's options block: an operator spec
    with different names sends EXACTLY those names into path, searchspec and
    field list — the handler adds nothing of its own."""
    from importlib.resources import files

    bundled = json.loads(files("mcp_siebel").joinpath("specs", "tool_specs.json").read_text(encoding="utf-8"))
    entry = dict(bundled["tools"]["get_employee_responsibilities"])
    entry["enabled"] = True
    entry["options"] = {
        "business_object": "Custom Employee BO",
        "business_component": "Emp",
        "child_component": "Resp",
        "login_field": "Alias",
        "id_field": "RowId",
        "name_field": "RespName",
        "view_mode": "",  # empty: the ViewMode parameter is omitted
    }
    spec = {**bundled, "tools": {**bundled["tools"], "get_employee_responsibilities": entry}}
    path = tmp_path / "deviant.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    deviant_registry = ToolRegistry(AppSettings(_env_file=None, tools_spec_path=str(path)))

    client = _make_client(
        _result([{"RowId": "R9", "Alias": "EMP_TEST"}]),
        [_result([{"RespName": "Custom Resp"}])],
    )
    result = await _call(deviant_registry, _session(client))
    payload = json.loads(_text_of(result))
    assert payload["responsibilities"] == ["Custom Resp"]

    query_call = client.query.call_args
    assert query_call.args[0] == "Custom Employee BO"
    assert query_call.args[1] == "Emp"
    assert query_call.kwargs["search_spec"] == "[Alias] = 'EMP_TEST'"
    assert query_call.kwargs["fields"] == ["RowId", "Alias"]
    assert query_call.kwargs["view_mode"] is None
    assert query_call.kwargs["bo_fallback"] is False

    child_call = client.query_child_records.call_args
    assert child_call.args[0] == "Custom Employee BO"
    assert child_call.args[1] == "Emp"
    assert child_call.args[2] == "R9"
    assert child_call.args[3] == "Resp"
    assert child_call.kwargs["fields"] == ["RespName"]
    assert child_call.kwargs["view_mode"] is None
