"""Generate ``src/mcp_siebel_harness/config.schema.json`` from the model.

The JSON Schema of the harness configuration file is an authoring aid (editors
validate and autocomplete a ``HARNESS_CONFIG`` file with it); the loader's
runtime validation stays the source of truth. It is built from the pydantic
model ``HarnessSettings`` — every field is a section; there are no secret
value fields (secrets are referenced by ``*_env`` names).

Run from ``harness/backend``:

    uv run python dev/generate_config_schema.py

The consistency test (``tests/test_config.py``) rebuilds the schema with the
same builder and fails when the shipped file is out of sync.

This is a dev aid — never shipped in the wheel (see CLAUDE.md).
"""

from __future__ import annotations

import json
from pathlib import Path

from mcp_siebel_harness.config import HarnessSettings

_TARGET = Path(__file__).resolve().parents[1] / "src" / "mcp_siebel_harness" / "config.schema.json"


def build_config_schema() -> dict:
    """The JSON Schema of the harness configuration file, built from
    ``HarnessSettings``. Keys starting with ``_`` or ``$`` are comments (any
    value, ignored by the loader)."""
    schema: dict = HarnessSettings.model_json_schema()
    schema.pop("title", None)
    schema.update(
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "https://mcp-siebel.dev/schemas/harness.config.schema.json",
            "title": "mcp-siebel harness configuration",
            "description": (
                "The harness configuration file (HARNESS_CONFIG). Every field is a "
                "section with the same names as the JSON. Secrets never live in this "
                "file: oidc.client_secret_env, llm.api_key_env and "
                "storage.encryption_key_env name environment variables. Environment "
                "overrides use the HARNESS_ prefix with __ between section and key "
                "(HARNESS_LLM__MODEL). Keys starting with _ or $ are comments. "
                "Read once at startup, never hot-reloaded."
            ),
            "patternProperties": {"^[_$]": {"description": "Comment key — ignored by the loader."}},
        }
    )
    return schema


def main() -> None:
    schema = build_config_schema()
    _TARGET.write_text(json.dumps(schema, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print(f"wrote {_TARGET}")


if __name__ == "__main__":
    main()
