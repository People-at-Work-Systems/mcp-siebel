"""MCP tool annotations (readOnlyHint, destructiveHint, openWorldHint).

Clients use the hints to decide whether to ask the user before a call; ChatGPT
confirms every tool that does not say ``readOnlyHint: true``. Generic kinds get
a default from their ``_KindSpec``; python entries state their own in the spec;
an entry's ``annotations`` override the kind default key by key.
"""

from __future__ import annotations

import inspect
import json
from importlib.resources import files
from types import SimpleNamespace

import pytest

from mcp_siebel.config import AppSettings
from mcp_siebel.tools import _KINDS, ToolRegistry, _resolve_handler, _SpecError

# The classification from the change request (CR-2): readOnlyHint per tool.
READ_ONLY = {
    "aggregate_data",
    "count_records",
    "describe_business_object",
    "describe_business_object_json",
    "describe_repository",
    "describe_repository_json",
    "get_list_of_values",
    "get_record",
    "get_record_with_children",
    "list_business_objects",
    "list_business_objects_json",
    "list_rest_enabled_components",
    "query_all_records",
    "query_child_records",
    "query_child_records_json",
    "query_data",
    "query_records_json",
    "calculate_date",
    "get_query_syntax",
    "siebel_usage_guide",
    "download_attachment",
    "get_employee_responsibilities",
    "get_signed_in_user",
    "web_search",
}
WRITES = {
    "create_record",
    "create_record_json",
    "create_child_record",
    "upload_attachment",
    "update_record",
    "delete_record",
}
DESTRUCTIVE = {"update_record", "delete_record"}

# Client methods that change Siebel data. A python handler that calls one of
# these must not be marked read-only.
_WRITE_CLIENT_METHODS = ("create_record", "update_record", "delete_record", "create_child_record", "upload_attachment")
# Business-service POSTs that only read, and so may stay read-only.
_READ_ONLY_SERVICE_HANDLERS = {"get_list_of_values"}


def _bundled_spec() -> dict:
    return json.loads(files("mcp_siebel").joinpath("specs", "tool_specs.json").read_text(encoding="utf-8"))


def _registry_all_enabled(tmp_path) -> ToolRegistry:
    spec = _bundled_spec()
    for entry in spec["tools"].values():
        entry["enabled"] = True
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    settings = AppSettings()
    settings.tools_spec_path = str(path)
    return ToolRegistry(settings)


def test_classification_covers_every_bundled_tool() -> None:
    assert set(_bundled_spec()["tools"]) == READ_ONLY | WRITES


def test_bundled_annotations_match_classification(tmp_path) -> None:
    reg = _registry_all_enabled(tmp_path)
    for name, tool in reg._tools.items():
        ann = tool.annotations
        assert ann.get("readOnlyHint") is (name in READ_ONLY), (name, ann)
        if name in WRITES:
            assert ann.get("destructiveHint") is (name in DESTRUCTIVE), (name, ann)
        assert ann.get("openWorldHint") is (name == "web_search"), (name, ann)


def test_every_python_entry_states_its_annotations() -> None:
    missing = [
        n
        for n, e in _bundled_spec()["tools"].items()
        if e["kind"] == "python" and "readOnlyHint" not in e.get("annotations", {})
    ]
    assert missing == []


def test_kind_defaults() -> None:
    for kind in ("bc_query", "bc_read", "bc_describe", "static_text"):
        assert _KINDS[kind].default_annotations["readOnlyHint"] is True
    assert _KINDS["bc_upsert"].default_annotations == {
        "readOnlyHint": False,
        "destructiveHint": False,
        "openWorldHint": False,
    }
    assert _KINDS["bc_delete"].default_annotations["destructiveHint"] is True
    assert dict(_KINDS["python"].default_annotations) == {}


def test_write_handlers_are_never_read_only() -> None:
    """Guard: a python handler that calls a write method of the client, or a
    business-service POST not on the read allow-list, is not marked read-only."""
    for name, entry in _bundled_spec()["tools"].items():
        if entry["kind"] != "python" or not entry["annotations"].get("readOnlyHint"):
            continue
        source = inspect.getsource(_resolve_handler(entry["handler"]))
        for method in _WRITE_CLIENT_METHODS:
            assert f".{method}(" not in source, f"{name} calls {method} but is read-only"
        if "call_business_service(" in source:
            assert name in _READ_ONLY_SERVICE_HANDLERS, f"{name} POSTs to a business service but is read-only"


def _one_tool_spec(tmp_path, annotations) -> ToolRegistry:
    spec = _bundled_spec()
    entry = spec["tools"]["query_data"]
    if annotations is not None:
        entry["annotations"] = annotations
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    settings = AppSettings()
    settings.tools_spec_path = str(path)
    return ToolRegistry(settings)


def test_entry_overrides_kind_default(tmp_path) -> None:
    reg = _one_tool_spec(tmp_path, {"openWorldHint": True, "title": "Query"})
    ann = reg._tools["query_data"].annotations
    assert ann == {"readOnlyHint": True, "openWorldHint": True, "title": "Query"}


@pytest.mark.parametrize(
    "bad",
    [{"readOnly": True}, {"readOnlyHint": "yes"}, {"title": 3}, ["readOnlyHint"]],
)
def test_invalid_annotations_fail_the_load(tmp_path, bad) -> None:
    with pytest.raises(_SpecError):
        _one_tool_spec(tmp_path, bad)


@pytest.mark.asyncio
async def test_stdio_tools_list_carries_annotations(monkeypatch) -> None:
    import mcp_siebel.stdio as stdio

    monkeypatch.setattr(stdio, "registry", ToolRegistry(AppSettings()))
    tools = {t.name: t for t in (await stdio._list_tools(SimpleNamespace(), None)).tools}
    assert tools["query_data"].annotations.read_only_hint is True
    wire = tools["query_data"].model_dump(by_alias=True, exclude_none=True)
    assert wire["annotations"] == {"readOnlyHint": True, "openWorldHint": False}


@pytest.mark.asyncio
async def test_http_tools_list_carries_annotations(monkeypatch) -> None:
    import mcp_siebel.http_server as http_server

    monkeypatch.setattr(http_server, "registry", ToolRegistry(AppSettings()))
    ctx = SimpleNamespace(session=None)
    tools = {t.name: t for t in (await http_server._list_tools(ctx, None)).tools}  # type: ignore[arg-type]
    assert all(t.annotations is not None and t.annotations.read_only_hint is True for t in tools.values())
