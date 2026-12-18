"""Sign-in and session logic of the BFF (PLAN.md sections 6.2 and 8.3).

Flow: ``begin_login`` stores state, nonce and the PKCE verifier on the server
and returns the IdP URL; ``complete_login`` (the callback) checks the state,
exchanges the code, validates the ID token, and creates a server-side session
whose tokens are encrypted at rest; ``get_session`` resolves the cookie to a
live session, enforcing the idle and absolute lifetimes and refreshing the
access token shortly before it expires — serialised per session, because
refresh tokens may rotate and two concurrent refreshes would burn one of them.
``logout`` removes the session and ends the IdP session.

Tokens live only here and in the encrypted store: they never reach the
browser, an API response or a log line.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import time
import weakref
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from ..config import HarnessSettings
from ..crypto import TokenCipher, TokenCipherError
from ..store import LoginState, SessionRecord, SessionStore
from ..store.sessions import hash_session_id
from .oidc import IdpRejectedError, IdpUnavailableError, InvalidTokenError, OidcClient, new_secret

log = logging.getLogger("mcp_siebel_harness.auth")

# The __Host- prefix makes browsers insist on Secure, Path=/ and no Domain
# attribute: the cookie cannot be set by a sibling subdomain or over HTTP.
SESSION_COOKIE = "__Host-harness_session"
LOGIN_COOKIE = "__Host-harness_login"

LOGIN_STATE_TTL = 600  # seconds the user has to finish the IdP sign-in
REFRESH_SKEW = 60  # refresh when the access token has less than this left


class LoginFailedError(Exception):
    """The callback could not be completed. ``code`` is a short, fixed
    identifier (never IdP-supplied text) the router maps to a message."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class SessionEndedError(Exception):
    """The session a long-running operation belongs to no longer exists."""


@dataclass(frozen=True)
class SessionContext:
    """A live session as the rest of the harness sees it. The access token is
    handed out in memory only, for calls made on the user's behalf (WP4: the
    MCP client)."""

    id_hash: str
    sub: str
    username: str
    siebel_login: str
    roles: list[str]
    access_token: str = field(repr=False)


def dig(claims: dict[str, Any], path: str) -> Any:
    """Follow a dot path (``realm_access.roles``) into nested claims."""
    value: Any = claims
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def safe_return_path(value: str) -> str:
    """Only same-site paths survive: a login must not become an open redirect."""
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    return value


