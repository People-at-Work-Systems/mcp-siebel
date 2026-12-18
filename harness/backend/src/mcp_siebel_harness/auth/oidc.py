"""The OIDC client: everything the BFF says to, and checks about, the IdP.

Plain, widely used libraries do the protocol work — Authlib builds the
authorization URL (PKCE S256) and performs the code and refresh grants with
the confidential client's credentials; ``joserfc`` verifies JWT signatures
against the IdP's JWKS. Nothing here is hand-written cryptography.

Failure model (the IdP may be briefly unreachable): discovery and the JWKS are
fetched lazily and cached, never at startup, so the harness starts without the
IdP. A network failure or 5xx raises ``IdpUnavailableError`` (callers answer 503 and
keep the session); an OAuth error response (``invalid_grant`` …) raises
``IdpRejectedError`` (callers end the session); a token that fails verification
raises ``InvalidTokenError``.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import urlencode

import httpx2
from authlib.common.security import generate_token
from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.httpx_client import AsyncOAuth2Client
from joserfc import jwt
from joserfc.errors import InvalidKeyIdError, JoseError
from joserfc.jwk import KeySet

from ..config import OidcConfig

log = logging.getLogger("mcp_siebel_harness.auth")

# Asymmetric signature algorithms only. The key set comes from the IdP's JWKS,
# which holds public keys, so symmetric (HS*) and "none" tokens can never
# verify — the allowlist makes that explicit.
_ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"]
_METADATA_TTL = 3600
_JWKS_TTL = 3600
_JWKS_MIN_REFRESH_INTERVAL = 30  # seconds between forced refreshes (unknown kid)
_CLOCK_LEEWAY = 60  # seconds of clock skew tolerated on exp/iat


class IdpUnavailableError(RuntimeError):
    """The IdP could not be reached or answered with a server error."""


class IdpRejectedError(RuntimeError):
    """The IdP answered with an OAuth error (e.g. ``invalid_grant``)."""

    def __init__(self, error: str) -> None:
        super().__init__(error)
        self.error = error


class InvalidTokenError(ValueError):
    """A token failed verification (signature, issuer, audience, nonce, expiry)."""


def new_secret(nbytes: int = 32) -> str:
    """A URL-safe random string (state, nonce, session ids)."""
    return generate_token(nbytes)


class OidcClient:
    def __init__(
        self,
        config: OidcConfig,
        redirect_uri: str,
        client_secret: str,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._cfg = config
        self._redirect_uri = redirect_uri
        self._client_secret = client_secret
        # A custom transport exists for tests (a faked Keycloak); production
        # leaves it None and httpx2 uses the system trust store / SSL_CERT_FILE.
        self._transport = transport
        self._metadata: dict[str, Any] | None = None
        self._metadata_at = 0.0
        self._jwks: KeySet | None = None
        self._jwks_at = 0.0
        self._jwks_forced_at = 0.0

    # -- discovery and keys -------------------------------------------------

    def _http(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=self._transport, timeout=10.0)

    async def metadata(self) -> dict[str, Any]:
        if self._metadata is not None and time.monotonic() - self._metadata_at < _METADATA_TTL:
            return self._metadata
        url = self._cfg.issuer.rstrip("/") + "/.well-known/openid-configuration"
        try:
            async with self._http() as http:
                response = await http.get(url)
            response.raise_for_status()
            doc = response.json()
        except (httpx2.HTTPError, ValueError) as exc:
            log.warning("OIDC discovery failed (%s): %s", url, type(exc).__name__)
            raise IdpUnavailableError("OIDC discovery failed") from exc
        # The issuer in the document must be exactly the configured one
        # (RFC 8414 section 3.3) — otherwise a misconfigured or hostile
        # endpoint could pass off its keys as the IdP's.
        if doc.get("issuer") != self._cfg.issuer:
            raise IdpUnavailableError("OIDC discovery document names a different issuer than configured")
        for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            if not doc.get(key):
                raise IdpUnavailableError(f"OIDC discovery document lacks {key}")
        self._metadata, self._metadata_at = doc, time.monotonic()
        return doc

    async def _keys(self, force: bool = False) -> KeySet:
        now = time.monotonic()
        fresh = self._jwks is not None and now - self._jwks_at < _JWKS_TTL
        if fresh and not force:
            return self._jwks  # type: ignore[return-value]
        if force and self._jwks is not None and now - self._jwks_forced_at < _JWKS_MIN_REFRESH_INTERVAL:
            return self._jwks  # do not let a stream of unknown-kid tokens hammer the IdP
        meta = await self.metadata()
        try:
            async with self._http() as http:
                response = await http.get(meta["jwks_uri"])
            response.raise_for_status()
            keyset = KeySet.import_key_set(response.json())
        except (httpx2.HTTPError, ValueError) as exc:
            log.warning("JWKS fetch failed: %s", type(exc).__name__)
            raise IdpUnavailableError("JWKS fetch failed") from exc
        self._jwks, self._jwks_at = keyset, now
        if force:
            self._jwks_forced_at = now
        return keyset

    async def _verify(self, token: str, **claim_options: Any) -> dict[str, Any]:
        """Verify the signature (key chosen by ``kid`` from the IdP's JWKS; one
        forced JWKS refresh when the ``kid`` is unknown, for key rotation) and
        the claim options; return the claims."""
        keyset = await self._keys()
        try:
            try:
                decoded = jwt.decode(token, keyset, algorithms=_ALGORITHMS)
            except InvalidKeyIdError:
                decoded = jwt.decode(token, await self._keys(force=True), algorithms=_ALGORITHMS)
            registry = jwt.JWTClaimsRegistry(
                leeway=_CLOCK_LEEWAY,
                iss={"essential": True, "value": self._cfg.issuer},
                exp={"essential": True},
                **claim_options,
            )
            registry.validate(decoded.claims)
        except JoseError as exc:
            # The message names the failed check, never the token.
            raise InvalidTokenError(f"token verification failed: {exc.error}") from exc
        return dict(decoded.claims)

    # -- authorization code + PKCE -------------------------------------------

    def _oauth(self) -> AsyncOAuth2Client:
        return AsyncOAuth2Client(
            client_id=self._cfg.client_id,
            client_secret=self._client_secret,
            scope=" ".join(self._cfg.scopes),
            redirect_uri=self._redirect_uri,
            code_challenge_method="S256",
            token_endpoint_auth_method="client_secret_basic",
            transport=self._transport,
            timeout=10.0,
        )

    async def authorization_url(self, state: str, nonce: str, code_verifier: str) -> str:
        meta = await self.metadata()
        async with self._oauth() as client:
            url, _ = client.create_authorization_url(
                meta["authorization_endpoint"], state=state, nonce=nonce, code_verifier=code_verifier
            )
        return str(url)

    async def exchange_code(self, code: str, code_verifier: str) -> dict[str, Any]:
        meta = await self.metadata()
        return await self._token_request(
            lambda client: client.fetch_token(
                meta["token_endpoint"], code=code, code_verifier=code_verifier, grant_type="authorization_code"
            )
        )

    async def refresh(self, refresh_token: str) -> dict[str, Any]:
        meta = await self.metadata()
        return await self._token_request(
            lambda client: client.refresh_token(meta["token_endpoint"], refresh_token=refresh_token)
        )

    async def _token_request(self, call: Any) -> dict[str, Any]:
        try:
            async with self._oauth() as client:
                token = await call(client)
        except OAuthError as exc:
            # The IdP answered: a refused grant. Only the error code is kept
            # (never the description, which may echo request details).
            raise IdpRejectedError(exc.error or "invalid_grant") from exc
        except (httpx2.HTTPError, ValueError) as exc:
            log.warning("token endpoint call failed: %s", type(exc).__name__)
            raise IdpUnavailableError("token endpoint unavailable") from exc
        except Exception as exc:  # Authlib wraps non-JSON / 5xx responses in its own error types
            log.warning("token endpoint call failed: %s", type(exc).__name__)
            raise IdpUnavailableError("token endpoint returned an unusable response") from exc
        return dict(token)

    # -- token verification ----------------------------------------------------

    async def validate_id_token(self, id_token: str, nonce: str) -> dict[str, Any]:
        """Signature, ``iss``, ``aud`` (the harness's client id), ``nonce`` and
        expiry. With several audiences ``azp`` must be this client (OIDC Core
        section 3.1.3.7)."""
        claims = await self._verify(
            id_token,
            aud={"essential": True, "value": self._cfg.client_id},
            nonce={"essential": True, "value": nonce},
        )
        if not claims.get("sub"):
            raise InvalidTokenError("ID token has no subject")
        audiences = claims.get("aud")
        if isinstance(audiences, list) and len(audiences) > 1 and claims.get("azp") != self._cfg.client_id:
            raise InvalidTokenError("ID token has several audiences and a foreign authorized party")
        return claims

    async def access_token_claims(self, access_token: str) -> dict[str, Any]:
        """Verified claims of the (JWT) access token: signature, issuer, expiry.
        The audience is deliberately not checked — the access token is meant
        for mcp-siebel, the harness only reads the roles and the login from
        it."""
        return await self._verify(access_token)

    # -- logout ------------------------------------------------------------

    async def revoke_session(self, refresh_token: str) -> None:
        """Server-side logout at the IdP: ending the refresh token's SSO
        session needs no browser and no ID token. Best effort — the local
        session is already gone when this runs."""
        meta = await self.metadata()
        endpoint = meta.get("end_session_endpoint")
        if not endpoint:
            return
        try:
            async with self._http() as http:
                await http.post(
                    endpoint,
                    data={"client_id": self._cfg.client_id, "refresh_token": refresh_token},
                    auth=(self._cfg.client_id, self._client_secret),
                )
        except httpx2.HTTPError as exc:
            log.warning("server-side logout at the IdP failed: %s", type(exc).__name__)

    async def end_session_url(self, post_logout_redirect_uri: str) -> str | None:
        """Where the browser goes to clear the IdP's own cookie (RP-initiated
        logout). ``client_id`` identifies the client — the ID token is not put
        into the browser's URL."""
        meta = await self.metadata()
        endpoint = meta.get("end_session_endpoint")
        if not endpoint:
            return None
        query = urlencode({"client_id": self._cfg.client_id, "post_logout_redirect_uri": post_logout_redirect_uri})
        return f"{endpoint}?{query}"
