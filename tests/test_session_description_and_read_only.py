"""CR-3: the session tool's description in oauth2 mode, and CR-8: the
read-only section of the server instructions."""

from __future__ import annotations

import json
from importlib.resources import files

from mcp_siebel.config import AppSettings
from mcp_siebel.system_prompt import load_instructions, tools_are_read_only
from mcp_siebel.tools import ToolRegistry


def _bundled_spec() -> dict:
    return json.loads(files("mcp_siebel").joinpath("specs", "tool_specs.json").read_text(encoding="utf-8"))


def test_oauth2_replaces_session_tool_description() -> None:
    reg = ToolRegistry(AppSettings(), auth_mode="oauth2")
    tool = {t["name"]: t for t in reg.list_tools()}[reg.session_tool_name]
    assert "session_id" not in tool["description"]
    assert "no call is needed before other tools" in tool["description"]


def test_sso_header_keeps_spec_description() -> None:
    reg = ToolRegistry(AppSettings(), auth_mode="sso_header")
    tool = {t["name"]: t for t in reg.list_tools()}[reg.session_tool_name]
    assert tool["description"] == _bundled_spec()["tools"][reg.session_tool_name]["description"]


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
    assert "## Read-only connection" in load_instructions("authenticate", "oauth2", read_only=True)
    assert "## Read-only connection" not in load_instructions("authenticate", "oauth2", read_only=False)
