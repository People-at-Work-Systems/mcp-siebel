"""Generate ``harness/deploy/keycloak/customer-partial-import.example.json``
from ``realm-example.json``.

The partial-import file for a customer's IT (PLAN.md section 7.3) carries the
same object definitions (K1–K9) minus everything a customer realm must not get
from us: users, the test-only ``eval-direct`` client, secrets (never in either
file) — with placeholder hostnames instead of the local ones. Generating it
from the example realm keeps the two files consistent by construction; the
consistency test (``tests/test_keycloak_files.py``) fails when the shipped
file is out of sync.

Run from ``harness/backend``:

    uv run python dev/generate_partial_import.py
"""

from __future__ import annotations

import json
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]  # harness/
_SOURCE = _REPO / "deploy" / "keycloak" / "realm-example.json"
_TARGET = _REPO / "deploy" / "keycloak" / "customer-partial-import.example.json"

# Local stack hostname → placeholder in the customer file. The customer's IT
# replaces the placeholders with their real hostnames before importing.
_HOSTNAME_PLACEHOLDERS = {
    "chat.localhost": "chat.<domain>",
    "auth.localhost": "auth.<domain>",
    "mcp.localhost": "mcp.<domain>",
}

# Clients that exist only in the example realm, never in a customer's.
_EXAMPLE_ONLY_CLIENTS = frozenset({"eval-direct"})


def _replace_hostnames(value: object) -> object:
    if isinstance(value, str):
        for local, placeholder in _HOSTNAME_PLACEHOLDERS.items():
            value = value.replace(local, placeholder)
        return value
    if isinstance(value, list):
        return [_replace_hostnames(item) for item in value]
    if isinstance(value, dict):
        return {key: _replace_hostnames(item) for key, item in value.items()}
    return value


def build_partial_import() -> dict:
    """The customer partial-import file: the example realm minus users and
    test-only clients, with placeholder hostnames."""
    realm = json.loads(_SOURCE.read_text(encoding="utf-8"))
    realm.pop("users", None)
    realm["clients"] = [
        client for client in realm.get("clients", []) if client.get("clientId") not in _EXAMPLE_ONLY_CLIENTS
    ]
    # Realm roles (K9) stay — a customer maps them to their directory groups.
    return _replace_hostnames(realm)


def main() -> None:
    _TARGET.write_text(json.dumps(build_partial_import(), indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print(f"wrote {_TARGET}")


if __name__ == "__main__":
    main()
