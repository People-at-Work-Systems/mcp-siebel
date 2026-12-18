"""The stack's IdP profiles (PLAN.md sections 7.4 and 9; WP7).

* ``example-idp`` carries the example Keycloak trio, ``customer-idp`` the
  one-shot discovery check — and nothing else belongs to either;
* every service that talks to the IdP waits for whichever of the two exists
  (``required: false`` lets compose ignore the one whose profile is off), and
  none depends on the example Keycloak unconditionally;
* the mcp-siebel config is a template: with no environment it renders to the
  example realm values, the environment overrides every IdP-related value,
  and a reference without a value or default is refused.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

_DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
_COMPOSE = yaml.safe_load((_DEPLOY / "compose.yaml").read_text(encoding="utf-8"))
_SERVICES = _COMPOSE["services"]
_TEMPLATE = _DEPLOY / "mcp-siebel" / "config.template.json"

_SPEC = importlib.util.spec_from_file_location("render_config", _DEPLOY / "mcp-siebel" / "render_config.py")
assert _SPEC and _SPEC.loader
render_config = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(render_config)

_IDP_CLIENTS = ["mcp-siebel", "siebel-mock", "harness"]


def test_profiles_hold_exactly_their_services() -> None:
    by_profile: dict[str, set[str]] = {}
    for name, service in _SERVICES.items():
        for profile in service.get("profiles", ["(always)"]):
            by_profile.setdefault(profile, set()).add(name)
    assert by_profile["example-idp"] == {"keycloak", "keycloak-db", "keycloak-setup"}
    assert by_profile["customer-idp"] == {"idp-check"}
    # Everything else starts in every run.
    assert by_profile["(always)"] == {"traefik", "mcp-siebel", "siebel-mock", "harness", "llm-mock"}


@pytest.mark.parametrize("name", _IDP_CLIENTS)
def test_idp_clients_wait_for_whichever_idp_exists(name: str) -> None:
    depends = _SERVICES[name]["depends_on"]
    assert depends["keycloak"] == {"condition": "service_healthy", "required": False}
    assert depends["idp-check"] == {"condition": "service_completed_successfully", "required": False}


def test_no_service_depends_on_the_example_keycloak_unconditionally() -> None:
    for name, service in _SERVICES.items():
        depends = service.get("depends_on") or {}
        for target in ("keycloak", "keycloak-db", "keycloak-setup"):
            if target in depends and "example-idp" not in service.get("profiles", []):
                assert depends[target].get("required") is False, f"{name} requires {target}"


def test_idp_values_come_from_the_environment_with_example_defaults() -> None:
    consumers = (
        ("harness", "HARNESS_OIDC__ISSUER"),
        ("siebel-mock", "INTROSPECTION_URL"),
        ("mcp-siebel", "IDP_ISSUER"),
    )
    for name, key in consumers:
        assert "${IDP_ISSUER:-https://auth.localhost/realms/siebel-example}" in _SERVICES[name]["environment"][key]
    # The check must not silently fall back to the example realm.
    assert _SERVICES["idp-check"]["environment"]["IDP_ISSUER"] == "${IDP_ISSUER:-}"


def test_template_renders_to_the_example_realm_without_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "IDP_ISSUER", "IDP_MCP_CLIENT_ID", "IDP_SIEBEL_AUDIENCE", "IDP_LOGIN_CLAIM",
        "MCP_AUDIENCE", "MCP_REQUIRED_SCOPE", "MCP_ENVIRONMENT", "SIEBEL_REST_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    rendered = render_config._render(json.loads(_TEMPLATE.read_text(encoding="utf-8")))
    oauth2 = rendered["auth"]["oauth2"]
    assert rendered["auth"]["environment"] == "dev"
    assert rendered["base_url"] == "https://siebel.localhost:8444/siebel/v1.0"
    assert oauth2["issuer"] == "https://auth.localhost/realms/siebel-example"
    assert oauth2["inbound"] == {
        "token_header": "Authorization",
        "audience": "https://mcp.localhost/mcp",
        "required_scopes": ["mcp:siebel"],
        "publish_resource_metadata": True,
    }
    assert oauth2["downstream"]["client_id"] == "mcp-siebel"
    assert oauth2["downstream"]["audience"] == "siebel-rest"
    assert oauth2["downstream"]["client_secret_env"] == "SIEBEL_OAUTH_CLIENT_SECRET"
    assert oauth2["identity"]["login_claim"] == "siebel_user"


def test_template_takes_a_customer_idp_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IDP_ISSUER", "https://login.customer.example/realms/corp")
    monkeypatch.setenv("IDP_MCP_CLIENT_ID", "prod-mcp-siebel")
    monkeypatch.setenv("IDP_SIEBEL_AUDIENCE", "prod-siebel-rest")
    monkeypatch.setenv("IDP_LOGIN_CLAIM", "siebel_login")
    monkeypatch.setenv("MCP_AUDIENCE", "https://mcp.customer.example/mcp")
    monkeypatch.setenv("MCP_REQUIRED_SCOPE", "mcp:corp")
    monkeypatch.setenv("MCP_ENVIRONMENT", "prod")
    monkeypatch.setenv("SIEBEL_REST_URL", "https://siebel.customer.example/siebel/v1.0")
    rendered = render_config._render(json.loads(_TEMPLATE.read_text(encoding="utf-8")))
    oauth2 = rendered["auth"]["oauth2"]
    assert rendered["auth"]["environment"] == "prod"
    assert rendered["base_url"] == "https://siebel.customer.example/siebel/v1.0"
    assert oauth2["issuer"] == "https://login.customer.example/realms/corp"
    assert oauth2["inbound"]["audience"] == "https://mcp.customer.example/mcp"
    assert oauth2["inbound"]["required_scopes"] == ["mcp:corp"]
    assert oauth2["downstream"]["client_id"] == "prod-mcp-siebel"
    assert oauth2["downstream"]["audience"] == "prod-siebel-rest"
    assert oauth2["identity"]["login_claim"] == "siebel_login"


def test_an_empty_value_falls_back_to_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    # compose passes `VAR: ${VAR:-}` — an unset .env key arrives as an empty string.
    monkeypatch.setenv("SIEBEL_REST_URL", "")
    rendered = render_config._render(json.loads(_TEMPLATE.read_text(encoding="utf-8")))
    assert rendered["base_url"].startswith("https://siebel.localhost:8444")


def test_a_reference_without_value_or_default_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOT_SET_ANYWHERE", raising=False)
    with pytest.raises(SystemExit, match="NOT_SET_ANYWHERE"):
        render_config._render({"x": "${NOT_SET_ANYWHERE}"})


def test_a_value_cannot_break_out_of_its_json_string(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IDP_ISSUER", 'https://x"}, "auth": {"mode": "sso_header')
    rendered = render_config._render(json.loads(_TEMPLATE.read_text(encoding="utf-8")))
    assert rendered["auth"]["mode"] == "oauth2"
    assert json.loads(json.dumps(rendered))["auth"]["oauth2"]["issuer"].startswith("https://x")