class AuthService:
    def __init__(
        self,
        settings: HarnessSettings,
        oidc: OidcClient,
        sessions: SessionStore,
        cipher: TokenCipher,
    ) -> None:
        self._settings = settings
        self._oidc = oidc
        self._sessions = sessions
        self._cipher = cipher
        # One lock per session while a refresh runs; entries vanish once no
        # coroutine holds them.
        self._locks: weakref.WeakValueDictionary[str, Any] = weakref.WeakValueDictionary()

    @property
    def idle_seconds(self) -> int:
        return self._settings.session.idle_timeout_minutes * 60

    @property
    def absolute_seconds(self) -> int:
        return self._settings.session.absolute_timeout_hours * 3600

    # -- login ---------------------------------------------------------------

    async def begin_login(self, return_to: str) -> tuple[str, str]:
        """Returns (IdP authorization URL, state). The caller binds ``state``
        to the browser with a short-lived cookie (login CSRF protection)."""
        now = int(time.time())
        self._sessions.purge_expired(now, self.idle_seconds)
        state, nonce, verifier = new_secret(), new_secret(), new_secret(48)
        url = await self._oidc.authorization_url(state, nonce, verifier)
        self._sessions.put_login_state(
            LoginState(state, nonce, verifier, safe_return_path(return_to)), now + LOGIN_STATE_TTL
        )
        return url, state

    async def complete_login(
        self, code: str, state: str, bound_state: str | None, issuer_param: str | None
    ) -> tuple[str, str]:
        """The callback. Returns (new session id for the cookie, return path)."""
        now = int(time.time())
        # Consume the pending login first: whatever happens next, this state
        # is spent and cannot be replayed.
        login = self._sessions.pop_login_state(state, now)
        if login is None:
            raise LoginFailedError("state_unknown")
        # The state must also be the one this browser started with — otherwise
        # an attacker could feed a victim a callback for the attacker's login.
        if not bound_state or not hmac.compare_digest(bound_state, state):
            raise LoginFailedError("state_mismatch")
        # RFC 9207: when the IdP identifies itself in the response, it must be
        # the configured one (mix-up defence).
        if issuer_param is not None and issuer_param != self._settings.oidc.issuer:
            raise LoginFailedError("issuer_mismatch")
        try:
            tokens = await self._oidc.exchange_code(code, login.code_verifier)
            id_token = tokens.get("id_token")
            access_token = tokens.get("access_token")
            if not id_token or not access_token:
                raise LoginFailedError("incomplete_token_response")
            id_claims = await self._oidc.validate_id_token(id_token, login.nonce)
            access_claims = await self._oidc.access_token_claims(access_token)
        except IdpRejectedError as exc:
            log.warning("authorization code refused by the IdP: %s", exc.error)
            raise LoginFailedError("code_rejected") from exc
        except InvalidTokenError as exc:
            log.warning("sign-in rejected: %s", exc)
            raise LoginFailedError("invalid_token") from exc

        # The ID token is the authority on who signed in; it must agree with
        # the access token's subject.
        if access_claims.get("sub") and access_claims["sub"] != id_claims["sub"]:
            raise LoginFailedError("subject_mismatch")

        session_id = new_secret()
        id_hash = hash_session_id(session_id)
        username = str(
            id_claims.get("preferred_username") or access_claims.get("preferred_username") or id_claims["sub"]
        )
        self._sessions.create(
            SessionRecord(
                id_hash=id_hash,
                sub=str(id_claims["sub"]),
                username=username,
                siebel_login=self._login_from(access_claims),
                roles=self._roles_from(access_claims),
                tokens_enc=self._cipher.encrypt(_stored(tokens)),
                access_expires_at=_access_expiry(tokens, access_claims),
                created_at=now,
                last_seen_at=now,
                absolute_expires_at=now + self.absolute_seconds,
            )
        )
        log.info("sign-in: sub=%s", id_claims["sub"])
        return session_id, login.return_to

    # -- sessions ------------------------------------------------------------

    async def get_session(self, session_id: str) -> SessionContext | None:
        """The live session for a cookie value, or None (unknown, expired,
        refresh refused). Raises ``IdpUnavailableError`` when a needed refresh
        cannot be attempted and the access token has already run out."""
        return await self._live_session(hash_session_id(session_id))

    async def fresh_access_token(self, id_hash: str) -> str:
        """The current access token of a live session (refreshed when close to
        expiry) — for calls made on the user's behalf during a long turn, one
        fetch per call so a refreshed token is always the one sent. Raises
        ``SessionEndedError`` when the session is gone."""
        session = await self._live_session(id_hash)
        if session is None:
            raise SessionEndedError("the session has ended")
        return session.access_token

    async def _live_session(self, id_hash: str) -> SessionContext | None:
        record = self._sessions.get(id_hash)
        if record is None:
            return None
        now = int(time.time())
        if now >= record.absolute_expires_at or now - record.last_seen_at > self.idle_seconds:
            self._sessions.delete(id_hash)
            return None
        if record.access_expires_at - now <= REFRESH_SKEW:
            record_or_none = await self._refresh(id_hash)
            if record_or_none is None:
                return None
            record = record_or_none
        try:
            tokens = self._cipher.decrypt(record.tokens_enc)
        except TokenCipherError:
            # Key rotated or blob damaged: the session is unusable.
            self._sessions.delete(id_hash)
            return None
        self._sessions.touch(id_hash, now)
        return SessionContext(
            id_hash=id_hash,
            sub=record.sub,
            username=record.username,
            siebel_login=record.siebel_login,
            roles=record.roles,
            access_token=str(tokens["access_token"]),
        )

    async def _refresh(self, id_hash: str) -> SessionRecord | None:
        lock = self._locks.get(id_hash)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[id_hash] = lock
        async with lock:
            # Another request may have refreshed while this one waited.
            record = self._sessions.get(id_hash)
            if record is None:
                return None
            now = int(time.time())
            if record.access_expires_at - now > REFRESH_SKEW:
                return record
            try:
                old = self._cipher.decrypt(record.tokens_enc)
                refresh_token = old.get("refresh_token")
                if not refresh_token:
                    raise IdpRejectedError("no_refresh_token")
                new = await self._oidc.refresh(str(refresh_token))
                access_claims = await self._oidc.access_token_claims(str(new["access_token"]))
            except (IdpRejectedError, InvalidTokenError, TokenCipherError, KeyError) as exc:
                # The IdP refused the refresh (session ended, token revoked),
                # or what it returned is unusable: the user signs in again.
                log.info("session ended: refresh failed (%s)", type(exc).__name__)
                self._sessions.delete(id_hash)
                return None
            except IdpUnavailableError:
                if record.access_expires_at > now:
                    return record  # the current token still works; try again next request
                raise
            merged = {**old, **_stored(new)}  # a refresh may omit the refresh/id token: keep the old ones
            log.info("access token refreshed: sub=%s", record.sub)
            self._sessions.update_tokens(
                id_hash,
                self._cipher.encrypt(merged),
                _access_expiry(new, access_claims),
                self._roles_from(access_claims),
                self._login_from(access_claims),
            )
            return self._sessions.get(id_hash)

    # -- logout --------------------------------------------------------------

    async def logout(self, session_id: str | None) -> str:
        """Ends the local session and the IdP session; returns where the
        browser goes next (the IdP's logout page, or the harness itself)."""
        home = self._settings.public_base_url.rstrip("/") + "/"
        if session_id:
            id_hash = hash_session_id(session_id)
            record = self._sessions.get(id_hash)
            self._sessions.delete(id_hash)  # local first: it must not depend on the IdP
            if record is not None:
                try:
                    refresh_token = self._cipher.decrypt(record.tokens_enc).get("refresh_token")
                    if refresh_token:
                        await self._oidc.revoke_session(str(refresh_token))
                except (TokenCipherError, IdpUnavailableError):
                    pass
        try:
            return await self._oidc.end_session_url(home) or home
        except IdpUnavailableError:
            return home

    # -- claim helpers ---------------------------------------------------------

    def _roles_from(self, access_claims: dict[str, Any]) -> list[str]:
        value = dig(access_claims, self._settings.oidc.role_claim)
        return sorted({str(role) for role in value}) if isinstance(value, list) else []

    def _login_from(self, access_claims: dict[str, Any]) -> str:
        value = access_claims.get(self._settings.oidc.login_claim)
        return str(value) if value else ""


def _stored(tokens: dict[str, Any]) -> dict[str, Any]:
    """The token fields worth keeping from a token response."""
    return {key: tokens[key] for key in ("access_token", "refresh_token", "id_token") if tokens.get(key)}


def _access_expiry(tokens: dict[str, Any], access_claims: dict[str, Any]) -> int:
    if tokens.get("expires_at"):
        return int(tokens["expires_at"])
    if tokens.get("expires_in"):
        return int(time.time()) + int(tokens["expires_in"])
    return int(access_claims["exp"])
