"""A stand-in for Keycloak: the endpoints the BFF talks to, served through an
``httpx2.MockTransport``, with signing keys generated locally per test run.

It checks what a real IdP checks that matters to the BFF's contract: client
authentication on the token endpoint, the PKCE verifier against the challenge
from the authorization request, single-use authorization codes, and
refresh-token rotation. Knobs let a test break one thing at a time.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey

ISSUER = "https://idp.test/realms/test"
CLIENT_ID = "harness"
CLIENT_SECRET = "client-secret-for-tests"
REDIRECT_URI = "https://chat.test/auth/callback"

DEFAULT_USER = {
    "sub": "user-cable",
    "preferred_username": "cable",
    "siebel_user": "CABLE",
    "roles": ["siebel-reader"],
}


class FakeIdP:
    def __init__(self) -> None:
        self.key = RSAKey.generate_key(2048, parameters={"kid": "test-key", "use": "sig"})
        self.other_key = RSAKey.generate_key(2048, parameters={"kid": "test-key", "use": "sig"})
        self.user: dict[str, Any] = dict(DEFAULT_USER)
        self.access_ttl = 300
        self.discovery_issuer = ISSUER
        # knobs
        self.unreachable = False
        self.refuse_refresh = False
        self.id_token_nonce: str | None = None  # override the nonce put into the ID token
        self.id_token_signing_key: RSAKey | None = None
        self.id_token_audience: str | list[str] = CLIENT_ID
        self.id_token_ttl = 300
        self.access_token_sub: str | None = None
        self.refresh_delay = 0.0
        # state
        self.codes: dict[str, dict[str, Any]] = {}
        self.refresh_tokens: dict[str, str] = {}  # refresh token -> sub
        self.issued: list[str] = []  # every token string handed out
        self.calls: list[str] = []  # "<METHOD> <path>"
        self.refresh_calls = 0
        self.logout_calls: list[dict[str, str]] = []
        self._counter = 0

    # -- the transport ---------------------------------------------------------

    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self._handle)

    async def _handle(self, request: httpx2.Request) -> httpx2.Response:
        if self.unreachable:
            raise httpx2.ConnectError("idp unreachable", request=request)
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        base = "/realms/test"
        if path == f"{base}/.well-known/openid-configuration":
            return httpx2.Response(200, json=self._discovery())
        if path == f"{base}/protocol/openid-connect/certs":
            return httpx2.Response(200, json=KeySet([self.key]).as_dict(private=False))
        if path == f"{base}/protocol/openid-connect/token":
            return await self._token(request)
        if path == f"{base}/protocol/openid-connect/logout":
            self.logout_calls.append({k: v[0] for k, v in parse_qs(request.content.decode()).items()})
            return httpx2.Response(204)
        return httpx2.Response(404)

    def _discovery(self) -> dict[str, Any]:
        base = ISSUER + "/protocol/openid-connect"
        return {
            "issuer": self.discovery_issuer,
            "authorization_endpoint": f"{base}/auth",
            "token_endpoint": f"{base}/token",
            "jwks_uri": f"{base}/certs",
            "end_session_endpoint": f"{base}/logout",
        }

    # -- the browser side: what happens at the authorization endpoint -----------

    def authorize(self, authorization_url: str) -> str:
        """The user signs in at the IdP; returns the callback URL the browser
        would be redirected to."""
        parts = urlsplit(authorization_url)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        assert parts.path.endswith("/protocol/openid-connect/auth"), parts.path
        assert query["client_id"] == CLIENT_ID
        assert query["redirect_uri"] == REDIRECT_URI
        assert query["response_type"] == "code"
        assert query["code_challenge_method"] == "S256"
        self._counter += 1
        code = f"code-{self._counter}"
        self.codes[code] = {"nonce": query["nonce"], "challenge": query["code_challenge"], "user": dict(self.user)}
        return f"{REDIRECT_URI}?code={code}&state={query['state']}&iss={ISSUER}"

    # -- token endpoint ---------------------------------------------------------

    async def _token(self, request: httpx2.Request) -> httpx2.Response:
        auth = request.headers.get("authorization", "")
        expected = "Basic " + base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        if auth != expected:
            return httpx2.Response(401, json={"error": "invalid_client"})
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if form.get("grant_type") == "authorization_code":
            entry = self.codes.pop(form.get("code", ""), None)  # single use
            if entry is None:
                return httpx2.Response(400, json={"error": "invalid_grant"})
            verifier = form.get("code_verifier", "")
            digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if digest != entry["challenge"]:
                return httpx2.Response(400, json={"error": "invalid_grant", "error_description": "PKCE failed"})
            return httpx2.Response(200, json=self._token_response(entry["user"], entry["nonce"]))
        if form.get("grant_type") == "refresh_token":
            self.refresh_calls += 1
            if self.refresh_delay:
                await asyncio.sleep(self.refresh_delay)
            sub = self.refresh_tokens.pop(form.get("refresh_token", ""), None)  # rotation: single use
            if self.refuse_refresh or sub is None:
                return httpx2.Response(400, json={"error": "invalid_grant"})
            return httpx2.Response(200, json=self._token_response(self.user, nonce=None))
        return httpx2.Response(400, json={"error": "unsupported_grant_type"})

    def _token_response(self, user: dict[str, Any], nonce: str | None) -> dict[str, Any]:
        now = int(time.time())
        self._counter += 1
        access_claims = {
            "iss": ISSUER,
            "sub": self.access_token_sub or user["sub"],
            "aud": ["https://mcp.test/mcp", "mcp-siebel"],
            "exp": now + self.access_ttl,
            "iat": now,
            "preferred_username": user["preferred_username"],
            "siebel_user": user["siebel_user"],
            "realm_access": {"roles": user["roles"]},
            "jti": f"a-{self._counter}",
        }
        id_claims: dict[str, Any] = {
            "iss": ISSUER,
            "sub": user["sub"],
            "aud": self.id_token_audience,
            "exp": now + self.id_token_ttl,
            "iat": now,
            "preferred_username": user["preferred_username"],
            "jti": f"i-{self._counter}",
        }
        if nonce is not None:
            id_claims["nonce"] = self.id_token_nonce if self.id_token_nonce is not None else nonce
        header = {"alg": "RS256", "kid": "test-key"}
        access = jwt.encode(header, access_claims, self.key)
        id_token = jwt.encode(header, id_claims, self.id_token_signing_key or self.key)
        refresh = f"refresh-{self._counter}-{user['sub']}"
        self.refresh_tokens[refresh] = user["sub"]
        self.issued += [access, id_token, refresh]
        return {
            "access_token": access,
            "id_token": id_token,
            "refresh_token": refresh,
            "token_type": "Bearer",
            "expires_in": self.access_ttl,
            "scope": "openid profile mcp:siebel",
        }

    def token_fragments(self) -> list[str]:
        """Strings that must never appear in a log, response or database dump:
        every issued token plus its signature segment (what remains if
        something prints only part of it)."""
        out = list(self.issued)
        out += [t.split(".")[-1] for t in self.issued if t.count(".") == 2]
        return out


def decode_claims(token: str) -> dict[str, Any]:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
