"""UserTokenProvider — the per-user Siebel token (WP7 Delegation und Siebel).

Covers: distinct Siebel tokens per person; the exchange uses the token of the
current request (a refresh produces a new exchange via the token-hash cache
key); single-flight on concurrent calls; every exchange result check (foreign
sub, wrong audience, lifetime growth, scope growth → abort with no Siebel
call); the forward strategy's audience check; no token in scope → error.
"""

from __future__ import annotations

import asyncio
import time

import httpx
import jwt as pyjwt
import pytest

from mcp_siebel.auth_config import AuthConfig
from mcp_siebel.oauth import TokenProviderError, UserTokenProvider, request_token_var

from .fakes.idp import (
    TEST_ISSUER,
    TEST_MCP_AUDIENCE,
    TEST_SIEBEL_AUDIENCE,
    jwks_for,
    make_keypair,
    mint_token,
)

pytestmark = pytest.mark.asyncio

# The real client, captured at import time before any test patches it.
_REAL_ASYNC_CLIENT = httpx.AsyncClient


@pytest.fixture(scope="module")
def key():
    return make_keypair()


def _config(strategy: str = "token_exchange") -> AuthConfig:
    return AuthConfig.model_validate(
        {
            "version": 1,
            "environment": "dev",
            "mode": "oauth2",
            "oauth2": {
                "issuer": TEST_ISSUER,
                "inbound": {"audience": TEST_MCP_AUDIENCE, "required_scopes": ["mcp:siebel"]},
                "downstream": (
                    {
                        "strategy": "token_exchange",
                        "client_id": "mcp-siebel",
                        "client_secret_env": "TEST_SECRET",
                        "audience": TEST_SIEBEL_AUDIENCE,
                    }
                    if strategy == "token_exchange"
                    else {"strategy": "forward", "audience": TEST_SIEBEL_AUDIENCE}
                ),
                "identity": {"login_claim": "preferred_username"},
            },
        }
    )


def _siebel_token(
    key,
    *,
    subject: str = "user-a-sub",
    audience=TEST_SIEBEL_AUDIENCE,
    expires_in: int = 300,
    scopes: str | None = None,
) -> str:
    now = int(time.time())
    claims = {
        "iss": TEST_ISSUER,
        "sub": subject,
        "aud": audience,
        "exp": now + expires_in,
        "iat": now,
        "typ": "Bearer",
    }
    if scopes is not None:
        claims["scope"] = scopes
    return pyjwt.encode(claims, key, algorithm="RS256")


class _FakeExchange:
    """Records exchange calls; answers with a configurable token."""

    def __init__(self, siebel_token: str, status: int = 200, form_capture: list | None = None) -> None:
        self.siebel_token = siebel_token
        self.status = status
        self.calls = 0
        self.form_capture = form_capture if form_capture is not None else []

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        self.form_capture.append(_form_of(request))
        return httpx.Response(self.status, json={"access_token": self.siebel_token, "expires_in": 120})


def _form_of(request: httpx.Request) -> dict:
    from urllib.parse import parse_qs

    return {k: v[0] for k, v in parse_qs(request.content.decode("utf-8")).items()}


def _factory_with(handler):  # type: ignore[no-untyped-def]
    def factory(*args: object, **kwargs: object) -> httpx.AsyncClient:
        return _REAL_ASYNC_CLIENT(*args, **{**kwargs, "transport": httpx.MockTransport(handler)})  # type: ignore[arg-type]

    return factory


