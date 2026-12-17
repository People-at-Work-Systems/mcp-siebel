"""Verification of the edge-forwarded OAuth2 access token (mode ``oauth2``).

The edge is an operating assumption, not a security control — mcp-siebel
verifies the token itself on every protected path. ``EdgeTokenVerifier``
implements the MCP SDK's ``TokenVerifier`` protocol (duck-typed: an async
``verify_token`` returning an ``AccessToken`` or ``None``) with local JWT
checks:

* signature via the issuer's JWKS, fetched with httpx (respecting
  ``SIEBEL_CA_BUNDLE``/``SIEBEL_VERIFY_TLS``), cached for
  ``inbound.jwks_cache_seconds`` and reloaded once (rate-limited) when an
  unknown ``kid`` appears — a rotated key shows up, a flood does not hammer
  the IdP;
* exact ``iss`` match, ``exp``/``nbf`` with the configured skew;
* ``aud`` must contain ``inbound.audience`` (ID tokens and tokens for other
  audiences are rejected);
* every scope in ``inbound.required_scopes`` must be present;
* claim ``typ`` must be ``Bearer`` — Keycloak ID tokens carry ``typ: "ID"``;
* ``sub`` must be present;
* asymmetric algorithms only — ``none`` and HMAC confusion are rejected;
* a token of this server's own confidential client (``azp`` ==
  ``downstream.client_id``, the back-channel client-credentials token of the
  token-exchange flow) never opens a human session.

No introspection on the MCP surface: the local JWT check decides who may call
the MCP server. Siebel separately introspects the *downstream* token on every
data request — revocation at the IdP takes effect there immediately even while
a locally-valid token still passes here (documented in the operations manual).

This module is imported by ``http_server.py`` only (the ``[http]`` extra);
the stdio entry point never loads it.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from contextvars import ContextVar
from typing import Any

import httpx
import jwt
from jwt import PyJWK
from mcp.server.auth.provider import AccessToken

from .auth_config import OAuth2Config

log = logging.getLogger("mcp-siebel")

# The verified access token of the CURRENT request. Set by the transports for
# the lifetime of one HTTP request (streamable /mcp and the REST surface alike)
# — never at session start — so the downstream exchange always uses the token
# of the request that triggered it. A token refresh therefore leads to a new
# exchange on the next call (WP7 lifecycle test).
request_token_var: ContextVar[AccessToken | None] = ContextVar("mcp_siebel_request_token", default=None)

# Asymmetric algorithms accepted on the inbound token. "none" and HS*
# (symmetric — a public JWKS key would let anyone forge one) are rejected by
# not being in this set.
_ASYMMETRIC_ALGS = frozenset(
    {"RS256", "RS384", "RS512", "ES256", "ES384", "ES512", "PS256", "PS384", "PS512", "EdDSA"}
)

# Rate-limit window for a JWKS reload triggered by an unknown kid.
_DEFAULT_KID_RELOAD_INTERVAL = 10.0


class EdgeTokenVerifier:
    """Verify the edge-forwarded access token against the configured issuer."""

    def __init__(
        self,
        oauth2: OAuth2Config,
        *,
        verify: str | bool = True,
        timeout: float = 10.0,
        kid_reload_min_interval: float = _DEFAULT_KID_RELOAD_INTERVAL,
    ) -> None:
        self._oauth2 = oauth2
        self._verify = verify
        self._timeout = timeout
        self._kid_reload_min_interval = kid_reload_min_interval
        # Raw JWKS document (kid -> key dict inside "keys"), plus monotonic
        # fetch/reload clocks. Fetched lazily; the cache lives in memory only.
        self._jwks_doc: dict[str, Any] | None = None
        self._jwks_fetched_at = 0.0
        self._kid_reload_at = 0.0

    # ------------------------------------------------------------------ #
    # TokenVerifier protocol
    # ------------------------------------------------------------------ #

    async def verify_token(self, token: str) -> Any | None:
        """Return the ``AccessToken`` for a valid token, else ``None``.

        Never raises: every failure path (malformed token, unknown key, bad
        signature, wrong issuer/audience/scope, expiry, ID token, client-
        credentials token of our own client) is a rejection, not an error —
        the middleware answers 401.
        """
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            return None
        alg = header.get("alg")
        if alg not in _ASYMMETRIC_ALGS:
            return None
        key = await self._key_for(header.get("kid"), alg)
        if key is None:
            return None
        try:
            # jwt.decode returns the claim dict (typed Any in pyjwt).
            claims: dict[str, Any] = jwt.decode(
                token,
                key.key,
                algorithms=[alg],
                audience=self._oauth2.inbound.audience,
                issuer=self._oauth2.issuer,
                leeway=self._oauth2.inbound.clock_skew_seconds,
                options={"require": ["exp", "iss", "sub", "aud"]},
            )
        except jwt.PyJWTError:
            return None
        # Bearer access tokens only — a Keycloak ID token carries typ "ID".
        if claims.get("typ") != "Bearer":
            return None
        # A present but empty subject identifies nobody.
        if not claims.get("sub"):
            return None
        scopes = set(str(claims.get("scope") or "").split())
        if not set(self._oauth2.inbound.required_scopes) <= scopes:
            return None
        client_id = str(claims.get("azp") or "")
        own_client = self._oauth2.downstream.client_id
        # The back-channel client-credentials token of the token-exchange flow
        # is a machine credential — it must never open a human session.
        if own_client and client_id == own_client:
            return None
        issuer = claims.get("iss")
        return AccessToken(
            token=token,
            client_id=client_id,
            scopes=sorted(scopes),
            expires_at=int(claims["exp"]),
            resource=self._oauth2.inbound.audience,
            subject=str(claims["sub"]),
            claims={"iss": str(issuer), **claims},
        )

    # ------------------------------------------------------------------ #
    # JWKS handling
    # ------------------------------------------------------------------ #

    async def _fetch_jwks(self) -> dict[str, Any]:
        async with httpx.AsyncClient(verify=self._verify, timeout=self._timeout) as client:
            response = await client.get(self._oauth2.jwks_url, headers={"Accept": "application/json"})
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get("keys"), list):
            raise ValueError("JWKS document is malformed (missing 'keys')")
        return data

    async def _jwks(self, *, force: bool = False) -> dict[str, Any] | None:
        now = time.monotonic()
        if (
            not force
            and self._jwks_doc is not None
            and now - self._jwks_fetched_at < self._oauth2.inbound.jwks_cache_seconds
        ):
            return self._jwks_doc
        try:
            data = await self._fetch_jwks()
        except Exception as exc:  # noqa: BLE001 — any fetch failure degrades to the cache
            log.warning("JWKS fetch failed from %s: %s", self._oauth2.jwks_url, exc)
            # A stale cache beats no keys: verification of the next token
            # retries naturally, and an unknown kid forces a reload anyway.
            return self._jwks_doc
        self._jwks_doc = data
        self._jwks_fetched_at = now
        return data

    async def _key_for(self, kid: str | None, alg: str) -> PyJWK | None:
        jwks = await self._jwks()
        key = _find_key(jwks, kid, alg)
        if key is not None:
            return key
        # Unknown kid: force one refresh (rate-limited) — a rotated key shows
        # up on the first request that needs it, but a flood of bad kids does
        # not hammer the IdP.
        now = time.monotonic()
        if now - self._kid_reload_at >= self._kid_reload_min_interval:
            self._kid_reload_at = now
            jwks = await self._jwks(force=True)
            return _find_key(jwks, kid, alg)
        return None


def _find_key(jwks: dict[str, Any] | None, kid: str | None, alg: str) -> PyJWK | None:
    """Find the JWKS key for ``kid`` (or the sole key when ``kid`` is absent)."""
    if not jwks:
        return None
    keys = [k for k in jwks.get("keys", []) if isinstance(k, dict)]
    if kid is None:
        # No kid in the header: only unambiguous when the JWKS holds exactly one key.
        if len(keys) != 1:
            return None
        candidates = keys
    else:
        candidates = [k for k in keys if k.get("kid") == kid]
    for candidate in candidates:
        try:
            return PyJWK(candidate, algorithm=candidate.get("alg") or alg)
        except (jwt.PyJWKError, ValueError, TypeError) as exc:
            log.warning("Unusable JWKS key for kid=%r: %s", kid, exc)
    return None


# --------------------------------------------------------------------------- #
# Downstream: the per-user Siebel token (WP5)
# --------------------------------------------------------------------------- #

_TOKEN_EXCHANGE_GRANT = "urn:ietf:params:oauth:grant-type:token-exchange"
_ACCESS_TOKEN_TYPE = "urn:ietf:params:oauth:token-type:access_token"

# Log redaction masks (see _redact).
jwt_mask = re.compile(r"(?:Bearer|access_token)[=: ]+[\w\-._~+/]+", re.IGNORECASE)
basic_mask = re.compile(r"Basic [A-Za-z0-9+/=]{8,}")


class TokenProviderError(Exception):
    """No per-user Siebel token could be obtained.

    The message is safe to surface (no token or secret values). When this is
    raised there is NO fallback: no SSO header, no shared account, no
    technical user — the Siebel call simply does not happen.
    """


class UserTokenProvider:
    """Obtains the per-user Siebel access token for one session.

    Session-scoped (instantiated per session, held by the session's Siebel
    client): the exchange cache and its single-flight locks die with the
    session, so a terminated session releases its tokens (WP7 lifecycle).

    Two strategies:

    * ``token_exchange`` (default): RFC 8693 token exchange at the issuer —
      the token of the *current request* (``request_token_var``) is exchanged
      for a Siebel-audience token using this server's confidential client
      credentials. The exchange result is verified (same ``sub``, expected
      audience, ``exp`` not extended beyond the incoming token's, no scope
      growth) before use.
    * ``forward``: the edge already issued a token for Siebel; its audience is
      verified and the incoming token is sent unchanged. The weaker separation
      (one token valid for two targets) — named as such in the operations
      manual.

    Cache key is the hash of the incoming token, so a token refresh (a new
    incoming token) produces a new exchange with no special-casing; scope
    reduction and user changes likewise need none.
    """

    def __init__(
        self,
        oauth2: OAuth2Config,
        *,
        client_secret: str,
        verify: str | bool = True,
        timeout: float = 10.0,
        clock_skew: int = 30,
    ) -> None:
        self._oauth2 = oauth2
        self._client_secret = client_secret
        self._verify = verify
        self._timeout = timeout
        self._clock_skew = clock_skew
        # hash(incoming token) -> (siebel token, expires_at monotonic-safe wall clock)
        self._cache: dict[str, tuple[str, float]] = {}
        # Single-flight lock per cache key: concurrent calls of one session
        # share one exchange; different users/sessions run in parallel.
        self._locks: dict[str, asyncio.Lock] = {}

    # -- public surface -----------------------------------------------------

    async def token(self) -> str:
        """The Siebel-audience token for the current request's user.

        Raises ``TokenProviderError`` when no verified request token is in
        scope or the exchange/verification fails — callers must not fall back
        to any shared identity.
        """
        access = request_token_var.get()
        if access is None:
            raise TokenProviderError("No verified access token in request scope — no Siebel token can be obtained.")
        if self._oauth2.downstream.strategy == "forward":
            return await self._forward(access)
        return await self._exchange(access)

    async def refresh(self) -> str:
        """A fresh token, bypassing the cache (used for the one GET retry on 401).

        The new exchange result replaces the cache entry for the current
        incoming token. The incoming token itself must still be valid — a new
        exchange cannot outlive it.
        """
        access = request_token_var.get()
        if access is None:
            raise TokenProviderError("No verified access token in request scope — no Siebel token can be obtained.")
        if self._oauth2.downstream.strategy == "forward":
            return await self._forward(access)
        return await self._exchange(access, force=True)

    def evict_all(self) -> None:
        """Drop every cached token (session termination)."""
        self._cache.clear()
        self._locks.clear()

    # -- forward strategy ---------------------------------------------------

    async def _forward(self, access: AccessToken) -> str:
        incoming_audience = (getattr(access, "claims", None) or {}).get("aud")
        audiences = incoming_audience if isinstance(incoming_audience, list) else [incoming_audience]
        if self._oauth2.downstream.audience not in (audiences or []):
            raise TokenProviderError(
                "The forwarded token does not contain the configured Siebel audience — it cannot be used for Siebel."
            )
        return access.token

    # -- token exchange strategy --------------------------------------------

    def _cache_key(self, token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    async def _exchange(self, access: AccessToken, *, force: bool = False) -> str:
        key = self._cache_key(access.token)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            now = time.time()
            cached = self._cache.get(key)
            if cached is not None and not force and cached[1] > now:
                return cached[0]
            siebel_token, expires_in = await self._exchange_call(access)
            # The Siebel token may not outlive the incoming token: cache until
            # the earlier expiry, minus the skew margin.
            expires_at = min(time.time() + expires_in, access.expires_at or float("inf")) - self._clock_skew
            self._cache[key] = (siebel_token, expires_at)
            return siebel_token

    async def _exchange_call(self, access: AccessToken) -> tuple[str, int]:
        """One RFC 8693 exchange; returns (token, expires_in_seconds)."""
        downstream = self._oauth2.downstream
        form = {
            "grant_type": _TOKEN_EXCHANGE_GRANT,
            "subject_token": access.token,
            "subject_token_type": _ACCESS_TOKEN_TYPE,
            "audience": downstream.audience,
            "client_id": downstream.client_id or "",
            "client_secret": self._client_secret,
        }
        try:
            async with httpx.AsyncClient(verify=self._verify, timeout=self._timeout) as client:
                response = await client.post(
                    self._oauth2.token_endpoint, data=form, headers={"Accept": "application/json"}
                )
        except httpx.HTTPError as exc:
            log.warning("Token exchange request failed: %s", exc)
            raise TokenProviderError("The token exchange with the identity provider failed.") from exc
        if response.status_code != 200:
            log.warning("Token exchange returned HTTP %s — %s", response.status_code, _redact(response.text))
            raise TokenProviderError("The token exchange with the identity provider was rejected.")
        try:
            data = response.json()
        except ValueError as exc:
            raise TokenProviderError("The token exchange response was not valid JSON.") from exc
        token = data.get("access_token")
        if not isinstance(token, str) or not token:
            raise TokenProviderError("The token exchange response carries no access token.")
        self._verify_exchange_result(access, token, data)
        try:
            expires_in = int(data.get("expires_in"))
        except (TypeError, ValueError):
            expires_in = 60  # conservative default; the cache still re-exchanges after expiry
        return token, max(expires_in, 1)

    def _verify_exchange_result(self, access: AccessToken, siebel_token: str, data: dict[str, Any]) -> None:
        """Check the exchanged token before use: same person, right audience, no
        lifetime or scope growth. Any violation is a TokenProviderError — no
        Siebel call happens."""
        try:
            # Signature is not re-verified here (the IdP issued this token over
            # TLS seconds ago), but audience and issuer ARE: with pyjwt,
            # verify_signature=False disables every other check unless each is
            # re-enabled explicitly — an exchanged token for the wrong audience
            # must not slip through.
            claims: dict[str, Any] = jwt.decode(  # type: ignore[no-any-return]
                siebel_token,
                options={
                    "verify_signature": False,
                    "verify_aud": True,
                    "verify_iss": True,
                    "require": ["exp", "sub"],
                },
                audience=self._oauth2.downstream.audience,
                issuer=self._oauth2.issuer,
            )
        except jwt.PyJWTError as exc:
            raise TokenProviderError("The exchanged token does not match the expected issuer/audience.") from exc
        if str(claims.get("sub") or "") != str(access.subject or ""):
            raise TokenProviderError("The exchanged token does not identify the same person as the request.")
        incoming_exp = access.expires_at
        exchanged_exp = claims.get("exp")
        if incoming_exp and exchanged_exp and int(exchanged_exp) > int(incoming_exp):
            raise TokenProviderError("The exchanged token outlives the incoming token — rejected.")
        # No scope growth: the exchanged token may carry fewer or equal scopes.
        incoming_scopes = set(str((getattr(access, "claims", None) or {}).get("scope") or "").split())
        exchanged_scopes = set(str(claims.get("scope") or "").split())
        if incoming_scopes and not exchanged_scopes <= incoming_scopes:
            raise TokenProviderError("The exchanged token carries scopes the request token does not have.")


def _redact(text: str | None, limit: int = 200) -> str:
    """Truncate and mask bearer/basic material for log output."""
    value = (text or "").strip()
    value = jwt_mask.sub("Bearer <redacted>", value)
    value = basic_mask.sub("Basic <redacted>", value)
    return value if len(value) <= limit else value[:limit] + "…"
