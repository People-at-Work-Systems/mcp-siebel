"""The python-kind ``options`` block: loader acceptance, fail-closed handler
validation, hot-reload reach, snapshot atomicity — and the regression guard
that the responsibility mapping left AppSettings.

Covers the assignment's loader contract: ``options`` accepted for python (an
object with string keys), rejected for other kinds, validated at load time by
the handler module's optional ``validate_options`` (first load aborts, a
failed reload keeps the last valid set). An options-only change swaps the
snapshot on reload — the handler sees the new values on its next call — but
does NOT bump ``spec_version``/``content_hash`` and fires no change-hook,
because clients see neither ``options`` nor any exposed change.
"""

from __future__ import annotations

import json
import threading

import pytest

from mcp_siebel.config import AppSettings
from mcp_siebel.kinds import _SpecError
from mcp_siebel.tools import ToolRegistry
from tests.test_tool_specs import _bump_mtime, _bundled_defs, _bundled_tools


def _write_spec(path, tools: dict[str, object]) -> None:
    payload: dict[str, object] = {"$defs": _bundled_defs(), "tools": tools}
    path.write_text(json.dumps(payload, sort_keys=True, indent=2), encoding="utf-8")


def _probe_entry(options: dict[str, object] | None = None) -> dict[str, object]:
    entry: dict[str, object] = {
        "description": "probe tool",
        "kind": "python",
        "enabled": True,
        "handler": "mcp_siebel.handlers.probe:probe",
        "input_schema": {"type": "object", "properties": {}},
    }
    if options is not None:
        entry["options"] = options
    return entry


def _registry(path) -> ToolRegistry:
    settings = AppSettings(_env_file=None)
    settings.tools_spec_path = str(path)
    return ToolRegistry(settings)


def _text_of(result: dict) -> str:
    return result["content"][0]["text"]


# --------------------------------------------------------------------------- #
# Loader acceptance / rejection
# --------------------------------------------------------------------------- #


async def test_options_accepted_for_python_kind(tmp_path) -> None:
    path = tmp_path / "spec.json"
    _write_spec(
        path,
        {"calculate_date": _bundled_tools()["calculate_date"], "probe": _probe_entry({"marker": "m1"})},
    )
    registry = _registry(path)
    assert registry._tools["probe"].options == {"marker": "m1"}
    result = await registry.call("probe", {}, None)
    assert _text_of(result) == "m1"


def test_options_must_be_an_object(tmp_path) -> None:
    path = tmp_path / "spec.json"
    entry = _probe_entry("not-an-object")
    _write_spec(path, {"calculate_date": _bundled_tools()["calculate_date"], "probe": entry})
    with pytest.raises(_SpecError, match="options.*object"):
        _registry(path)


def test_options_rejected_for_other_kinds(tmp_path) -> None:
    path = tmp_path / "spec.json"
    query_data = dict(_bundled_tools()["query_data"])
    query_data["options"] = {"marker": "no"}
    _write_spec(path, {"calculate_date": _bundled_tools()["calculate_date"], "query_data": query_data})
    with pytest.raises(_SpecError, match="unknown option"):
        _registry(path)


def test_options_with_non_string_keys_rejected() -> None:
    # json.loads always yields string keys, so this is reachable only via a
    # direct model dict — the loader guard still holds (unit level).
    from mcp_siebel.tools import _validate_python

    with pytest.raises(_SpecError, match="string keys"):
        _validate_python(
            {"handler": "mcp_siebel.handlers.probe:probe", "options": {1: "not a string key"}},
            "probe",
            {"type": "object", "properties": {}},
        )


# --------------------------------------------------------------------------- #
# validate_options (fail closed)
# --------------------------------------------------------------------------- #


def test_validate_options_unknown_key_is_a_load_error(tmp_path) -> None:
    path = tmp_path / "spec.json"
    _write_spec(
        path,
        {"calculate_date": _bundled_tools()["calculate_date"], "probe": _probe_entry({"marker": "m", "extra": "x"})},
    )
    with pytest.raises(_SpecError, match="unknown option"):
        _registry(path)


