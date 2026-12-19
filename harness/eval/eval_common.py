"""Shared helpers of the stdlib-only evaluation scripts (``siebel_truth.py``,
``tool_smoke.py``): configuration from the environment, a token for a test
user from the ``eval-direct`` client, and a small MCP-over-HTTP session.

stdlib only on purpose: the scripts run on the host *and* in a throwaway
container on the stack's network (``make eval-tools``) — the Siebel mock is
reachable only there.

``eval-direct`` exists in the example realm only (direct access grants on).
It must never exist in a customer realm; against a customer's Siebel, take
the tokens another way.
"""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

_HARNESS = Path(__file__).resolve().parent.parent  # harness/ (just "/" inside the eval container)


def env(name: str, default: str) -> str:
    """An environment value; empty counts as unset (``.env`` files carry empty keys)."""
    return os.environ.get(name) or default


ISSUER = env("IDP_ISSUER", "https://auth.localhost/realms/siebel-example")
MCP_URL = env("MCP_AUDIENCE", "https://mcp.localhost/mcp")
# The Siebel REST base the *truth* is read from. Default: the mock behind
# Traefik's internal entrypoint (reachable from inside the stack only).
SIEBEL_URL = env("EVAL_SIEBEL_URL", "https://siebel.localhost:8444/siebel/v1.0")


def ssl_context() -> ssl.SSLContext:
    for candidate in (os.environ.get("SSL_CERT_FILE"), str(_HARNESS / "deploy/certs/rootCA.pem")):
        if candidate and Path(candidate).is_file():
            return ssl.create_default_context(cafile=candidate)
    return ssl.create_default_context()


CTX = ssl_context()


def user_token(user: str) -> str:
    """Access token for a sample user through ``eval-direct`` (password grant)."""
    password, secret = os.environ.get("KC_SAMPLE_PASSWORD", ""), os.environ.get("EVAL_DIRECT_SECRET", "")
    if not (password and secret):
        raise SystemExit("set KC_SAMPLE_PASSWORD and EVAL_DIRECT_SECRET (harness/deploy/.env)")
    data = urllib.parse.urlencode(
        {"grant_type": "password", "client_id": "eval-direct", "client_secret": secret,
         "username": user, "password": password}
    ).encode()
    request = urllib.request.Request(f"{ISSUER}/protocol/openid-connect/token", data=data)
    try:
        with urllib.request.urlopen(request, context=CTX, timeout=30) as response:
            return json.load(response)["access_token"]
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"token request for {user} failed: {exc.code} {exc.read()[:200]!r}") from exc


class McpSession:
    """One MCP session over Streamable HTTP, as one user."""

    def __init__(self, token: str, url: str = MCP_URL) -> None:
        self.url, self.token, self.session_id, self._id = url, token, "", 0

    def _post(self, payload: dict[str, Any]) -> tuple[int, dict[str, str], str]:
        headers = {
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18",
        }
        if self.session_id:
            headers["MCP-Session-Id"] = self.session_id
        request = urllib.request.Request(self.url, data=json.dumps(payload).encode(), headers=headers)
        try:
            with urllib.request.urlopen(request, context=CTX, timeout=60) as response:
                return response.status, dict(response.headers), response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read().decode("utf-8", "replace")

    @staticmethod
    def _message(body: str) -> dict[str, Any]:
        for line in body.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
        return json.loads(body) if body.strip().startswith("{") else {}

    def request(self, method: str, params: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        self._id += 1
        status, headers, body = self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}})
        for key, value in headers.items():
            if key.lower() == "mcp-session-id":
                self.session_id = value
        return status, self._message(body)

    def initialize(self) -> tuple[int, dict[str, Any]]:
        status, message = self.request("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "harness-eval", "version": "0.1"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return status, message

    def tools(self) -> list[dict[str, Any]]:
        return self.request("tools/list")[1].get("result", {}).get("tools", [])

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[bool, str]:
        """(ok, text): ok is False for ``isError`` results and for JSON-RPC errors."""
        _, message = self.request("tools/call", {"name": name, "arguments": arguments})
        if "error" in message:
            return False, str(message["error"].get("message", message["error"]))
        result = message.get("result", {})
        text = "".join(part.get("text", "") for part in result.get("content", []))
        return not result.get("isError", False), text
