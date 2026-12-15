"""WP1 — the auth config file: model, JSON schema, and fail-closed startup rules.

Covers the WP1 DoD:

* one test per startup rule from the deployment contract (prod+sso_header,
  non-HTTPS issuer/base URL, TLS verification off, demo mode, stdio+oauth2,
  missing secret env; plus the two warnings);
* examples A (dev/sso_header) and B (prod/oauth2 behind the edge) validate
  against the model and the shipped JSON schema;
* the shipped schema stays in sync with the pydantic model;
* secrets never appear in a repr, log, or validation error (synthetic marker).
"""

from __future__ import annotations

import json
import logging
from importlib.resources import files

import pytest
from pydantic import SecretStr

from mcp_siebel.auth_config import AuthConfig, AuthConfigError, load_auth_config
from mcp_siebel.config import AppSettings

SECRET_MARKER = "S3cret-Do-Not-Print-0001"

EXAMPLE_A: dict = {
    "version": 1,
    "environment": "dev",
    "mode": "sso_header",
    "sso_header": {"header_name": "SBL_USER", "user_source": "authenticate_tool"},
}

EXAMPLE_B: dict = {
    "version": 1,
    "environment": "prod",
    "mode": "oauth2",
    "oauth2": {
        "issuer": "https://idp.example.com/realms/example",
        "inbound": {
            "token_header": "Authorization",
            "audience": "https://mcp.example.com/mcp",
            "required_scopes": ["mcp:siebel"],
            "clock_skew_seconds": 30,
            "jwks_cache_seconds": 300,
            "publish_resource_metadata": True,
        },
        "downstream": {
            "strategy": "token_exchange",
            "client_id": "mcp-siebel",
            "client_secret_env": "SIEBEL_OAUTH_CLIENT_SECRET",
            "audience": "siebel-rest",
        },
        "identity": {"login_claim": "preferred_username"},
    },
}


def _settings(**overrides: object) -> AppSettings:
    """An https, non-demo baseline; per-test fields are overridden explicitly."""
    base: dict = {
        "base_url": "https://siebel.example.com/siebel/v1.0",
        "verify_tls": True,
        "demo_enabled": False,
        "api_token": "",
    }
    base.update(overrides)
    return AppSettings(_env_file=None, **base)  # type: ignore[arg-type]


def _write_config(tmp_path, payload: dict) -> str:
    path = tmp_path / "auth_config.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


# --------------------------------------------------------------------------- #
# Model + schema
# --------------------------------------------------------------------------- #


def test_example_a_validates() -> None:
    config = AuthConfig.model_validate(EXAMPLE_A)
    assert config.mode == "sso_header"
    assert config.environment == "dev"
    assert config.sso_header is not None
    assert config.sso_header.user_source == "authenticate_tool"


def test_example_b_validates() -> None:
    config = AuthConfig.model_validate(EXAMPLE_B)
    assert config.mode == "oauth2"
    oauth2 = config.oauth2
    assert oauth2 is not None
    assert oauth2.inbound.audience == "https://mcp.example.com/mcp"
    assert oauth2.downstream.strategy == "token_exchange"
    assert oauth2.jwks_url == "https://idp.example.com/realms/example/protocol/openid-connect/certs"
    assert oauth2.token_endpoint == "https://idp.example.com/realms/example/protocol/openid-connect/token"


def test_shipped_schema_matches_model() -> None:
    """The bundled auth_config.schema.json is the model's JSON schema, verbatim
    — regenerate it (see docs/auth-config.md) whenever the model changes."""
    shipped = json.loads(files("mcp_siebel").joinpath("specs", "auth_config.schema.json").read_text(encoding="utf-8"))
    assert shipped == AuthConfig.model_json_schema()


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #


def test_no_file_keeps_022_behaviour(
    tmp_path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SIEBEL_AUTH_CONFIG", raising=False)
    settings = _settings(auth_config_path="")
    with caplog.at_level(logging.WARNING, logger="mcp-siebel"):
        runtime = load_auth_config(settings, transport="http")
    assert runtime.mode == "sso_header"
    assert runtime.environment == "dev"
    assert any("SIEBEL_AUTH_CONFIG" in rec.message for rec in caplog.records)


def test_unknown_field_is_an_error(tmp_path) -> None:
    path = _write_config(tmp_path, {**EXAMPLE_A, "totally_unknown": 1})
    with pytest.raises(AuthConfigError) as excinfo:
        load_auth_config(_settings(auth_config_path=path), transport="http")
    assert "totally_unknown" in str(excinfo.value)


def test_missing_mode_block_is_an_error(tmp_path) -> None:
    path = _write_config(tmp_path, {"version": 1, "environment": "dev", "mode": "oauth2"})
    with pytest.raises(AuthConfigError) as excinfo:
        load_auth_config(_settings(auth_config_path=path), transport="http")
    assert "oauth2" in str(excinfo.value)


# --------------------------------------------------------------------------- #
# Startup rules (one test per rule)
# --------------------------------------------------------------------------- #


def test_prod_with_sso_header_refuses_to_start(tmp_path) -> None:
    path = _write_config(tmp_path, {**EXAMPLE_A, "environment": "prod"})
    with pytest.raises(AuthConfigError, match="prod"):
        load_auth_config(_settings(auth_config_path=path), transport="http")


def test_oauth2_with_http_issuer_refuses_to_start(tmp_path) -> None:
    payload = json.loads(json.dumps(EXAMPLE_B))
    payload["oauth2"]["issuer"] = "http://idp.example.com/realms/example"
    path = _write_config(tmp_path, payload)
    with pytest.raises(AuthConfigError, match="https"):
        load_auth_config(_settings(auth_config_path=path), transport="http")


def test_oauth2_with_http_siebel_base_url_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    path = _write_config(tmp_path, EXAMPLE_B)
    with pytest.raises(AuthConfigError, match="SIEBEL_BASE_URL"):
        load_auth_config(
            _settings(auth_config_path=path, base_url="http://siebel.example.com/siebel/v1.0"),
            transport="http",
        )


def test_oauth2_with_tls_verification_off_refuses_in_prod(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    path = _write_config(tmp_path, EXAMPLE_B)
    with pytest.raises(AuthConfigError, match="VERIFY_TLS"):
        load_auth_config(_settings(auth_config_path=path, verify_tls=False), transport="http")


def test_oauth2_with_tls_verification_off_warns_in_dev(
    tmp_path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    payload = {**EXAMPLE_B, "environment": "dev"}
    path = _write_config(tmp_path, payload)
    with caplog.at_level(logging.WARNING, logger="mcp-siebel"):
        runtime = load_auth_config(_settings(auth_config_path=path, verify_tls=False), transport="http")
    assert runtime.mode == "oauth2"
    assert any("VERIFY_TLS" in rec.message for rec in caplog.records)


def test_oauth2_with_demo_mode_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    payload = {**EXAMPLE_B, "environment": "dev"}
    path = _write_config(tmp_path, payload)
    with pytest.raises(AuthConfigError, match="DEMO"):
        load_auth_config(_settings(auth_config_path=path, demo_enabled=True), transport="http")


def test_oauth2_on_stdio_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    payload = {**EXAMPLE_B, "environment": "dev"}
    path = _write_config(tmp_path, payload)
    with pytest.raises(AuthConfigError, match="stdio"):
        load_auth_config(_settings(auth_config_path=path), transport="stdio")


def test_oauth2_with_api_token_set_warns(
    tmp_path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    path = _write_config(tmp_path, EXAMPLE_B)
    with caplog.at_level(logging.WARNING, logger="mcp-siebel"):
        runtime = load_auth_config(_settings(auth_config_path=path, api_token="some-shared-token"), transport="http")
    assert runtime.mode == "oauth2"
    assert any("MCP_API_TOKEN" in rec.message for rec in caplog.records)


def test_prod_with_forward_strategy_warns(
    tmp_path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    payload = json.loads(json.dumps(EXAMPLE_B))
    payload["oauth2"]["downstream"] = {
        "strategy": "forward",
        "audience": "siebel-rest",
    }
    path = _write_config(tmp_path, payload)
    with caplog.at_level(logging.WARNING, logger="mcp-siebel"):
        runtime = load_auth_config(_settings(auth_config_path=path), transport="http")
    assert runtime.mode == "oauth2"
    assert any("forward" in rec.message for rec in caplog.records)


# --------------------------------------------------------------------------- #
# Secrets
# --------------------------------------------------------------------------- #


def test_missing_secret_env_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIEBEL_OAUTH_CLIENT_SECRET", raising=False)
    path = _write_config(tmp_path, EXAMPLE_B)
    with pytest.raises(AuthConfigError) as excinfo:
        load_auth_config(_settings(auth_config_path=path), transport="http")
    assert "SIEBEL_OAUTH_CLIENT_SECRET" in str(excinfo.value)
    assert SECRET_MARKER not in str(excinfo.value)


def test_secret_resolved_and_never_printed(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    path = _write_config(tmp_path, EXAMPLE_B)
    runtime = load_auth_config(_settings(auth_config_path=path), transport="http")
    assert runtime.client_secret is not None
    assert isinstance(runtime.client_secret, SecretStr)
    # SecretStr repr is masked; nothing carries the marker.
    assert SECRET_MARKER not in repr(runtime)
    assert SECRET_MARKER not in repr(runtime.client_secret)


def test_validation_error_does_not_leak_secret_value(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    # A config whose downstream block is broken *and* whose secret is set: the
    # error must name the field path, never the rejected value.
    payload = json.loads(json.dumps(EXAMPLE_B))
    payload["oauth2"]["downstream"]["client_secret_env"] = 42  # wrong type, secret set in env
    path = _write_config(tmp_path, payload)
    with pytest.raises(AuthConfigError) as excinfo:
        load_auth_config(_settings(auth_config_path=path), transport="http")
    assert "client_secret_env" in str(excinfo.value)
    assert SECRET_MARKER not in str(excinfo.value)


def test_forward_strategy_needs_no_secret(tmp_path) -> None:
    payload = json.loads(json.dumps(EXAMPLE_B))
    payload["oauth2"]["downstream"] = {"strategy": "forward", "audience": "siebel-rest"}
    payload["environment"] = "dev"
    path = _write_config(tmp_path, payload)
    runtime = load_auth_config(_settings(auth_config_path=path), transport="http")
    assert runtime.client_secret is None