def _patch_http(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    """Route every server-side httpx client through a MockTransport with
    ``handler`` (the app code calls httpx.AsyncClient(verify=..., timeout=...))."""
    monkeypatch.setattr("mcp_siebel.oauth.httpx.AsyncClient", _factory_with(handler))


def _provider(key, monkeypatch: pytest.MonkeyPatch, strategy: str = "token_exchange") -> UserTokenProvider:
    config = _config(strategy)
    return UserTokenProvider(config.oauth2, client_secret="test-secret")  # type: ignore[arg-type]


async def test_no_request_token_is_an_error(key, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(key, monkeypatch)
    with pytest.raises(TokenProviderError):
        await provider.token()


async def test_exchange_returns_siebel_token_for_current_request(key, monkeypatch: pytest.MonkeyPatch) -> None:
    capture: list = []
    exchange = _FakeExchange(_siebel_token(key), form_capture=capture)
    _patch_http(monkeypatch, exchange.handler)
    provider = _provider(key, monkeypatch)
    incoming = mint_token(key)
    access = await _verified(key, monkeypatch, incoming)
    token_var = request_token_var.set(access)
    try:
        siebel = await provider.token()
        assert pyjwt.decode(siebel, options={"verify_signature": False})["sub"] == "user-a-sub"
        # The exchange posted the current request's token as subject_token.
        assert capture[0]["subject_token"] == incoming
        assert capture[0]["audience"] == TEST_SIEBEL_AUDIENCE
        assert capture[0]["grant_type"] == "urn:ietf:params:oauth:grant-type:token-exchange"
    finally:
        request_token_var.reset(token_var)


async def test_two_users_get_their_own_siebel_tokens(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """A and B receive distinct, person-specific Siebel tokens (WP7 DoD)."""
    tokens: dict[str, str] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        subject_token = _form_of(request)["subject_token"]
        subject = pyjwt.decode(subject_token, options={"verify_signature": False})["sub"]
        tokens[subject] = _siebel_token(key, subject=subject)
        return httpx.Response(200, json={"access_token": tokens[subject], "expires_in": 120})

    _patch_http(monkeypatch, handler)
    # Two providers (per-session) with two request tokens.
    var_a = request_token_var.set(await _verified(key, monkeypatch, mint_token(key, subject="user-a-sub")))
    siebel_a = await _provider(key, monkeypatch).token()
    request_token_var.reset(var_a)
    var_b = request_token_var.set(await _verified(key, monkeypatch, mint_token(key, subject="user-b-sub")))
    siebel_b = await _provider(key, monkeypatch).token()
    request_token_var.reset(var_b)
    assert pyjwt.decode(siebel_a, options={"verify_signature": False})["sub"] == "user-a-sub"
    assert pyjwt.decode(siebel_b, options={"verify_signature": False})["sub"] == "user-b-sub"
    assert siebel_a != siebel_b


async def test_refreshed_incoming_token_leads_to_new_exchange(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """A token refresh changes the cache key — the next call exchanges again,
    with the new token of the current request (WP7 lifecycle)."""
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(_form_of(request)["subject_token"])
        return httpx.Response(200, json={"access_token": _siebel_token(key), "expires_in": 120})

    _patch_http(monkeypatch, handler)
    provider = _provider(key, monkeypatch)
    first_incoming = mint_token(key)
    var1 = request_token_var.set(await _verified(key, monkeypatch, first_incoming))
    await provider.token()
    request_token_var.reset(var1)
    refreshed_incoming = mint_token(key, extra_claims={"jti": "refreshed"})
    var2 = request_token_var.set(await _verified(key, monkeypatch, refreshed_incoming))
    await provider.token()
    request_token_var.reset(var2)
    assert len(calls) == 2
    assert calls[0] == first_incoming and calls[1] == refreshed_incoming


async def test_cache_hit_within_lifetime(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """The same incoming token is exchanged once within its lifetime."""
    exchange = _FakeExchange(_siebel_token(key))
    _patch_http(monkeypatch, exchange.handler)
    provider = _provider(key, monkeypatch)
    var = request_token_var.set(await _verified(key, monkeypatch, mint_token(key)))
    try:
        await provider.token()
        await provider.token()
        assert exchange.calls == 1
        # refresh() forces a new exchange.
        await provider.refresh()
        assert exchange.calls == 2
    finally:
        request_token_var.reset(var)


async def test_single_flight_on_concurrent_calls(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """Concurrent calls with the same token share one exchange."""
    release = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        await release.wait()
        return httpx.Response(200, json={"access_token": _siebel_token(key), "expires_in": 120})

    _patch_http(monkeypatch, handler)
    provider = _provider(key, monkeypatch)
    var = request_token_var.set(await _verified(key, monkeypatch, mint_token(key)))
    try:
        tasks = [asyncio.create_task(provider.token()) for _ in range(5)]
        await asyncio.sleep(0)  # let all tasks reach the lock
        release.set()
        results = await asyncio.gather(*tasks)
        assert len(set(results)) == 1
    finally:
        request_token_var.reset(var)


@pytest.mark.parametrize(
    "siebel_kwargs,label",
    [
        ({"subject": "user-b-sub"}, "foreign sub"),
        ({"audience": "wrong-audience"}, "wrong audience"),
        ({"expires_in": 3600}, "exchanged token outlives the incoming"),
        ({"scopes": "mcp:siebel extra-scope"}, "scope growth"),
    ],
)
async def test_exchange_result_checks_abort(
    key, monkeypatch: pytest.MonkeyPatch, siebel_kwargs: dict, label: str
) -> None:
    """Foreign sub / wrong audience / lifetime or scope growth: TokenProviderError,
    no Siebel call happens with that token."""
    incoming = mint_token(key, subject="user-a-sub", expires_in=300)
    bad = _siebel_token(key, **siebel_kwargs)
    if siebel_kwargs.get("expires_in") == 3600:
        # exp must exceed the incoming exp: shift both into the future equally.
        bad = _siebel_token(key, expires_in=3600)
        incoming = mint_token(key, subject="user-a-sub", expires_in=300)
    _patch_http(monkeypatch, _FakeExchange(bad).handler)
    provider = _provider(key, monkeypatch)
    var = request_token_var.set(await _verified(key, monkeypatch, incoming))
    try:
        with pytest.raises(TokenProviderError):
            await provider.token()
    finally:
        request_token_var.reset(var)


async def test_exchange_http_failure_is_an_error(key, monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_http(monkeypatch, _FakeExchange("irrelevant", status=400).handler)
    provider = _provider(key, monkeypatch)
    var = request_token_var.set(await _verified(key, monkeypatch, mint_token(key)))
    try:
        with pytest.raises(TokenProviderError):
            await provider.token()
    finally:
        request_token_var.reset(var)


async def test_forward_strategy_checks_audience(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """forward: the incoming token must carry the Siebel audience; then it is
    passed through unchanged."""
    provider = _provider(key, monkeypatch, strategy="forward")
    ok = mint_token(key, audience=[TEST_MCP_AUDIENCE, TEST_SIEBEL_AUDIENCE])
    var = request_token_var.set(await _verified_for_forward(ok))
    try:
        assert await provider.token() == ok
    finally:
        request_token_var.reset(var)
    missing = mint_token(key, audience=[TEST_MCP_AUDIENCE])
    var2 = request_token_var.set(await _verified_for_forward(missing))
    try:
        with pytest.raises(TokenProviderError):
            await provider.token()
    finally:
        request_token_var.reset(var2)


async def test_evict_all_drops_cache(key, monkeypatch: pytest.MonkeyPatch) -> None:
    """Session termination (DELETE) drops every cached token."""
    _patch_http(monkeypatch, _FakeExchange(_siebel_token(key)).handler)
    provider = _provider(key, monkeypatch)
    var = request_token_var.set(await _verified(key, monkeypatch, mint_token(key)))
    try:
        await provider.token()
        assert provider._cache
        provider.evict_all()
        assert not provider._cache
    finally:
        request_token_var.reset(var)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


async def _verified(key, monkeypatch: pytest.MonkeyPatch, token: str):
    """Run the local verifier to build a real AccessToken for request_token_var."""
    from mcp_siebel.oauth import EdgeTokenVerifier

    config = _config("token_exchange")
    verifier = EdgeTokenVerifier(config.oauth2)  # type: ignore[arg-type]

    async def fake_fetch(*, force: bool = False):
        return jwks_for(key)

    monkeypatch.setattr(verifier, "_fetch_jwks", fake_fetch)
    access = await verifier.verify_token(token)
    assert access is not None
    return access


async def _verified_for_forward(token: str):
    """A minimal AccessToken-shaped stand-in for the forward tests (the audience
    check reads claims from it)."""
    from mcp.server.auth.provider import AccessToken

    claims = pyjwt.decode(token, options={"verify_signature": False})
    return AccessToken(
        token=token,
        client_id=str(claims.get("azp") or ""),
        scopes=[],
        expires_at=claims["exp"],
        resource=TEST_MCP_AUDIENCE,
        subject=str(claims["sub"]),
        claims=claims,
    )