def test_validate_options_empty_value_is_a_load_error(tmp_path) -> None:
    path = tmp_path / "spec.json"
    _write_spec(
        path,
        {"calculate_date": _bundled_tools()["calculate_date"], "probe": _probe_entry({"marker": ""})},
    )
    with pytest.raises(_SpecError, match="marker"):
        _registry(path)


def test_validate_options_missing_required_key_is_a_load_error(tmp_path) -> None:
    """The responsibilities handler's validate_options is the real validator:
    an options block without the required mapping keys cannot even load."""
    path = tmp_path / "spec.json"
    entry = {
        "description": "responsibilities",
        "kind": "python",
        "enabled": True,
        "handler": "mcp_siebel.handlers.responsibilities:_get_employee_responsibilities",
        "options": {"business_object": "Employee ERM"},  # the other required keys missing
        "input_schema": {"type": "object", "properties": {}},
    }
    _write_spec(path, {"calculate_date": _bundled_tools()["calculate_date"], "tool": entry})
    with pytest.raises(_SpecError, match="business_component"):
        _registry(path)


async def test_failed_reload_keeps_last_valid_options(tmp_path) -> None:
    path = tmp_path / "spec.json"
    _write_spec(
        path,
        {"calculate_date": _bundled_tools()["calculate_date"], "probe": _probe_entry({"marker": "valid"})},
    )
    registry = _registry(path)
    assert _text_of(await registry.call("probe", {}, None)) == "valid"

    # A reload with invalid options keeps the last valid set serving.
    path.write_text(
        json.dumps(
            {
                "$defs": _bundled_defs(),
                "tools": {
                    "calculate_date": _bundled_tools()["calculate_date"],
                    "probe": _probe_entry({"marker": ""}),
                },
            },
            sort_keys=True,
            indent=2,
        ),
        encoding="utf-8",
    )
    _bump_mtime(path)
    registry.reload()
    assert _text_of(await registry.call("probe", {}, None)) == "valid"


# --------------------------------------------------------------------------- #
# Hot-reload reach and spec_version behaviour
# --------------------------------------------------------------------------- #


async def test_options_only_change_reaches_handler_without_restart(tmp_path) -> None:
    path = tmp_path / "spec.json"
    tools_v1 = {"calculate_date": _bundled_tools()["calculate_date"], "probe": _probe_entry({"marker": "v1"})}
    _write_spec(path, tools_v1)
    registry = _registry(path)
    notified: list[object] = []
    registry.subscribe(lambda snapshot: notified.append(snapshot))
    version_before = registry.snapshot().spec_version
    assert _text_of(await registry.call("probe", {}, None)) == "v1"

    # v2 changes ONLY the options block — nothing clients see.
    path.write_text(
        json.dumps(
            {
                "$defs": _bundled_defs(),
                "tools": {
                    "calculate_date": _bundled_tools()["calculate_date"],
                    "probe": _probe_entry({"marker": "v2"}),
                },
            },
            sort_keys=True,
            indent=2,
        ),
        encoding="utf-8",
    )
    _bump_mtime(path)
    registry.reload()

    # The snapshot was replaced: the handler sees the new options immediately…
    assert _text_of(await registry.call("probe", {}, None)) == "v2"
    # …while the exposed-list identity and the client-facing notifications
    # stay untouched (clients see neither options nor any list change).
    assert registry.snapshot().spec_version == version_before
    assert not notified, "an options-only change must not fire tools/list_changed"


