"""The read-only section of the server instructions (the session-tool
description parts of CR-3 died with the session tool itself)."""

from __future__ import annotations

import json
from importlib.resources import files

from mcp_siebel.config import AppSettings
from mcp_siebel.system_prompt import load_instructions, tools_are_read_only
from mcp_siebel.tools import ToolRegistry


def _bundled_spec() -> dict:
    return json.loads(files("mcp_siebel").joinpath("specs", "tool_specs.json").read_text(encoding="utf-8"))


def test_bundled_spec_is_read_only() -> None:
    assert tools_are_read_only(ToolRegistry(AppSettings()).list_tools()) is True


def test_a_write_tool_makes_it_not_read_only(tmp_path) -> None:
    spec = _bundled_spec()
    spec["tools"]["create_record"]["enabled"] = True
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    settings = AppSettings()
    settings.tools_spec_path = str(path)
    assert tools_are_read_only(ToolRegistry(settings).list_tools()) is False


def test_tool_without_hint_counts_as_write() -> None:
    assert tools_are_read_only([{"name": "x", "annotations": {}}]) is False


def test_read_only_section_only_when_asked() -> None:
    assert "## Read-only connection" in load_instructions(read_only=True)
    assert "## Read-only connection" not in load_instructions(read_only=False)
