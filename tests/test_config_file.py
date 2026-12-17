"""The consolidated JSON configuration file (SIEBEL_CONFIG / --config).

Precedence: CLI flag (via env) > env var > .env > JSON file > default. Unknown
keys, secrets and bad values fail with the file and key named. The ``auth``
section of the file is consumed by ``auth_config.load_auth_config`` (see
``test_auth_config.py``); it is accepted here but is not an ``AppSettings``
field.
"""

from __future__ import annotations

import json
import sys

import pytest

from mcp_siebel.config import ConfigFileError, load_settings


def _write(tmp_path, data) -> str:
    path = tmp_path / "server-config.json"
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")
    return str(path)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in (
        "SIEBEL_CONFIG",
        "SIEBEL_HTTP_HOST",
        "SIEBEL_HTTP_PORT",
        "SIEBEL_BASE_URL",
        "SIEBEL_WEEK_START",
        "SIEBEL_SSO_DEV_USER",
    ):
        monkeypatch.delenv(name, raising=False)


def test_no_file_keeps_defaults() -> None:
    s = load_settings()
    assert (s.http_host, s.http_port) == ("0.0.0.0", 8201)


def test_file_values_are_used(tmp_path, monkeypatch) -> None:
    path = _write(
        tmp_path,
        {
            "_comment": "keys starting with _ are ignored",
            "http_host": "127.0.0.1",
            "http_port": 8299,
            "base_url": "https://siebel.example/siebel/v1.0",
            "repository_workspace": "dev",
            "week_start": "sunday",
        },
    )
    monkeypatch.setenv("SIEBEL_CONFIG", path)
    s = load_settings()
    assert (s.http_host, s.http_port) == ("127.0.0.1", 8299)
    assert s.base_url == "https://siebel.example/siebel/v1.0"
    assert (s.repository_workspace, s.week_start) == ("dev", "sunday")


def test_auth_section_is_accepted_and_sso_dev_user_loads(tmp_path, monkeypatch) -> None:
    """The ``auth`` section is part of the file but not an ``AppSettings`` key:
    it must not fail the flat-key check, and the flat ``sso_dev_user`` key
    reaches the settings."""
    path = _write(
        tmp_path,
        {
            "sso_dev_user": "FILEDEV",
            "auth": {
                "version": 1,
                "environment": "dev",
                "mode": "sso_header",
                "sso_header": {"header_name": "SBL_USER"},
            },
        },
    )
    monkeypatch.setenv("SIEBEL_CONFIG", path)
    s = load_settings()
    assert s.sso_dev_user == "FILEDEV"


def test_sso_dev_user_env_beats_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SIEBEL_CONFIG", _write(tmp_path, {"sso_dev_user": "FILEDEV"}))
    monkeypatch.setenv("SIEBEL_SSO_DEV_USER", "ENVDEV")
    assert load_settings().sso_dev_user == "ENVDEV"


def test_env_beats_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SIEBEL_CONFIG", _write(tmp_path, {"http_port": 8299}))
    monkeypatch.setenv("SIEBEL_HTTP_PORT", "8300")
    assert load_settings().http_port == 8300


def test_cli_beats_env_and_file(tmp_path, monkeypatch) -> None:
    import mcp_siebel._http_entry as entry

    seen = {}

    def fake_run(app, host, port):  # noqa: ANN001
        seen.update(host=host, port=port)

    path = _write(tmp_path, {"http_host": "127.0.0.1", "http_port": 8299, "sso_dev_user": "CLIDEV"})
    monkeypatch.setenv("SIEBEL_HTTP_PORT", "8300")
    monkeypatch.setattr(sys, "argv", ["mcp-siebel-http", "--config", path, "--port", "8301"])
    monkeypatch.setattr("uvicorn.run", fake_run)
    entry.main()
    assert seen == {"host": "127.0.0.1", "port": 8301}


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        ({"htp_port": 1}, "unknown key 'htp_port'"),
        ({"api_token": "x"}, "'api_token' is a secret"),
        ({"brave_search_api_key": "x"}, "'brave_search_api_key' is a secret"),
        ({"http_port": 70000}, "http_port"),
        ({"http_port": 0}, "http_port"),
        ({"week_start": "tuesday"}, "week_start"),
        ("[1, 2]", "must be a JSON object"),
        ("{not json", "invalid JSON"),
    ],
)
def test_bad_file_fails_with_file_and_key(tmp_path, monkeypatch, data, fragment) -> None:
    path = _write(tmp_path, data)
    monkeypatch.setenv("SIEBEL_CONFIG", path)
    with pytest.raises(ConfigFileError) as exc:
        load_settings()
    assert path in str(exc.value)
    assert fragment in str(exc.value)


def test_missing_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SIEBEL_CONFIG", str(tmp_path / "nope.json"))
    with pytest.raises(ConfigFileError, match="not readable"):
        load_settings()


def test_dev_example_file_loads(monkeypatch) -> None:
    """The shipped dev example validates as a whole file: flat settings load
    and the auth section passes the auth startup rules."""
    from pathlib import Path

    from mcp_siebel.auth_config import load_auth_config

    example = Path(__file__).resolve().parents[1] / "config.dev.example.json"
    monkeypatch.setenv("SIEBEL_CONFIG", str(example))
    settings = load_settings()
    assert settings.sso_dev_user == "DEVUSER"
    runtime = load_auth_config(settings, transport="http")
    assert (runtime.mode, runtime.environment) == ("sso_header", "dev")


def test_prod_example_file_loads(monkeypatch) -> None:
    """The shipped prod example validates as a whole file (the client secret
    comes from the environment, as the file only names the variable)."""
    from pathlib import Path

    from mcp_siebel.auth_config import load_auth_config

    monkeypatch.delenv("SIEBEL_SSO_DEV_USER", raising=False)
    monkeypatch.setenv("SIEBEL_OAUTH_CLIENT_SECRET", "example-not-a-real-secret")
    example = Path(__file__).resolve().parents[1] / "config.prod.example.json"
    monkeypatch.setenv("SIEBEL_CONFIG", str(example))
    settings = load_settings()
    assert (settings.http_host, settings.http_port) == ("127.0.0.1", 8201)
    runtime = load_auth_config(settings, transport="http")
    assert (runtime.mode, runtime.environment) == ("oauth2", "prod")