def test_spec_version_and_hash_unchanged_on_options_only_change(tmp_path) -> None:
    path = tmp_path / "spec.json"
    _write_spec(path, {"calculate_date": _bundled_tools()["calculate_date"], "probe": _probe_entry({"marker": "v1"})})
    registry = _registry(path)
    before = registry.health_status()

    path.write_text(
        json.dumps(
            {
                "$defs": _bundled_defs(),
                "tools": {
                    "calculate_date": _bundled_tools()["calculate_date"],
                    "probe": _probe_entry({"marker": "v2"}),
                },
            },
            sort_keys=True,
            indent=2,
        ),
        encoding="utf-8",
    )
    _bump_mtime(path)
    registry.reload()

    after = registry.health_status()
    assert after["spec_version"] == before["spec_version"]
    assert after["content_hash"] == before["content_hash"]


# --------------------------------------------------------------------------- #
# Snapshot atomicity: handler, validator and tool_options of one call
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_concurrent_call_never_mixes_tools_and_options(tmp_path) -> None:
    """Same shape as the preferred_fields atomicity test: the tool map and the
    ctx.tool_options of one call must come from the same snapshot. v1 carries
    the probe with marker "v1"; v2 removes the probe. A call may answer "v1"
    (both from v1) or "Unknown tool" (both from v2) — but never the probe
    handler with v2's empty options (the "(none)" fallback) or vice versa."""
    import asyncio

    path = tmp_path / "spec.json"
    v1 = {
        "$defs": _bundled_defs(),
        "tools": {"calculate_date": _bundled_tools()["calculate_date"], "probe": _probe_entry({"marker": "v1"})},
    }
    v2 = {"$defs": _bundled_defs(), "tools": {"calculate_date": _bundled_tools()["calculate_date"]}}
    path.write_text(json.dumps(v1, sort_keys=True, indent=2), encoding="utf-8")
    registry = _registry(path)

    stop = threading.Event()

    def flip() -> None:
        version = 0
        while not stop.is_set():
            version += 1
            path.write_text(json.dumps(v2 if version % 2 == 0 else v1, sort_keys=True, indent=2), encoding="utf-8")
            _bump_mtime(path)
            try:
                registry.reload()
            except Exception:  # noqa: BLE001 — a mid-reload race is reloaded on the next flip
                pass

    thread = threading.Thread(target=flip, daemon=True)
    thread.start()
    try:
        async def one_call() -> str:
            return _text_of(await registry.call("probe", {}, None))

        async def many_calls() -> list[str]:
            results = []
            for _ in range(200):
                results.append(await one_call())
                await asyncio.sleep(0)
            return results

        results = await many_calls()
    finally:
        stop.set()
        thread.join(timeout=5)

    bad = [r for r in results if r not in {"v1", 'Unknown tool "probe".'}]
    assert not bad, f"calls mixed spec versions: {bad[:3]}"


# --------------------------------------------------------------------------- #
# Regression guard: the mapping left AppSettings
# --------------------------------------------------------------------------- #


def test_appsettings_has_no_employee_fields() -> None:
    """The responsibility mapping lives in the spec entry's options block —
    AppSettings must not grow it back."""
    offenders = [name for name in AppSettings.model_fields if name.startswith("employee_")]
    assert not offenders, f"employee_* settings reappeared: {offenders}"


# --------------------------------------------------------------------------- #
# validate_options runs on every load — also without an options block
# --------------------------------------------------------------------------- #


def _responsibilities_entry(enabled: bool = True, options: dict | None = None) -> dict[str, object]:
    """A python-kind entry for the responsibilities handler, with a marker for
    the missing-block cases: the handler's validate_options enforces its
    required mapping keys."""
    entry: dict[str, object] = {
        "description": "responsibilities",
        "kind": "python",
        "enabled": enabled,
        "handler": "mcp_siebel.handlers.responsibilities:_get_employee_responsibilities",
        "input_schema": {"type": "object", "properties": {}},
    }
    if options is not None:
        entry["options"] = options
    return entry


def _valid_responsibilities_options() -> dict[str, object]:
    return {
        "business_object": "Employee ERM",
        "business_component": "Employee",
        "child_component": "Responsibility",
        "login_field": "Login Name",
        "id_field": "Id",
        "name_field": "Name",
        "view_mode": "Organization",
    }


