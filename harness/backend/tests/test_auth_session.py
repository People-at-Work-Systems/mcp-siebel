"""Sessions: refresh, serialisation, lifetimes, logout, CSRF, and the rule
that no token ever leaves the server."""

from __future__ import annotations

import asyncio
import logging
import time

from conftest import sign_in
from fake_idp import FakeIdP
from fastapi.testclient import TestClient

from mcp_siebel_harness.auth.service import SESSION_COOKIE
from mcp_siebel_harness.store import Store


def _expire_access_token(client: TestClient, settings, seconds_left: int = 5) -> None:
    """Pretend the stored access token is about to run out."""
    store = Store(settings.storage.sqlite_path)
    with store.connection() as conn:
        conn.execute("UPDATE sessions SET access_expires_at = ?", (int(time.time()) + seconds_left,))


def test_access_token_is_refreshed_before_expiry(client: TestClient, idp: FakeIdP, settings) -> None:
    sign_in(client, idp)
    assert idp.refresh_calls == 0
    assert client.get("/api/me").status_code == 200
    assert idp.refresh_calls == 0  # fresh token: no refresh
    idp.user["roles"] = ["siebel-reader", "siebel-writer"]
    _expire_access_token(client, settings)
    me = client.get("/api/me")
    assert me.status_code == 200
    assert idp.refresh_calls == 1
    # Roles are re-read from the new access token: a role change takes effect
    # without signing in again.
    assert me.json()["roles"] == ["siebel-reader", "siebel-writer"]
    assert client.get("/api/me").status_code == 200
    assert idp.refresh_calls == 1  # the refreshed token is fresh again


def test_rotated_refresh_token_is_stored(client: TestClient, idp: FakeIdP, settings) -> None:
    sign_in(client, idp)
    for _ in range(3):  # three refreshes in a row only work if each rotation is kept
        _expire_access_token(client, settings)
        assert client.get("/api/me").status_code == 200
    assert idp.refresh_calls == 3


def test_concurrent_requests_refresh_once(client: TestClient, idp: FakeIdP, settings) -> None:
    sign_in(client, idp)
    cookie = client.cookies.get(SESSION_COOKIE)
    assert cookie
    _expire_access_token(client, settings)
    idp.refresh_delay = 0.05  # keep the first refresh in flight while the others arrive
    auth = client.app.state.auth

    async def run():
        return await asyncio.gather(*(auth.get_session(cookie) for _ in range(8)))

    sessions = asyncio.run(run())
    assert all(s is not None for s in sessions)
    # Refresh tokens rotate: a second concurrent refresh would have burned the
    # token and ended the session. One refresh, eight good sessions.
    assert idp.refresh_calls == 1
    assert len({s.access_token for s in sessions if s}) == 1


def test_refresh_refused_ends_the_session(client: TestClient, idp: FakeIdP, settings) -> None:
    sign_in(client, idp)
    _expire_access_token(client, settings)
    idp.refuse_refresh = True
    assert client.get("/api/me").status_code == 401
    idp.refuse_refresh = False
    assert client.get("/api/me").status_code == 401  # the session is gone for good


def test_idp_down_keeps_a_still_valid_token_working(client: TestClient, idp: FakeIdP, settings) -> None:
    sign_in(client, idp)
    _expire_access_token(client, settings, seconds_left=30)  # inside the refresh window, not yet expired
    idp.unreachable = True
    assert client.get("/api/me").status_code == 200
    idp.unreachable = False
    assert client.get("/api/me").status_code == 200
    assert idp.refresh_calls == 1


def test_idp_down_with_an_expired_token_is_503_not_a_logout(client: TestClient, idp: FakeIdP, settings) -> None:
    sign_in(client, idp)
    _expire_access_token(client, settings, seconds_left=-10)
    idp.unreachable = True
    assert client.get("/api/me").status_code == 503
    idp.unreachable = False
    assert client.get("/api/me").status_code == 200  # the session survived the outage


def test_idle_timeout(client: TestClient, idp: FakeIdP, settings) -> None:
    sign_in(client, idp)
    with Store(settings.storage.sqlite_path).connection() as conn:
        conn.execute("UPDATE sessions SET last_seen_at = ?", (int(time.time()) - 61 * 60,))
    assert client.get("/api/me").status_code == 401


def test_absolute_timeout(client: TestClient, idp: FakeIdP, settings) -> None:
    sign_in(client, idp)
    with Store(settings.storage.sqlite_path).connection() as conn:
        conn.execute("UPDATE sessions SET absolute_expires_at = ?", (int(time.time()) - 1,))
    assert client.get("/api/me").status_code == 401


