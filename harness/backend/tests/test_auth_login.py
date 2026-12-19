"""Sign-in: the login redirect, the callback's checks, cookies, /api/me."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import sign_in
from fake_idp import CLIENT_ID, ISSUER, FakeIdP, decode_claims
from fastapi.testclient import TestClient
from joserfc.jwk import RSAKey

from mcp_siebel_harness.auth.service import LOGIN_COOKIE, SESSION_COOKIE, safe_return_path


def _cookie_flags(response, name: str) -> str:
    for header in response.headers.get_list("set-cookie"):
        if header.startswith(f"{name}="):
            return header.lower()
    raise AssertionError(f"no Set-Cookie for {name}")


def test_login_redirects_with_pkce_state_nonce(client: TestClient) -> None:
    response = client.get("/auth/login")
    assert response.status_code == 302
    target = urlsplit(response.headers["location"])
    query = {k: v[0] for k, v in parse_qs(target.query).items()}
    assert target.path == "/realms/test/protocol/openid-connect/auth"
    assert query["response_type"] == "code"
    assert query["client_id"] == CLIENT_ID
    assert query["redirect_uri"] == "https://chat.test/auth/callback"
    assert query["code_challenge_method"] == "S256" and query["code_challenge"]
    assert {"openid", "profile", "mcp:siebel"} <= set(query["scope"].split())
    assert len(query["state"]) >= 32 and len(query["nonce"]) >= 32
    # The state is bound to this browser by a short-lived cookie.
    flags = _cookie_flags(response, LOGIN_COOKIE)
    assert f"{LOGIN_COOKIE.lower()}={query['state'].lower()}" in flags
    assert "httponly" in flags and "secure" in flags and "samesite=lax" in flags and "path=/" in flags
    assert "domain" not in flags  # __Host- cookies must not carry one


def test_callback_creates_session_with_safe_cookie(client: TestClient, idp: FakeIdP) -> None:
    response = sign_in(client, idp)
    assert response.status_code == 302 and response.headers["location"] == "/"
    flags = _cookie_flags(response, SESSION_COOKIE)
    assert "httponly" in flags and "secure" in flags and "samesite=lax" in flags and "path=/" in flags
    assert "domain" not in flags
    me = client.get("/api/me")
    assert me.status_code == 200
    assert me.json() == {
        "sub": "user-cable",
        "username": "cable",
        "siebel_login": "CABLE",
        "roles": ["siebel-reader"],
        "admin": False,
        "default_language": "en",
    }
    assert me.headers["cache-control"] == "no-store"


def test_new_session_id_per_login(client: TestClient, idp: FakeIdP) -> None:
    first = client.cookies.get(SESSION_COOKIE)
    assert first is None
    sign_in(client, idp)
    one = client.cookies.get(SESSION_COOKIE)
    sign_in(client, idp)
    two = client.cookies.get(SESSION_COOKIE)
    assert one and two and one != two  # no session fixation: a fresh id every sign-in


def test_return_path_is_honoured_when_local(client: TestClient, idp: FakeIdP) -> None:
    response = sign_in(client, idp, next_path="/admin/audit")
    assert response.headers["location"] == "/admin/audit"


@pytest.mark.parametrize(
    "value", ["https://evil.example/", "//evil.example/", "/\\evil.example", "javascript:alert(1)", "evil", ""]
)
def test_return_path_rejects_open_redirects(value: str) -> None:
    assert safe_return_path(value) == "/"


def test_callback_rejects_unknown_state(client: TestClient, idp: FakeIdP) -> None:
    client.get("/auth/login")
    response = client.get("/auth/callback?code=whatever&state=not-a-real-state")
    assert response.status_code == 400
    assert client.get("/api/me").status_code == 401


def test_callback_rejects_state_from_another_browser(client: TestClient, idp: FakeIdP, settings, tmp_path) -> None:
    # The victim's browser started a login ...
    login = client.get("/auth/login")
    callback = idp.authorize(login.headers["location"])
    # ... but the callback arrives in a browser that never did (no login cookie).
    client.cookies.clear()
    response = client.get(callback)
    assert response.status_code == 400
    assert SESSION_COOKIE not in client.cookies


def test_state_is_single_use(client: TestClient, idp: FakeIdP) -> None:
    login = client.get("/auth/login")
    callback = idp.authorize(login.headers["location"])
    assert client.get(callback).status_code == 302
    client.cookies.delete(SESSION_COOKIE)
    assert client.get(callback).status_code == 400  # replay


def test_callback_rejects_wrong_issuer_parameter(client: TestClient, idp: FakeIdP) -> None:
    login = client.get("/auth/login")
    callback = idp.authorize(login.headers["location"]).replace(f"iss={ISSUER}", "iss=https://evil.test/realms/x")
    assert client.get(callback).status_code == 400
    assert client.get("/api/me").status_code == 401


def test_callback_error_from_idp(client: TestClient) -> None:
    client.get("/auth/login")
    response = client.get("/auth/callback?error=access_denied&error_description=<script>alert(1)</script>")
    assert response.status_code == 400
    assert "<script>" not in response.text  # nothing from the query is reflected


def test_callback_without_code(client: TestClient) -> None:
    assert client.get("/auth/callback").status_code == 400


@pytest.mark.parametrize(
    "knob",
    ["wrong_nonce", "foreign_signature", "wrong_audience", "expired", "subject_mismatch"],
)
def test_callback_rejects_bad_tokens(client: TestClient, idp: FakeIdP, knob: str) -> None:
    if knob == "wrong_nonce":
        idp.id_token_nonce = "a-nonce-the-harness-never-issued"
    elif knob == "foreign_signature":
        idp.id_token_signing_key = idp.other_key  # same kid, different key
    elif knob == "wrong_audience":
        idp.id_token_audience = "some-other-client"
    elif knob == "expired":
        idp.id_token_ttl = -3600
    elif knob == "subject_mismatch":
        idp.access_token_sub = "someone-else"
    response = sign_in(client, idp)
    assert response.status_code == 400
    assert SESSION_COOKIE not in client.cookies
    assert client.get("/api/me").status_code == 401


def test_id_token_with_several_audiences_needs_matching_azp(client: TestClient, idp: FakeIdP) -> None:
    idp.id_token_audience = [CLIENT_ID, "another-client"]  # no azp claim
    assert sign_in(client, idp).status_code == 400


def test_roles_come_from_the_configured_claim(client: TestClient, idp: FakeIdP) -> None:
    idp.user["roles"] = ["siebel-reader", "siebel-writer"]
    sign_in(client, idp)
    assert client.get("/api/me").json()["roles"] == ["siebel-reader", "siebel-writer"]


def test_no_roles_means_empty_roles(client: TestClient, idp: FakeIdP) -> None:
    idp.user["roles"] = []
    sign_in(client, idp)
    assert client.get("/api/me").json()["roles"] == []  # fail closed: the policy then offers no tools


def test_me_needs_a_session(client: TestClient) -> None:
    assert client.get("/api/me").status_code == 401
    client.cookies.set(SESSION_COOKIE, "forged-cookie-value", domain="chat.test")
    assert client.get("/api/me").status_code == 401


def test_idp_unreachable_at_login_is_a_503_page_and_the_app_stays_up(client: TestClient, idp: FakeIdP) -> None:
    idp.unreachable = True
    assert client.get("/auth/login").status_code == 503
    assert client.get("/health").json() == {"status": "ok"}
    idp.unreachable = False
    assert client.get("/auth/login").status_code == 302  # recovers without a restart


def test_discovery_naming_another_issuer_is_refused(client: TestClient, idp: FakeIdP) -> None:
    idp.discovery_issuer = "https://evil.test/realms/test"
    assert client.get("/auth/login").status_code == 503


def test_id_token_claims_have_expected_shape(idp: FakeIdP) -> None:
    # Guards the fake itself: the tests above rely on these claims.
    response = idp._token_response(dict(idp.user), "n")
    claims = decode_claims(response["id_token"])
    assert claims["aud"] == CLIENT_ID and claims["nonce"] == "n"
    assert isinstance(RSAKey.generate_key(2048), RSAKey)
