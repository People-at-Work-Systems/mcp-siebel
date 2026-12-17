"""The shipped config.schema.json stays in sync with the pydantic models.

The schema is generated (``dev/generate_config_schema.py``); this test rebuilds
it with the same builder and compares it with the shipped file, so a model
change without a regeneration fails the suite.
"""

from __future__ import annotations

import importlib.util
import json
from importlib.resources import files
from pathlib import Path


def _builder():
    source = Path(__file__).resolve().parents[1] / "dev" / "generate_config_schema.py"
    spec = importlib.util.spec_from_file_location("generate_config_schema", source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build_config_schema


def test_shipped_config_schema_matches_models() -> None:
    shipped = json.loads(files("mcp_siebel").joinpath("specs", "config.schema.json").read_text(encoding="utf-8"))
    assert shipped == _builder()()


def test_schema_lists_no_secret_and_all_flat_settings() -> None:
    from mcp_siebel.config import _SECRET_SETTINGS, AppSettings

    shipped = json.loads(files("mcp_siebel").joinpath("specs", "config.schema.json").read_text(encoding="utf-8"))
    props = set(shipped["properties"])
    assert props == (set(AppSettings.model_fields) - _SECRET_SETTINGS) | {"auth"}
