"""Shared fixtures for the harness backend tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fake_idp import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeIdP
from fastapi.testclient import TestClient

from mcp_siebel_harness.app import create_app
from mcp_siebel_harness.config import HarnessSettings, OidcConfig, StorageConfig

BASE = "https://chat.test"


@pytest.fixture
def idp() -> FakeIdP:
    return FakeIdP()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> HarnessSettings:
    monkeypatch.setenv("HARNESS_OAUTH_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("HARNESS_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("HARNESS_CONFIG", raising=False)
    return HarnessSettings(
        public_base_url=BASE,
        oidc=OidcConfig(issuer=ISSUER, client_id=CLIENT_ID),
        storage=StorageConfig(sqlite_path=str(tmp_path / "harness.db")),
    )


@pytest.fixture
def client(settings: HarnessSettings, idp: FakeIdP) -> Iterator[TestClient]:
    app = create_app(settings, idp_transport=idp.transport())
    # https base URL: the session cookie is Secure, so the client's cookie jar
    # only sends it back over https.
    with TestClient(app, base_url=BASE, follow_redirects=False) as c:
        yield c


def sign_in(client: TestClient, idp: FakeIdP, next_path: str | None = None) -> object:
    """Walk the real redirects: /auth/login → the IdP → /auth/callback.
    Returns the callback response."""
    url = "/auth/login" + (f"?next={next_path}" if next_path else "")
    login = client.get(url)
    assert login.status_code == 302, login.text
    callback_url = idp.authorize(login.headers["location"])
    return client.get(callback_url)