def test_responsibilities_without_options_is_a_load_error(tmp_path) -> None:
    """An operator spec that enables the tool but omits the options block must
    fail at load time (fail closed), not with a KeyError at the first call."""
    path = tmp_path / "spec.json"
    _write_spec(path, {"calculate_date": _bundled_tools()["calculate_date"], "tool": _responsibilities_entry()})
    with pytest.raises(_SpecError) as excinfo:
        _registry(path)
    assert "tool" in str(excinfo.value)
    assert "business_object" in str(excinfo.value)


def test_responsibilities_with_empty_options_is_a_load_error(tmp_path) -> None:
    path = tmp_path / "spec.json"
    _write_spec(
        path,
        {"calculate_date": _bundled_tools()["calculate_date"], "tool": _responsibilities_entry(options={})},
    )
    with pytest.raises(_SpecError) as excinfo:
        _registry(path)
    assert "business_object" in str(excinfo.value)


async def test_reload_with_removed_options_keeps_last_valid(tmp_path) -> None:
    """Hot-reload: dropping a required options block fails the reload — the
    last valid set keeps serving and calls still work."""
    path = tmp_path / "spec.json"
    _write_spec(
        path,
        {
            "calculate_date": _bundled_tools()["calculate_date"],
            "tool": _responsibilities_entry(options=_valid_responsibilities_options()),
            "probe": _probe_entry({"marker": "still-serving"}),
        },
    )
    registry = _registry(path)
    assert _text_of(await registry.call("probe", {}, None)) == "still-serving"

    path.write_text(
        json.dumps(
            {
                "$defs": _bundled_defs(),
                "tools": {
                    "calculate_date": _bundled_tools()["calculate_date"],
                    "tool": _responsibilities_entry(),  # options block removed
                    "probe": _probe_entry({"marker": "should-not-load"}),
                },
            },
            sort_keys=True,
            indent=2,
        ),
        encoding="utf-8",
    )
    _bump_mtime(path)
    registry.reload()
    assert _text_of(await registry.call("probe", {}, None)) == "still-serving"


async def test_probe_without_options_still_loads(tmp_path) -> None:
    """The probe validator accepts {} — a python tool without an options block
    keeps loading (validate_options only enforces what the handler requires)."""
    path = tmp_path / "spec.json"
    _write_spec(
        path,
        {"calculate_date": _bundled_tools()["calculate_date"], "probe": _probe_entry()},
    )
    registry = _registry(path)
    assert _text_of(await registry.call("probe", {}, None)) == "(none)"


async def test_handler_without_validate_options_loads_with_and_without_options(tmp_path) -> None:
    """A module that offers no validate_options is never called — entries with
    and without an options block load exactly as before."""
    path = tmp_path / "spec.json"
    entry_with = {
        "description": "no validator",
        "kind": "python",
        "enabled": True,
        "handler": "mcp_siebel.handlers.records:_aggregate_data",
        "options": {"anything": "goes-unvalidated"},
        "input_schema": {"type": "object", "properties": {}},
    }
    entry_without = {k: v for k, v in entry_with.items() if k != "options"}
    _write_spec(
        path,
        {
            "calculate_date": _bundled_tools()["calculate_date"],
            "with_block": entry_with,
            "without_block": entry_without,
        },
    )
    registry = _registry(path)
    assert registry._tools["with_block"].options == {"anything": "goes-unvalidated"}
    assert registry._tools["without_block"].options == {}


def test_disabled_tool_with_invalid_options_is_a_load_error(tmp_path) -> None:
    """enabled: false does not bypass load-time validation — a disabled tool
    with an invalid options block fails the load like any other entry (the
    loader validates every entry, exposed or not)."""
    path = tmp_path / "spec.json"
    _write_spec(
        path,
        {
            "calculate_date": _bundled_tools()["calculate_date"],
            "off": {**_probe_entry({"marker": ""}), "enabled": False},
        },
    )
    with pytest.raises(_SpecError, match="invalid options"):
        _registry(path)
