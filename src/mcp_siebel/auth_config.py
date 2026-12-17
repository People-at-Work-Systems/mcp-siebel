"""Authentication configuration — the ``auth`` section of the consolidated
configuration file (``SIEBEL_CONFIG``, see ``config.py``).

Two Siebel-side auth modes:

* ``sso_header`` — the trusted-header behaviour for development and test. The
  server sends the configured development user (``SIEBEL_SSO_DEV_USER``) in a
  header Siebel accepts without verifying it against an IdP. ``dev`` only; a
  ``prod`` configuration with this mode refuses to start.
* ``oauth2`` — every request must carry the user's OAuth2 access token,
  forwarded by the organization's OAuth edge and verified by this server. The
  server obtains a per-user Siebel token (token exchange at the IdP, or the
  edge-issued token forwarded) and every downstream Siebel call runs as that
  person. Allowed in ``dev`` and ``prod``; never available on the stdio
  transport.

The ``auth`` section is read **once at startup** and never hot-reloaded — a
mode change at runtime would be a security risk. Unknown fields are an error.
Secrets are referenced by environment-variable name (``client_secret_env``),
never stored in the file; every error message names a field path, never a
value. Without a file (or without an ``auth`` section) the default is
``{"environment": "dev", "mode": "sso_header"}`` and the dev-user rule applies.

This module is dependency-light (pydantic only — no FastAPI, no jwt) so the
stdio entry point can load it to refuse an ``oauth2`` config without pulling
the ``[http]`` extra.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator

from .config import AppSettings, config_file_path

log = logging.getLogger("mcp-siebel")

Transport = Literal["stdio", "http"]


class AuthConfigError(Exception):
    """Raised when the auth config is unusable — the process must not start."""


class SsoHeaderConfig(BaseModel):
    """Trusted-header mode (development and test only)."""

    model_config = ConfigDict(extra="forbid")

    # The header the development user is sent in. Siebel does not verify it
    # against an IdP — anyone who can reach a Siebel endpoint that trusts it
    # can act as any user, which is why this mode is refused outside ``dev``.
    header_name: str = "SBL_USER"


class InboundConfig(BaseModel):
    """Verification of the edge-forwarded access token on the MCP surface."""

    model_config = ConfigDict(extra="forbid")

    # "Authorization" (Bearer) or the name of a forwarding header whose raw
    # value is the token.
    token_header: str = "Authorization"
    # The audience this server accepts; ID tokens and other audiences are rejected.
    audience: str
    required_scopes: list[str] = Field(default_factory=list)
    clock_skew_seconds: int = Field(default=30, ge=0)
    jwks_cache_seconds: int = Field(default=300, ge=1)
    # RFC 9728 protected-resource metadata (turned off when the edge handles
    # MCP authorization itself).
    publish_resource_metadata: bool = True


class DownstreamConfig(BaseModel):
    """How the per-user Siebel token is obtained."""

    model_config = ConfigDict(extra="forbid")

    # No default: the deployment must choose (open decision E1).
    strategy: Literal["token_exchange", "forward"]
    client_id: str | None = None
    # Name of the env var holding the confidential client's secret — never the
    # secret itself.
    client_secret_env: str | None = None
    # The audience the Siebel token is exchanged for (token_exchange) or that
    # the forwarded token must contain (forward).
    audience: str

    @model_validator(mode="after")
    def _exchange_needs_client_credentials(self) -> DownstreamConfig:
        if self.strategy == "token_exchange":
            if not self.client_id:
                raise ValueError("oauth2.downstream.strategy='token_exchange' requires oauth2.downstream.client_id")
            if not self.client_secret_env:
                raise ValueError(
                    "oauth2.downstream.strategy='token_exchange' requires oauth2.downstream.client_secret_env"
                )
        return self


class IdentityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Claim used for display and self-lookup only — which Siebel user acts is
    # decided by Siebel from the introspected token, never by this claim.
    login_claim: str = "preferred_username"
    # Optional "module:attr" Python path to a host-supplied inbound identity
    # resolver (resolved and validated by the HTTP server, not here).
    resolver: str = ""


class OAuth2Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    issuer: str
    inbound: InboundConfig
    downstream: DownstreamConfig
    identity: IdentityConfig = Field(default_factory=IdentityConfig)

    @property
    def jwks_url(self) -> str:
        """Keycloak-convention JWKS endpoint of the issuer."""
        return f"{self.issuer.rstrip('/')}/protocol/openid-connect/certs"

    @property
    def token_endpoint(self) -> str:
        """Keycloak-convention token endpoint of the issuer."""
        return f"{self.issuer.rstrip('/')}/protocol/openid-connect/token"


class AuthConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    environment: Literal["dev", "prod"]
    mode: Literal["sso_header", "oauth2"]
    sso_header: SsoHeaderConfig | None = None
    oauth2: OAuth2Config | None = None

    @model_validator(mode="after")
    def _block_matches_mode(self) -> AuthConfig:
        if self.mode == "sso_header":
            if self.sso_header is None:
                raise ValueError("mode 'sso_header' requires the 'sso_header' block")
            if self.oauth2 is not None:
                raise ValueError("mode 'sso_header' must not carry an 'oauth2' block")
        else:
            if self.oauth2 is None:
                raise ValueError("mode 'oauth2' requires the 'oauth2' block")
            if self.sso_header is not None:
                raise ValueError("mode 'oauth2' must not carry an 'sso_header' block")
        return self


@dataclass(frozen=True)
class AuthRuntime:
    """The parsed config plus its resolved secret, handed to the transports.

    ``client_secret`` is only set for ``token_exchange``; it is a ``SecretStr``
    so no repr/log path can print it. It lives in memory only.
    """

    config: AuthConfig
    client_secret: SecretStr | None = None

    @property
    def mode(self) -> str:
        return self.config.mode

    @property
    def environment(self) -> str:
        return self.config.environment


def _format_validation_error(exc: ValidationError) -> str:
    """Render a pydantic ValidationError as field-path → message lines.

    Only ``loc`` and ``msg`` are rendered — never the rejected input value —
    so a secret that failed validation cannot leak into the message."""
    lines = []
    for error in exc.errors():
        loc = ".".join(str(part) for part in error["loc"]) or "<root>"
        lines.append(f"  {loc}: {error['msg']}")
    return "\n".join(lines)


def _default_runtime() -> AuthRuntime:
    """The no-file default: sso_header mode, treated as dev. The dev-user
    startup rule still applies — without ``SIEBEL_SSO_DEV_USER`` the server
    refuses to start."""
    return AuthRuntime(
        config=AuthConfig(
            version=1,
            environment="dev",
            mode="sso_header",
            sso_header=SsoHeaderConfig(),
        )
    )


def _resolve_client_secret(config: AuthConfig, path: str) -> SecretStr | None:
    oauth2 = config.oauth2
    if oauth2 is None or oauth2.downstream.strategy != "token_exchange":
        return None
    env_name = oauth2.downstream.client_secret_env or ""
    value = os.environ.get(env_name, "")
    if not value:
        raise AuthConfigError(
            f"oauth2.downstream.client_secret_env: environment variable {env_name!r} "
            f"is not set or empty (config {path!r})"
        )
    return SecretStr(value)


def _require_https(url: str, field: str, path: str) -> None:
    if not url.startswith("https://"):
        raise AuthConfigError(
            f"{field} must be an https URL in mode 'oauth2' "
            f"(got a non-https value; auth config {path!r})"
        )


def _apply_startup_rules(config: AuthConfig, settings: AppSettings, transport: Transport, path: str) -> None:
    """Fail-closed startup rules from the deployment contract.

    Every refusal names the offending field path; warnings explain what the
    operator must know. Raises ``AuthConfigError`` for any unsafe combination.
    ``path`` is the consolidated configuration file (or a stand-in label when
    none is configured).
    """
    if config.mode == "sso_header":
        if config.environment == "prod":
            raise AuthConfigError(
                "environment 'prod' with mode 'sso_header' is not allowed — the SSO header trusts a "
                "caller-supplied username; use mode 'oauth2' (config "
                f"{path!r}, fields environment/mode)"
            )
        if not settings.sso_dev_user:
            raise AuthConfigError(
                "mode 'sso_header' requires the development user — set SIEBEL_SSO_DEV_USER "
                "(environment, .env, or the 'sso_dev_user' key of the config file "
                f"{path!r}). It names the Siebel user this server acts as in dev; no tool takes a username."
            )
        return

    # -- mode == "oauth2" ----------------------------------------------------
    if settings.sso_dev_user:
        raise AuthConfigError(
            "SIEBEL_SSO_DEV_USER is set but the mode is 'oauth2' — the development user belongs to "
            f"'sso_header' mode; remove it (config {path!r})"
        )
    oauth2 = config.oauth2
    assert oauth2 is not None  # guarded by the AuthConfig model validator
    # The MCP audience must be an absolute URL: it is compared against the
    # token's RFC 8707 resource / aud as a URL (and published in RFC 9728
    # metadata), so a bare string audience could never match.
    try:
        AnyHttpUrl(oauth2.inbound.audience)
    except ValidationError as exc:
        raise AuthConfigError(
            f"oauth2.inbound.audience must be an absolute http(s) URL (config {path!r}): {exc.error_count()} "
            "validation issue(s)"
        ) from exc
    _require_https(oauth2.issuer, "oauth2.issuer", path)
    _require_https(oauth2.token_endpoint, "oauth2 token endpoint (derived from oauth2.issuer)", path)
    if settings.base_url and not settings.base_url.startswith("https://"):
        raise AuthConfigError(
            f"SIEBEL_BASE_URL must be an https URL in mode 'oauth2' (config {path!r})"
        )
    if settings.verify_tls is False:
        if config.environment == "prod":
            raise AuthConfigError(
                "SIEBEL_VERIFY_TLS=false is not allowed in mode 'oauth2' with environment 'prod' "
                f"(config {path!r})"
            )
        log.warning(
            "SIEBEL_VERIFY_TLS=false in mode 'oauth2' — TLS verification is disabled; "
            "use SIEBEL_CA_BUNDLE with verification on instead (dev only)"
        )
    if settings.demo_enabled:
        raise AuthConfigError(
            f"SIEBEL_DEMO_ENABLED=true is not compatible with mode 'oauth2' (config {path!r})"
        )
    if transport == "stdio":
        raise AuthConfigError(
            "mode 'oauth2' is not available on the stdio transport — stdio is a development/test "
            "transport using the SSO header; run mcp-siebel-http behind the OAuth edge instead "
            f"(config {path!r})"
        )
    if settings.api_token:
        log.warning(
            "MCP_API_TOKEN/SIEBEL_API_TOKEN is set but mode is 'oauth2' — it guards no tool or "
            "MCP route (the verified access token decides who may call); /health and /metrics "
            "still accept it to show their detail"
        )
    if config.environment == "prod" and oauth2.downstream.strategy == "forward":
        log.warning(
            "oauth2.downstream.strategy='forward' in environment 'prod': one token is valid for two "
            "targets (MCP and Siebel) — the weaker separation. See docs/deployment-edge.md and the "
            "operations handbook before using it in production"
        )


def load_auth_config(settings: AppSettings, *, transport: Transport = "http") -> AuthRuntime:
    """Load and validate the ``auth`` section of the consolidated config file
    (``SIEBEL_CONFIG``); refuse to return on an unsafe state.

    Without a file — or a file without an ``auth`` section — the default is
    ``sso_header`` treated as ``dev``, and the dev-user rule applies (the
    server refuses to start without ``SIEBEL_SSO_DEV_USER``). With a section,
    it is parsed once (unknown fields are errors), the ``client_secret_env``
    secret is resolved from the environment, and the fail-closed startup rules
    are applied.
    """
    path = config_file_path()
    auth_section: Any = None
    if path:
        try:
            raw: Any = json.loads(Path(path).read_text(encoding="utf-8"))
        except OSError as exc:
            raise AuthConfigError(f"config file not readable ({path!r}): {exc}") from exc
        except json.JSONDecodeError as exc:
            raise AuthConfigError(f"config file is not valid JSON ({path!r}): {exc}") from exc
        if not isinstance(raw, dict):
            raise AuthConfigError(f"config file must contain a JSON object ({path!r})")
        auth_section = raw.get("auth")
        if auth_section is not None:
            if not isinstance(auth_section, dict):
                raise AuthConfigError(f"the 'auth' section must be a JSON object (config {path!r})")
            # "$schema" is an editor aid, not configuration.
            auth_section.pop("$schema", None)
    if auth_section is None:
        config = _default_runtime().config
    else:
        try:
            config = AuthConfig.model_validate(auth_section)
        except ValidationError as exc:
            raise AuthConfigError(
                f"invalid 'auth' section (config {path!r}):\n{_format_validation_error(exc)}"
            ) from exc
    client_secret = None
    # Startup rules first (mode/transport/TLS shape), then the secret: a config
    # that is structurally unsafe must not get as far as touching secrets.
    _apply_startup_rules(config, settings, transport, path or "no config file")
    if config.mode == "oauth2":
        client_secret = _resolve_client_secret(config, path or "no config file")
    return AuthRuntime(config=config, client_secret=client_secret)
