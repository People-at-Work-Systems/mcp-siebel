"""Write the tool spec the end-to-end tests run against.

The bundled spec (src/mcp_siebel/specs/tool_specs.json) disables every write
tool. The harness's confirmation flow, the writer role and the audit trail can
only be exercised with one write tool switched on, so this copies the bundled
spec and enables exactly one: ``create_record``. Nothing else changes, and the
bundled file is never modified.

    python harness/deploy/mcp-siebel/make_e2e_spec.py

Output: harness/deploy/mcp-siebel/specs/tool_specs.e2e.json (git-ignored),
mounted at /specs in the mcp-siebel container and selected with
``MCP_TOOLS_SPEC=/specs/tool_specs.e2e.json`` (``make e2e`` does both).
"""

from __future__ import annotations

import json
from pathlib import Path

ENABLE = ("create_record",)
HERE = Path(__file__).resolve().parent
BUNDLED = HERE.parents[2] / "src" / "mcp_siebel" / "specs" / "tool_specs.json"
TARGET = HERE / "specs" / "tool_specs.e2e.json"


def main() -> None:
    spec = json.loads(BUNDLED.read_text(encoding="utf-8"))
    tools = spec.get("tools", spec)
    for name in ENABLE:
        if name not in tools:
            raise SystemExit(f"{name} not found in {BUNDLED}")
        tools[name]["enabled"] = True
    TARGET.parent.mkdir(exist_ok=True)
    # Same formatting as the bundled spec: 2-space indent, ASCII, no trailing newline.
    TARGET.write_text(json.dumps(spec, indent=2, ensure_ascii=True), encoding="utf-8")
    print(f"wrote {TARGET} (enabled: {', '.join(ENABLE)})")


if __name__ == "__main__":
    main()
