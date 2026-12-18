"""The JSON harness configuration file (HARNESS_CONFIG) and env overrides.

Precedence: env var > .env > JSON file > default. Unknown top-level keys,
secret-looking keys and bad values fail with the file and key named. The
shipped example file must load, and the shipped JSON Schema must be in sync
with the model.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from mcp_siebel_harness.config import HarnessConfigError, load_settings

_REPO = Path(__file__).resolve().parents[2]  # harness/
_EXAMPLE = _REPO / "deploy" / "harness.config.example.json"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("HARNESS_CONFIG", "HARNESS_PUBLIC_BASE_URL", "HARNESS_LLM__MODEL", "HARNESS_UI__DEFAULT_LANGUAGE"):
        monkeypatch.delenv(name, raising=False)


def _write(tmp_path, data) -> str:
    path = tmp_path / "harness-config.json"
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")
    return str(path)


def test_no_file_keeps_defaults() -> None:
    s = load_settings()
    assert s.public_base_url == ""
    assert s.mcp.url == "https://mcp.localhost/mcp"
    assert s.llm.provider == "openai_compat"
    assert s.guardrails.limits.max_tool_rounds == 15


def test_file_values_are_used(tmp_path, monkeypatch) -> None:
    path = _write(
        tmp_path,
        {
            "_comment": "keys starting with _ are ignored",
            "public_base_url": "https://chat.localhost",
            "oidc": {"issuer": "https://auth.localhost/realms/siebel-example", "client_id": "harness"},
            "llm": {"model": "claude-sonnet-5-5", "temperature": 0.0},
        },
    )
    monkeypatch.setenv("HARNESS_CONFIG", path)
    s = load_settings()
    assert s.public_base_url == "https://chat.localhost"
    assert s.oidc.issuer == "https://auth.localhost/realms/siebel-example"
    assert (s.llm.model, s.llm.temperature) == ("claude-sonnet-5-5", 0.0)
    # Sections not in the file keep their defaults.
    assert s.guardrails.limits.max_tool_rounds == 15


def test_env_override_beats_file(tmp_path, monkeypatch) -> None:
    path = _write(tmp_path, {"llm": {"model": "from-file"}})
    monkeypatch.setenv("HARNESS_CONFIG", path)
    monkeypatch.setenv("HARNESS_LLM__MODEL", "from-env")
    s = load_settings()
    assert s.llm.model == "from-env"


def test_unknown_top_level_key_fails(tmp_path, monkeypatch) -> None:
    path = _write(tmp_path, {"unknown_section": {}})
    monkeypatch.setenv("HARNESS_CONFIG", path)
    with pytest.raises(HarnessConfigError, match="unknown key 'unknown_section'"):
        load_settings()


def test_unknown_key_in_section_fails(tmp_path, monkeypatch) -> None:
    path = _write(tmp_path, {"llm": {"not_a_key": 1}})
    monkeypatch.setenv("HARNESS_CONFIG", path)
    with pytest.raises(HarnessConfigError, match="llm.not_a_key"):
        load_settings()


def test_secret_in_file_fails(tmp_path, monkeypatch) -> None:
    path = _write(tmp_path, {"oidc": {"client_secret": "s3cret"}})
    monkeypatch.setenv("HARNESS_CONFIG", path)
    with pytest.raises(HarnessConfigError, match="oidc.client_secret"):
        load_settings()


def test_env_names_are_not_secrets(tmp_path, monkeypatch) -> None:
    """The *_env keys point at environment variables — they must load."""
    path = _write(tmp_path, {"oidc": {"client_secret_env": "MY_SECRET_NAME"}})
    monkeypatch.setenv("HARNESS_CONFIG", path)
    s = load_settings()
    assert s.oidc.client_secret_env == "MY_SECRET_NAME"


def test_invalid_file_is_named(tmp_path, monkeypatch) -> None:
    path = _write(tmp_path, "{ not json")
    monkeypatch.setenv("HARNESS_CONFIG", path)
    with pytest.raises(HarnessConfigError, match="invalid JSON"):
        load_settings()


def test_bad_value_names_the_file_and_path(tmp_path, monkeypatch) -> None:
    path = _write(tmp_path, {"guardrails": {"limits": {"max_tool_rounds": 0}}})
    monkeypatch.setenv("HARNESS_CONFIG", path)
    with pytest.raises(HarnessConfigError, match="guardrails.limits.max_tool_rounds"):
        load_settings()


def test_example_file_loads(monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_CONFIG", str(_EXAMPLE))
    s = load_settings()
    assert s.public_base_url == "https://chat.localhost"
    assert s.oidc.client_id == "harness"
    assert s.ui.default_language == "en"
    assert s.guardrails.roles["siebel-reader"].allow == ["read_only"]


def test_default_role_policy() -> None:
    s = load_settings()
    roles = s.guardrails.roles
    assert set(roles) == {"siebel-reader", "siebel-writer", "harness-admin"}
    assert roles["siebel-writer"].allow == ["read_only", "write"]


def _builder():
    source = Path(__file__).resolve().parents[1] / "dev" / "generate_config_schema.py"
    spec = importlib.util.spec_from_file_location("generate_harness_config_schema", source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build_config_schema


def test_shipped_config_schema_matches_model() -> None:
    shipped_path = _REPO / "backend" / "src" / "mcp_siebel_harness" / "config.schema.json"
    assert json.loads(shipped_path.read_text(encoding="utf-8")) == _builder()()


def test_serving_requires_the_llm_settings(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from mcp_siebel_harness.config import HarnessSettings, LlmConfig, OidcConfig, validate_for_serving

    monkeypatch.delenv("HARNESS_CONFIG", raising=False)
    base = {"public_base_url": "https://chat.test", "oidc": OidcConfig(issuer="https://idp.test", client_id="harness")}

    with pytest.raises(HarnessConfigError, match=r"llm\.model.*llm\.base_url"):
        validate_for_serving(HarnessSettings(**base))
    with pytest.raises(HarnessConfigError, match=r"llm\.base_url"):
        validate_for_serving(HarnessSettings(**base, llm=LlmConfig(model="m")))
    validate_for_serving(HarnessSettings(**base, llm=LlmConfig(model="m", base_url="https://llm.test/v1")))
    # Anthropic has a default endpoint: only the model is needed.
    validate_for_serving(HarnessSettings(**base, llm=LlmConfig(provider="anthropic", model="m")))
