"""The harness never imports the MCP server (PLAN.md section 4.1).

The harness talks to mcp-siebel only through the public MCP interface
(Streamable HTTP), like any other client — never through Python imports. This
test scans every module under ``src/mcp_siebel_harness`` for imports of
``mcp_siebel`` (the server's package) and fails on any. The mirror test on the
server side (``tests/test_harness_separation.py`` in the server suite) checks
the other direction and the wheel contents.
"""

from __future__ import annotations

import ast
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"


def _iter_import_targets(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module


def test_harness_source_does_not_import_the_server() -> None:
    offenders: list[str] = []
    for path in sorted(_SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for target in _iter_import_targets(tree):
            # "mcp_siebel" but not "mcp_siebel_harness"; the MCP SDK ("mcp")
            # is a library, not the server.
            if target == "mcp_siebel" or target.startswith("mcp_siebel."):
                offenders.append(f"{path.relative_to(_SRC)}: {target}")
    assert not offenders, f"harness imports the MCP server: {offenders}"


def test_dev_and_test_files_do_not_import_the_server() -> None:
    root = Path(__file__).resolve().parents[1]
    offenders: list[str] = []
    for path in sorted(list((root / "dev").rglob("*.py")) + list((root / "tests").rglob("*.py"))):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for target in _iter_import_targets(tree):
            if target == "mcp_siebel" or target.startswith("mcp_siebel."):
                offenders.append(f"{path.relative_to(root)}: {target}")
    assert not offenders, f"harness imports the MCP server: {offenders}"
