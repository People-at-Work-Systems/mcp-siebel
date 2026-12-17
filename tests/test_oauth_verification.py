"""EdgeTokenVerifier — the full inbound rejection matrix (WP7 Eingangsprüfung).

Every check from the deployment contract is covered with locally minted RSA
tokens against a local JWKS: valid principals pass; wrong issuer, wrong
audience, missing scope, expiry, future nbf, ID tokens, unknown kid, alg
none/HS256, missing sub and the server's own client-credentials token are all
rejected. The verifier never raises on a bad token — rejection is ``None``.
"""

from __future__ import annotations

import time

import jwt
import pytest

from mcp_siebel.auth_config import (
    AuthConfig,
)
from mcp_siebel.oauth import EdgeTokenVerifier

from .fakes.idp import TEST_CLIENT_ID, TEST_ISSUER, TEST_MCP_AUDIENCE, jwks_for, make_keypair, mint_token

# One RSA keypair per module (generation is the slow part).
pytestmark = pytest.mark.asyncio


@pytest.fixture(scope="module")
def key():
    return make_keypair()


def _verifier(keypair, monkeypatch: pytest.MonkeyPatch, **inbound_overrides) -> EdgeTokenVerifier:
    config = AuthConfig.model_validate(
        {
            "version": 1,
            "environment": "dev",
            "mode": "oauth2",
            "oauth2": {
                "issuer": TEST_ISSUER,
                "inbound": {
                    "token_header": "Authorization",
                    "audience": TEST_MCP_AUDIENCE,
                    "required_scopes": ["mcp:siebel"],
                    **inbound_overrides,
                },
                "downstream": {
                    "strategy": "token_exchange",
                    "client_id": TEST_CLIENT_ID,
                    "client_secret_env": "TEST_SECRET",
                    "audience": "siebel-rest",
                },
                "identity": {"login_claim": "preferred_username"},
            },
        }
    )
    verifier = EdgeTokenVerifier(config.oauth2)  # type: ignore[arg-type]

    async def fake_fetch_jwks(*, force: bool = False):
        return jwks_for(keypair)

    monkeypatch.setattr(verifier, "_fetch_jwks", fake_fetch_jwks)
    return verifier


async def test_valid_personal_token_passes(key, monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(key, monkeypatch)
    token = mint_token(key)
    access = await verifier.verify_token(token)
    assert access is not None
    assert access.subject == "user-a-sub"
    assert access.client_id == "edge-client"
    assert "mcp:siebel" in access.scopes
    assert access.resource == TEST_MCP_AUDIENCE
    assert access.claims is not None
    assert access.claims["iss"] == TEST_ISSUER
    assert access.expires_at is not None and access.expires_at > int(time.time())


async def test_second_principal_also_passes(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two ordinary personal principals are both accepted (WP7: two valid
    principals zugelassen)."""
    verifier = _verifier(key, monkeypatch)
    for subject in ("user-a-sub", "user-b-sub"):
        access = await verifier.verify_token(mint_token(key, subject=subject))
        assert access is not None and access.subject == subject


@pytest.mark.parametrize(
    "kwargs",
    [
        # wrong issuer
        {"issuer": "https://evil.example/realms/other"},
        # wrong audience (another resource's token)
        {"audience": "https://other.example/api"},
        # expired
        {"expires_in": -100},
        # nbf in the future
        {"not_before": int(time.time()) + 3600},
        # ID token (typ != Bearer)
        {"typ": "ID"},
        # missing sub
        {"extra_claims": {"sub": ""}},
    ],
)
async def test_rejected_claims(key, monkeypatch: pytest.MonkeyPatch, kwargs: dict) -> None:
    verifier = _verifier(key, monkeypatch)
    assert await verifier.verify_token(mint_token(key, **kwargs)) is None


async def test_rejected_missing_scope(key, monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(key, monkeypatch)
    assert await verifier.verify_token(mint_token(key, scopes=["something-else"])) is None


async def test_rejected_no_scopes_required_means_any_scope(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """With an empty required_scopes list (a deployment's choice) a scoped token
    passes; the audience still gates it."""
    verifier = _verifier(key, monkeypatch, required_scopes=[])
    assert await verifier.verify_token(mint_token(key, scopes=["x"])) is not None


async def test_rejected_unknown_kid(key, monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(key, monkeypatch)
    other_key = make_keypair()
    # Token signed by a different key, presented with an unknown kid. The first
    # unknown-kid reload fetches the (same) JWKS again and still misses.
    token = mint_token(other_key, kid="unknown-kid")
    assert await verifier.verify_token(token) is None


async def test_rejected_wrong_signature_same_kid(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """A key rotation attack: another key's signature under a known kid —
    signature verification rejects it."""
    verifier = _verifier(key, monkeypatch)
    other_key = make_keypair()
    token = mint_token(other_key, kid="test-kid-1")
    assert await verifier.verify_token(token) is None


async def test_rejected_symmetric_algorithm(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """HS256 (a symmetric confusion attack — signing with the public JWKS key
    material) and alg=none are both rejected."""
    verifier = _verifier(key, monkeypatch)
    token = mint_token(key, algorithm="HS256", signing_key="hmac-secret-string")
    assert await verifier.verify_token(token) is None
    now = int(time.time())
    none_token = jwt.encode(
        {
            "iss": TEST_ISSUER,
            "sub": "x",
            "aud": TEST_MCP_AUDIENCE,
            "exp": now + 300,
            "typ": "Bearer",
            "scope": "mcp:siebel",
        },
        key="",
        algorithm="none",
        headers={"kid": "test-kid-1"},
    )
    assert await verifier.verify_token(none_token) is None


async def test_rejected_own_client_credentials_token(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """The back-channel client-credentials token of the server's own
    confidential client never opens a human session (test N4)."""
    verifier = _verifier(key, monkeypatch)
    token = mint_token(key, azp=TEST_CLIENT_ID)
    assert await verifier.verify_token(token) is None


async def test_jwks_reload_on_rotation(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """A rotated key shows up: after the JWKS starts serving a new kid, the
    same verifier accepts the new key's token."""
    verifier = _verifier(key, monkeypatch)

    async def fake_fetch_jwks(*, force: bool = False):
        return jwks_for(key)

    monkeypatch.setattr(verifier, "_fetch_jwks", fake_fetch_jwks)
    new_key = make_keypair()

    async def rotated_fetch(*, force: bool = False):
        return jwks_for(new_key, kid="rotated-kid")

    assert await verifier.verify_token(mint_token(new_key, kid="rotated-kid")) is None  # before
    # Unknown kid forces exactly one rate-limited reload; make it serve the new key.
    monkeypatch.setattr(verifier, "_fetch_jwks", rotated_fetch)
    verifier._kid_reload_at = 0.0  # reset the reload rate limit for the test
    assert await verifier.verify_token(mint_token(new_key, kid="rotated-kid")) is not None  # after


async def test_malformed_token_rejected(key, monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(key, monkeypatch)
    assert await verifier.verify_token("not-a-jwt") is None
    assert await verifier.verify_token("") is None


async def test_clock_skew_allows_recent_expiry(key, monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(key, monkeypatch, clock_skew_seconds=30)
    assert await verifier.verify_token(mint_token(key, expires_in=-10)) is not None
