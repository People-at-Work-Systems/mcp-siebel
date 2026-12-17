"""The ``auth`` section of the consolidated configuration file (SIEBEL_CONFIG).

Covers:

* the model: the sso_header block carries only the header name (``user_source``
  / ``edge_header_name`` are gone — rejected as extra fields), examples A (dev)
  and B (prod/oauth2 behind the edge) validate;
* loading: the section is read from the consolidated file named by
  ``SIEBEL_CONFIG``; without a file the default is
  ``{"environment": "dev", "mode": "sso_header"}`` and the dev-user rule
  applies; errors name the file and the field path, never a value;
* one test per fail-closed startup rule (prod+sso_header, sso_header without
  ``sso_dev_user``, oauth2 with ``sso_dev_user``, non-HTTPS issuer/base URL,
  TLS verification off, demo mode, stdio+oauth2, missing secret env; plus the
  three warnings);
* secrets never appear in a repr, log, or validation error (synthetic marker).
"""

from __future__ import annotations

import json
import logging

import pytest
from pydantic import SecretStr, ValidationError

from mcp_siebel.auth_config import AuthConfig, AuthConfigError, load_auth_config
from mcp_siebel.config import AppSettings

SECRET_MARKER = "S3cret-Do-Not-Print-0001"

EXAMPLE_A: dict = {
    "version": 1,
    "environment": "dev",
    "mode": "sso_header",
    "sso_header": {"header_name": "SBL_USER"},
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


def _write_config(tmp_path, payload) -> str:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def _load(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
    auth: dict,
    transport: str = "http",
    flat: dict | None = None,
    **settings_overrides: object,
):
    """Write a consolidated config file with an ``auth`` section (plus optional
    flat settings), point SIEBEL_CONFIG at it, and load the auth runtime."""
    monkeypatch.setenv("SIEBEL_CONFIG", _write_config(tmp_path, {**(flat or {}), "auth": auth}))
    return load_auth_config(_settings(**settings_overrides), transport=transport)


@pytest.fixture(autouse=True)
def _no_dev_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test starts without a dev user; the tests that need one set it
    explicitly (sso_header mode requires it, oauth2 mode forbids it)."""
    monkeypatch.delenv("SIEBEL_SSO_DEV_USER", raising=False)


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #


def test_example_a_validates() -> None:
    config = AuthConfig.model_validate(EXAMPLE_A)
    assert config.mode == "sso_header"
    assert config.environment == "dev"
    assert config.sso_header is not None
    assert config.sso_header.header_name == "SBL_USER"


def test_example_b_validates() -> None:
    config = AuthConfig.model_validate(EXAMPLE_B)
    assert config.mode == "oauth2"
    oauth2 = config.oauth2
    assert oauth2 is not None
    assert oauth2.inbound.audience == "https://mcp.example.com/mcp"
    assert oauth2.downstream.strategy == "token_exchange"
    assert oauth2.jwks_url == "https://idp.example.com/realms/example/protocol/openid-connect/certs"
    assert oauth2.token_endpoint == "https://idp.example.com/realms/example/protocol/openid-connect/token"


@pytest.mark.parametrize("key", ["user_source", "edge_header_name"])
def test_removed_sso_header_fields_are_rejected(key: str) -> None:
    """``user_source`` and ``edge_header_name`` are gone from the model — a
    file still carrying them is an error, not a silent ignore."""
    payload = {**EXAMPLE_A, "sso_header": {**EXAMPLE_A["sso_header"], key: "anything"}}
    with pytest.raises(ValidationError, match=key):
        AuthConfig.model_validate(payload)


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #


def test_no_file_defaults_to_dev_sso_header(
    tmp_path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("SIEBEL_CONFIG", raising=False)
    monkeypatch.setenv("SIEBEL_SSO_DEV_USER", "DEVTEST")
    with caplog.at_level(logging.WARNING, logger="mcp-siebel"):
        runtime = load_auth_config(_settings(), transport="http")
    assert runtime.mode == "sso_header"
    assert runtime.environment == "dev"
    assert not caplog.records  # the default is a defined state, not a warning


def test_file_without_auth_section_defaults_like_no_file(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_CONFIG", _write_config(tmp_path, {"base_url": "https://s.example/siebel/v1.0"}))
    monkeypatch.setenv("SIEBEL_SSO_DEV_USER", "DEVTEST")
    runtime = load_auth_config(_settings(), transport="http")
    assert runtime.mode == "sso_header"
    assert runtime.environment == "dev"


def test_unknown_auth_field_is_an_error(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(AuthConfigError) as excinfo:
        _load(tmp_path, monkeypatch, {**EXAMPLE_A, "totally_unknown": 1})
    assert "totally_unknown" in str(excinfo.value)
    assert str(tmp_path / "config.json") in str(excinfo.value)


def test_missing_mode_block_is_an_error(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(AuthConfigError) as excinfo:
        _load(tmp_path, monkeypatch, {"version": 1, "environment": "dev", "mode": "oauth2"})
    assert "oauth2" in str(excinfo.value)


def test_unreadable_config_file_is_an_error(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp_siebel.config import ConfigFileError, load_settings

    monkeypatch.setenv("SIEBEL_CONFIG", str(tmp_path / "nope.json"))
    # Either load step may raise first (the flat settings are read before the
    # auth section); both name the file and refuse to start.
    with pytest.raises((ConfigFileError, AuthConfigError), match="not readable"):
        load_auth_config(load_settings(), transport="http")


def test_non_object_auth_section_is_an_error(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_CONFIG", _write_config(tmp_path, {"auth": [1, 2]}))
    with pytest.raises(AuthConfigError, match="object"):
        load_auth_config(_settings(), transport="http")


# --------------------------------------------------------------------------- #
# Startup rules (one test per rule)
# --------------------------------------------------------------------------- #


def test_sso_header_without_dev_user_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIEBEL_SSO_DEV_USER", raising=False)
    with pytest.raises(AuthConfigError, match="SIEBEL_SSO_DEV_USER"):
        _load(tmp_path, monkeypatch, EXAMPLE_A)


def test_sso_header_with_dev_user_from_env_starts(
    tmp_path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("SIEBEL_SSO_DEV_USER", "DEVUSER")
    with caplog.at_level(logging.WARNING, logger="mcp-siebel"):
        runtime = _load(tmp_path, monkeypatch, EXAMPLE_A)
    assert runtime.mode == "sso_header"
    assert not caplog.records


def test_sso_header_with_dev_user_from_file_starts(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIEBEL_SSO_DEV_USER", raising=False)
    runtime = _load(tmp_path, monkeypatch, EXAMPLE_A, flat={"sso_dev_user": "FILEDEV"})
    assert runtime.mode == "sso_header"


def test_oauth2_with_dev_user_set_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    monkeypatch.setenv("SIEBEL_SSO_DEV_USER", "DEVUSER")
    with pytest.raises(AuthConfigError, match="SIEBEL_SSO_DEV_USER"):
        _load(tmp_path, monkeypatch, EXAMPLE_B)


def test_prod_with_sso_header_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_SSO_DEV_USER", "DEVUSER")
    with pytest.raises(AuthConfigError, match="prod"):
        _load(tmp_path, monkeypatch, {**EXAMPLE_A, "environment": "prod"})


def test_oauth2_with_http_issuer_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    payload = json.loads(json.dumps(EXAMPLE_B))
    payload["oauth2"]["issuer"] = "http://idp.example.com/realms/example"
    with pytest.raises(AuthConfigError, match="https"):
        _load(tmp_path, monkeypatch, payload)


def test_oauth2_with_http_siebel_base_url_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    with pytest.raises(AuthConfigError, match="SIEBEL_BASE_URL"):
        _load(
            tmp_path,
            monkeypatch,
            EXAMPLE_B,
            base_url="http://siebel.example.com/siebel/v1.0",
        )


def test_oauth2_with_tls_verification_off_refuses_in_prod(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    with pytest.raises(AuthConfigError, match="VERIFY_TLS"):
        _load(tmp_path, monkeypatch, EXAMPLE_B, verify_tls=False)


def test_oauth2_with_tls_verification_off_warns_in_dev(
    tmp_path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    payload = {**EXAMPLE_B, "environment": "dev"}
    with caplog.at_level(logging.WARNING, logger="mcp-siebel"):
        runtime = _load(tmp_path, monkeypatch, payload, verify_tls=False)
    assert runtime.mode == "oauth2"
    assert any("VERIFY_TLS" in rec.message for rec in caplog.records)


def test_oauth2_with_demo_mode_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    payload = {**EXAMPLE_B, "environment": "dev"}
    with pytest.raises(AuthConfigError, match="DEMO"):
        _load(tmp_path, monkeypatch, payload, demo_enabled=True)


def test_oauth2_on_stdio_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    payload = {**EXAMPLE_B, "environment": "dev"}
    with pytest.raises(AuthConfigError, match="stdio"):
        _load(tmp_path, monkeypatch, payload, transport="stdio")


def test_oauth2_with_api_token_set_warns(
    tmp_path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    with caplog.at_level(logging.WARNING, logger="mcp-siebel"):
        runtime = _load(tmp_path, monkeypatch, EXAMPLE_B, api_token="some-shared-token")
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
    with caplog.at_level(logging.WARNING, logger="mcp-siebel"):
        runtime = _load(tmp_path, monkeypatch, payload)
    assert runtime.mode == "oauth2"
    assert any("forward" in rec.message for rec in caplog.records)


# --------------------------------------------------------------------------- #
# Secrets
# --------------------------------------------------------------------------- #


def test_missing_secret_env_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIEBEL_OAUTH_CLIENT_SECRET", raising=False)
    with pytest.raises(AuthConfigError) as excinfo:
        _load(tmp_path, monkeypatch, EXAMPLE_B)
    assert "SIEBEL_OAUTH_CLIENT_SECRET" in str(excinfo.value)
    assert SECRET_MARKER not in str(excinfo.value)


def test_secret_resolved_and_never_printed(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", SECRET_MARKER)
    runtime = _load(tmp_path, monkeypatch, EXAMPLE_B)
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
    with pytest.raises(AuthConfigError) as excinfo:
        _load(tmp_path, monkeypatch, payload)
    assert "client_secret_env" in str(excinfo.value)
    assert SECRET_MARKER not in str(excinfo.value)


def test_literal_client_secret_in_the_file_is_rejected(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The OAuth client secret never lives in the file — only the env-var NAME
    does (``client_secret_env``). A literal ``client_secret`` key is an error."""
    payload = json.loads(json.dumps(EXAMPLE_B))
    payload["oauth2"]["downstream"]["client_secret"] = SECRET_MARKER
    with pytest.raises(AuthConfigError) as excinfo:
        _load(tmp_path, monkeypatch, payload)
    assert "client_secret" in str(excinfo.value)
    assert SECRET_MARKER not in str(excinfo.value)


def test_forward_strategy_needs_no_secret(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIEBEL_OAUTH_CLIENT_SECRET", raising=False)
    payload = json.loads(json.dumps(EXAMPLE_B))
    payload["oauth2"]["downstream"] = {"strategy": "forward", "audience": "siebel-rest"}
    payload["environment"] = "dev"
    runtime = _load(tmp_path, monkeypatch, payload)
    assert runtime.client_secret is None