def test_logout_ends_local_and_idp_session(client: TestClient, idp: FakeIdP) -> None:
    sign_in(client, idp)
    stale_cookie = client.cookies.get(SESSION_COOKIE)
    assert stale_cookie
    response = client.post("/auth/logout", headers={"X-CSRF-Protection": "1", "Origin": "https://chat.test"})
    assert response.status_code == 200
    target = response.json()["redirect_to"]
    assert target.startswith("https://idp.test/realms/test/protocol/openid-connect/logout?")
    assert "post_logout_redirect_uri=https%3A%2F%2Fchat.test%2F" in target
    assert "id_token_hint" not in target  # no token in the browser's URL
    # The IdP session was ended server-side with the refresh token.
    assert len(idp.logout_calls) == 1 and idp.logout_calls[0]["refresh_token"].startswith("refresh-")
    # The cookie is cleared, and a stale copy of it is worthless.
    assert client.get("/api/me").status_code == 401
    client.cookies.set(SESSION_COOKIE, stale_cookie, domain="chat.test")
    assert client.get("/api/me").status_code == 401


def test_logout_survives_an_unreachable_idp(client: TestClient, idp: FakeIdP) -> None:
    sign_in(client, idp)
    idp.unreachable = True
    response = client.post("/auth/logout", headers={"X-CSRF-Protection": "1"})
    assert response.status_code == 200
    # Discovery is cached from the sign-in, so the browser is still sent to the
    # IdP's logout page (it may reach the IdP even when the BFF cannot).
    assert response.json()["redirect_to"].startswith("https://idp.test/realms/test/protocol/openid-connect/logout?")
    assert idp.logout_calls == []  # the server-side call failed; the local logout did not care
    idp.unreachable = False
    assert client.get("/api/me").status_code == 401  # local logout did not depend on the IdP


def test_logout_requires_csrf_header_and_origin(client: TestClient, idp: FakeIdP) -> None:
    sign_in(client, idp)
    assert client.post("/auth/logout").status_code == 403
    assert client.post("/auth/logout", headers={"X-CSRF-Protection": "0"}).status_code == 403
    assert (
        client.post("/auth/logout", headers={"X-CSRF-Protection": "1", "Origin": "https://evil.example"}).status_code
        == 403
    )
    assert client.get("/api/me").status_code == 200  # none of the rejected attempts logged anyone out
    assert client.get("/auth/logout").status_code == 405  # logout is not a GET (not triggerable by an <img>)


def test_session_id_is_not_stored_and_tokens_are_encrypted(
    client: TestClient, idp: FakeIdP, settings, tmp_path
) -> None:
    sign_in(client, idp)
    cookie = client.cookies.get(SESSION_COOKIE)
    assert cookie
    raw = b"".join(p.read_bytes() for p in tmp_path.glob("harness.db*"))
    assert cookie.encode() not in raw  # only its hash is stored
    for fragment in idp.token_fragments():
        assert fragment.encode() not in raw  # tokens are encrypted at rest


def test_a_changed_encryption_key_invalidates_sessions(client: TestClient, idp: FakeIdP, settings, monkeypatch) -> None:
    from cryptography.fernet import Fernet

    from mcp_siebel_harness.crypto import TokenCipher

    sign_in(client, idp)
    client.app.state.auth._cipher = TokenCipher(Fernet.generate_key().decode())  # as after a key rotation
    assert client.get("/api/me").status_code == 401


def test_no_token_in_any_response_cookie_or_log(client: TestClient, idp: FakeIdP, settings, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    seen: list[str] = []

    def record(response) -> None:
        seen.append(response.text)
        seen.append(str(dict(response.headers)))
        seen.extend(response.headers.get_list("set-cookie"))

    record(sign_in(client, idp))
    record(client.get("/api/me"))
    _expire_access_token(client, settings)
    record(client.get("/api/me"))  # includes a refresh
    idp.refuse_refresh = True
    _expire_access_token(client, settings)
    record(client.get("/api/me"))  # includes a failed refresh
    idp.refuse_refresh = False
    sign_in(client, idp)
    record(client.post("/auth/logout", headers={"X-CSRF-Protection": "1"}))
    haystack = "\n".join(seen) + "\n" + caplog.text
    assert idp.issued, "the fake IdP issued tokens"
    for fragment in idp.token_fragments():
        assert fragment not in haystack
    assert "client-secret-for-tests" not in haystack
