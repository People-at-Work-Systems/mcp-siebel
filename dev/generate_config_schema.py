"""Generate ``src/mcp_siebel/specs/config.schema.json`` from the models.

The JSON Schema of the consolidated configuration file is an authoring aid
(editors validate and autocomplete a ``SIEBEL_CONFIG`` file with it); the
loader's runtime validation stays the source of truth. It is built from the
two pydantic models — ``AppSettings`` (the flat keys, secrets excluded: they
belong in environment variables) and ``AuthConfig`` (the ``auth`` section).

Run from the repository root:

    uv run python dev/generate_config_schema.py

The consistency test (``tests/test_config_schema.py``) rebuilds the schema
with the same builder and fails when the shipped file is out of sync.

This is a dev aid — never shipped in the wheel (see CLAUDE.md: placeholders
and test helpers live under ``tests/`` and ``dev/``).
"""

from __future__ import annotations

import json
from pathlib import Path

from mcp_siebel.auth_config import AuthConfig
from mcp_siebel.config import _SECRET_SETTINGS, AppSettings

_TARGET = Path("src/mcp_siebel/specs/config.schema.json")


def _property_key(field_name: str, field: object, properties: dict) -> str:
    """The key ``model_json_schema()`` used for a field: the field name, or its
    (first) alias for aliased fields. The loader accepts the FIELD name in the
    file, so the schema is rekeyed to field names."""
    from pydantic import AliasChoices

    candidates: list[str] = [field_name]
    alias = getattr(field, "validation_alias", None) or getattr(field, "alias", None)
    if isinstance(alias, AliasChoices):
        candidates = list(alias.choices) + candidates
    elif alias:
        candidates = [str(alias), field_name]
    for key in candidates:
        if key in properties:
            return key
    return field_name


def build_config_schema() -> dict:
    """The JSON Schema of the consolidated configuration file, built from the
    pydantic models: every non-secret ``AppSettings`` field as a flat key
    (keyed by field name, which is what the loader reads), plus the ``auth``
    section from ``AuthConfig``. Keys starting with ``_`` or ``$`` are
    comments (any value, ignored by the loader)."""
    app = AppSettings.model_json_schema()
    app_props = app.get("properties", {})
    flat = {
        name: app_props[_property_key(name, field, app_props)]
        for name, field in AppSettings.model_fields.items()
        if name not in _SECRET_SETTINGS
    }
    auth = AuthConfig.model_json_schema()
    auth_defs = auth.pop("$defs", {})
    schema: dict = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://mcp-siebel.dev/schemas/config.schema.json",
        "title": "mcp-siebel configuration",
        "description": (
            "The consolidated configuration file (SIEBEL_CONFIG / --config). Flat keys are "
            "AppSettings field names; the auth section selects the Siebel-side auth mode. "
            "Secrets never live in this file (api_token, brave_search_api_key and the OAuth "
            "client secret come from environment variables; the file names the variable). "
            "Keys starting with _ or $ are comments. Read once at startup, never hot-reloaded."
        ),
        "type": "object",
        "properties": {**flat, "auth": auth},
        "patternProperties": {"^[_$]": {"description": "Comment key — ignored by the loader."}},
        "additionalProperties": False,
    }
    defs = {**app.get("$defs", {}), **auth_defs}
    if defs:
        schema["$defs"] = defs
    return schema


def main() -> None:
    schema = build_config_schema()
    _TARGET.write_text(json.dumps(schema, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print(f"wrote {_TARGET}")


if __name__ == "__main__":
    main()
