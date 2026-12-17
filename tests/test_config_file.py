"""JSON server config file (CR-1): SIEBEL_CONFIG / --config.

Precedence: CLI flag (via env) > env var > JSON file > default. Unknown keys,
secrets and bad values fail with the file and key named.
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
    for name in ("SIEBEL_CONFIG", "SIEBEL_HTTP_HOST", "SIEBEL_HTTP_PORT", "SIEBEL_BASE_URL", "SIEBEL_WEEK_START"):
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


def test_env_beats_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SIEBEL_CONFIG", _write(tmp_path, {"http_port": 8299}))
    monkeypatch.setenv("SIEBEL_HTTP_PORT", "8300")
    assert load_settings().http_port == 8300


def test_cli_beats_env_and_file(tmp_path, monkeypatch) -> None:
    import mcp_siebel._http_entry as entry

    seen = {}

    def fake_run(app, host, port):  # noqa: ANN001
        seen.update(host=host, port=port)

    path = _write(tmp_path, {"http_host": "127.0.0.1", "http_port": 8299})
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


def test_example_file_loads(monkeypatch) -> None:
    """The shipped example is valid and covers every non-secret setting."""
    from pathlib import Path

    from mcp_siebel.config import _SECRET_SETTINGS, AppSettings

    example = Path(__file__).resolve().parents[1] / "server-config.example.json"
    monkeypatch.setenv("SIEBEL_CONFIG", str(example))
    load_settings()
    keys = {k for k in json.loads(example.read_text(encoding="utf-8")) if not k.startswith(("_", "$"))}
    assert keys == set(AppSettings.model_fields) - _SECRET_SETTINGS
