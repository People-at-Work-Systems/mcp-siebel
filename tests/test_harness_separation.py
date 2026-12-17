"""The MCP server and the harness stay strictly separate (PLAN.md section 4.1).

The harness (``harness/``, release 0.3.0) is a separate Python package and a
separate Node project. It talks to this server only through the public MCP
interface (Streamable HTTP), like any other client — so the server must never
import the harness package, and nothing under ``harness/`` may end up in the
server wheel. This test pins both directions without depending on the harness
directory existing (CI runs it on server-only changes too):

- an AST scan over ``src/mcp_siebel`` rejects any import of
  ``mcp_siebel_harness``;
- the wheel contents guarantee: ``[tool.hatch.build.targets.wheel] packages``
  lists exactly ``src/mcp_siebel``, so nothing else can enter the wheel.

The mirror test on the harness side (``harness/backend/tests/
test_separation.py``) rejects imports of ``mcp_siebel`` in the harness.
"""

from __future__ import annotations

import ast
from pathlib import Path

import tomllib

_REPO = Path(__file__).resolve().parents[1]
_SRC = _REPO / "src" / "mcp_siebel"


def _iter_import_targets(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module


def test_server_source_does_not_import_the_harness() -> None:
    offenders: list[str] = []
    for path in sorted(_SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for target in _iter_import_targets(tree):
            if target == "mcp_siebel_harness" or target.startswith("mcp_siebel_harness."):
                offenders.append(f"{path.relative_to(_SRC)}: {target}")
    assert not offenders, f"the server imports the harness: {offenders}"


def test_wheel_packages_only_the_server() -> None:
    """The wheel is built from ``packages = ["src/mcp_siebel"]`` alone — that
    is the structural guarantee that nothing from ``harness/`` (or anywhere
    else) ships with the server."""
    pyproject = tomllib.loads((_REPO / "pyproject.toml").read_text(encoding="utf-8"))
    packages = pyproject["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"]
    assert packages == ["src/mcp_siebel"], f"unexpected wheel packages: {packages}"
