"""The Keycloak example files of the stack (PLAN.md sections 7.1, 7.3).

``realm-example.json`` is the imported example realm; the customer partial-
import file is generated from it (``dev/generate_partial_import.py``) — minus
users, minus the test-only ``eval-direct`` client, with placeholder hostnames
— and a test here fails when the shipped file is out of sync. Neither file
may contain a secret.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]  # harness/
_KEYCLOAK = _REPO / "deploy" / "keycloak"
_REALM_FILE = _KEYCLOAK / "realm-example.json"
_PARTIAL_FILE = _KEYCLOAK / "customer-partial-import.example.json"

# The example IDs of K1–K9 (PLAN.md section 7.1).
_K1_K9_CLIENTS = ["mcp-siebel", "siebel-rest", "siebel-introspect", "harness", "mcp-chatgpt", "mcp-desktop"]
_REALM_ROLES = ["siebel-reader", "siebel-writer", "harness-admin"]
_USERS = {
    "cable": ("CABLE", ["siebel-reader"]),
    "ccheng": ("CCHENG", ["siebel-reader", "siebel-writer"]),
    "mnash": ("MNASH", ["siebel-reader", "harness-admin"]),
}


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _clients(realm: dict) -> dict:
    return {client["clientId"]: client for client in realm["clients"]}


def _forbidden_keys(value: object) -> list[str]:
    """Every dict key in the structure that names a secret or a credential —
    secrets are set at setup time from .env, never carried in these files."""
    forbidden = ("secret", "clientSecret", "credentials")
    if isinstance(value, dict):
        found = [key for key in value if key in forbidden] + [
            f"{key}.{sub}" for key, item in value.items() for sub in _forbidden_keys(item)
        ]
        return found
    if isinstance(value, list):
        return [sub for item in value for sub in _forbidden_keys(item)]
    return []


def test_realm_has_the_k1_k9_clients() -> None:
    clients = _clients(_load(_REALM_FILE))
    for client_id in _K1_K9_CLIENTS:
        assert client_id in clients, f"K1-K9 client missing: {client_id}"
    assert "eval-direct" in clients, "the test-only eval-direct client belongs to the example realm"


def test_realm_k1_is_the_token_exchange_requester() -> None:
    k1 = _clients(_load(_REALM_FILE))["mcp-siebel"]
    assert k1["publicClient"] is False
    assert k1["attributes"]["standard.token.exchange.enabled"] == "true"
    assert k1["directAccessGrantsEnabled"] is False
    assert k1["serviceAccountsEnabled"] is False


def test_realm_k2_scope_has_both_audience_mappers() -> None:
    realm = _load(_REALM_FILE)
    scope = next(s for s in realm["clientScopes"] if s["name"] == "mcp:siebel")
    mappers = {m["name"]: m for m in scope["protocolMappers"]}
    assert "https://mcp.localhost/mcp" in mappers["audience-mcp-url"]["config"]["included.custom.audience"]
    assert mappers["audience-mcp-siebel-client"]["config"]["included.client.audience"] == "mcp-siebel"


def test_realm_users_roles_and_siebel_user_attribute() -> None:
    realm = _load(_REALM_FILE)
    assert set(_REALM_ROLES) <= {role["name"] for role in realm["roles"]["realm"]}
    users = {user["username"]: user for user in realm["users"]}
    assert set(users) == set(_USERS)
    for username, (siebel_user, roles) in _USERS.items():
        assert users[username]["attributes"]["siebel_user"] == [siebel_user]
        assert set(users[username]["realmRoles"]) == set(roles)
        assert "credentials" not in users[username], "passwords are set at setup time, never in the file"


def test_no_secrets_in_either_file() -> None:
    for path in (_REALM_FILE, _PARTIAL_FILE):
        forbidden = _forbidden_keys(_load(path))
        assert not forbidden, f"secret/credential keys in {path.name} (set at setup time instead): {forbidden}"


def _builder():
    source = Path(__file__).resolve().parents[1] / "dev" / "generate_partial_import.py"
    spec = importlib.util.spec_from_file_location("generate_partial_import", source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build_partial_import


def test_partial_import_is_in_sync() -> None:
    assert json.loads(_PARTIAL_FILE.read_text(encoding="utf-8")) == _builder()()


def test_partial_import_has_no_users_and_no_test_client() -> None:
    partial = _load(_PARTIAL_FILE)
    assert "users" not in partial
    clients = _clients(partial)
    assert set(clients) == set(_K1_K9_CLIENTS), "the customer file carries exactly K1-K9, no eval-direct"


def test_partial_import_uses_placeholder_hostnames() -> None:
    text = _PARTIAL_FILE.read_text(encoding="utf-8")
    assert ".localhost" not in text
    assert "https://mcp.<domain>/mcp" in text
