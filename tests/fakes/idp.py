"""Test-only fake IdP primitives — local RSA keys, a JWKS document, token minting.

NEVER imported by ``src/mcp_siebel`` (pinned by the packaging-boundary test):
these are test helpers, and the server has no shortcuts for its own security
(no signature-check bypass, no built-in issuer, no test user).
"""

from __future__ import annotations

import time
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

TEST_ISSUER = "https://idp.test.example/realms/test"
TEST_MCP_AUDIENCE = "https://mcp.test.example/mcp"
TEST_SIEBEL_AUDIENCE = "siebel-rest"
TEST_CLIENT_ID = "mcp-siebel"


def make_keypair() -> rsa.RSAPrivateKey:
    """A fresh RSA-256 keypair (slow-ish; one per module, not per test)."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwks_for(key: rsa.RSAPrivateKey, kid: str = "test-kid-1") -> dict[str, Any]:
    from jwt.algorithms import RSAAlgorithm

    public_jwk = RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    public_jwk.update({"kid": kid, "alg": "RS256", "use": "sig"})
    return {"keys": [public_jwk]}


def mint_token(
    key: rsa.RSAPrivateKey,
    *,
    kid: str = "test-kid-1",
    subject: str = "user-a-sub",
    issuer: str = TEST_ISSUER,
    audience: Any = TEST_MCP_AUDIENCE,
    scopes: list[str] | None = None,
    typ: str = "Bearer",
    expires_in: int = 300,
    not_before: int | None = None,
    azp: str = "edge-client",
    extra_claims: dict[str, Any] | None = None,
    algorithm: str = "RS256",
    signing_key: Any = None,
) -> str:
    """Mint an access token the way the fake IdP would (default: a valid one).

    ``signing_key`` overrides what the token is signed with (a string secret for
    HS256 tests, a different key for rotation tests)."""
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": issuer,
        "sub": subject,
        "aud": audience,
        "exp": now + expires_in,
        "iat": now,
        "typ": typ,
        "azp": azp,
        "scope": " ".join(scopes or ["mcp:siebel"]),
        "preferred_username": "emp_test",
    }
    if not_before is not None:
        claims["nbf"] = not_before
    claims.update(extra_claims or {})
    signing = signing_key if signing_key is not None else key
    return jwt.encode(claims, signing, algorithm=algorithm, headers={"kid": kid})
