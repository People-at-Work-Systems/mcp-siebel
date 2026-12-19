"""Runtime configuration for the harness.

One JSON file named by ``HARNESS_CONFIG`` (or the ``--config`` CLI flag of the
future entry point), plus environment overrides (``HARNESS_`` prefix, sections
addressed with a double underscore, e.g. ``HARNESS_LLM__MODEL``). Precedence:
environment variables > ``.env`` > JSON file > defaults — mirroring the
server's approach (``mcp_siebel.config``), read once at startup, never
hot-reloaded.

Secrets never live in the file: every secret is referenced by the *name* of an
environment variable (``oidc.client_secret_env``, ``llm.api_key_env``,
``storage.encryption_key_env``), and a key that looks like a secret value
rather than a name fails startup with the file and key named.
"""

from __future__ import annotations

import json
import os
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict


class HarnessConfigError(ValueError):
    """The JSON harness config file is unreadable or invalid. The message names
    the file and the key."""


def config_file_path() -> str:
    """The JSON configuration file named by ``HARNESS_CONFIG``. Empty when no
    file is configured."""
    return os.environ.get("HARNESS_CONFIG", "").strip()


def _is_secret_key(name: str) -> bool:
    """True when a key name looks like a secret *value* rather than the *name*
    of an environment variable (``*_env``). Secrets stay in the environment;
    the file only ever points at them. Exact names and suffixes only — a
    substring test would flag ``max_tokens``."""
    lowered = name.lower()
    if lowered.endswith("_env"):
        return False
    exact = ("secret", "token", "password", "api_key", "credential", "key")
    suffixes = ("_secret", "_token", "_password", "_api_key", "_credential", "_key")
    return lowered in exact or lowered.endswith(suffixes)


def _walk_for_secrets(value: Any, path: str, path_so_far: tuple[str, ...]) -> None:
    if isinstance(value, dict):
        for key, inner in value.items():
            if key.startswith(("_", "$")):
                continue
            if _is_secret_key(key):
                where = ".".join(path_so_far + (key,))
                raise HarnessConfigError(
                    f"{path}: '{where}' looks like a secret; set it as an environment variable "
                    "and name the variable in the '*_env' key"
                )
            _walk_for_secrets(inner, path, path_so_far + (key,))


def _read_config_file(settings_cls: type[BaseSettings]) -> dict[str, Any]:
    """Load and check the JSON harness config file. Keys starting with ``_`` or
    ``$`` are comments and ignored; any key that looks like a secret value fails
    closed, and so does an unknown top-level key. Section contents are
    validated by the pydantic models (unknown keys inside a section fail
    there, with the path in the error)."""
    path = config_file_path()
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError as exc:
        raise HarnessConfigError(f"{path}: not readable: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise HarnessConfigError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise HarnessConfigError(f"{path}: must be a JSON object")
    _walk_for_secrets(data, path, ())
    known = set(settings_cls.model_fields)
    for key in data:
        if key.startswith(("_", "$")):
            continue
        if key not in known:
            raise HarnessConfigError(f"{path}: unknown key '{key}'")
    return data


class _JsonConfigFileSource(PydanticBaseSettingsSource):
    """Settings source for the JSON harness config file (HARNESS_CONFIG)."""

    def __init__(self, settings_cls: type[BaseSettings]) -> None:
        super().__init__(settings_cls)
        self._values = _read_config_file(settings_cls)

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return self._values.get(field_name), field_name, False

    def __call__(self) -> dict[str, Any]:
        return dict(self._values)


# -- Section models (every section forbids unknown keys — fail closed) --------


class OidcConfig(BaseModel):
    """The OIDC provider the harness signs people in with (BFF: a confidential
    client; tokens stay server-side)."""

    model_config = ConfigDict(extra="forbid")

    issuer: str = ""
    client_id: str = ""
    # Name of the environment variable holding the client secret (never the
    # secret itself).
    client_secret_env: str = "HARNESS_OAUTH_CLIENT_SECRET"
    scopes: list[str] = Field(default=["openid", "profile", "mcp:siebel"])
    # Where the harness roles (siebel-reader, siebel-writer, harness-admin)
    # live in the access token. A dot path into the claims.
    role_claim: str = "realm_access.roles"
    # The access-token claim carrying the Siebel login (shown in /api/me; the
    # authoritative login is what mcp-siebel resolves from the same claim).
    login_claim: str = "siebel_user"


class McpConfig(BaseModel):
    """The mcp-siebel endpoint the harness calls over Streamable HTTP."""

    model_config = ConfigDict(extra="forbid")

    url: str = "https://mcp.localhost/mcp"
    ca_bundle: str = ""


class LlmConfig(BaseModel):
    """The LLM provider (OpenAI-compatible /chat/completions or the Anthropic
    Messages API), selectable by configuration."""

    model_config = ConfigDict(extra="forbid")

    provider: Literal["openai_compat", "anthropic"] = "openai_compat"
    base_url: str = ""
    model: str = ""
    # Name of the environment variable holding the API key.
    api_key_env: str = "HARNESS_LLM_API_KEY"
    max_tokens: int = Field(default=4096, ge=1)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)


class RolePolicy(BaseModel):
    """Which tools a role may use: annotations (``read_only``, ``write``,
    ``destructive``) and/or explicit tool names. ``deny`` wins over ``allow``."""

    model_config = ConfigDict(extra="forbid")

    allow: list[str] = Field(default=[])
    deny: list[str] = Field(default=[])


def _default_roles() -> dict[str, RolePolicy]:
    """The default role-to-tool policy (PLAN.md section 8.5): reader sees
    read-only tools; writer additionally the write tools (destructive only
    when explicitly listed); admin has the audit view (UI-side) and the
    read-only tools."""
    return {
        "siebel-reader": RolePolicy(allow=["read_only"]),
        "siebel-writer": RolePolicy(allow=["read_only", "write"]),
        "harness-admin": RolePolicy(allow=["read_only"]),
    }


class TopicFilterConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # rules: keyword/regex lists decide allow/block/unsure; rules+llm: "unsure"
    # cases go to a short classification call (fixed prompt, user message only);
    # off: no topic filter.
    mode: Literal["rules", "rules+llm", "off"] = "rules"
    # Path to the rules file (allowed/blocked topic lists, EN/DE). Empty = the
    # bundled default.
    rules_path: str = ""
    # The model used for classification in rules+llm mode (same provider as
    # the chat LLM).
    classifier_model: str = ""


class LimitsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_tool_rounds: int = Field(default=15, ge=1)
    requests_per_minute_per_user: int = Field(default=20, ge=1)
    max_message_chars: int = Field(default=8_000, ge=1)
    max_tool_result_chars: int = Field(default=20_000, ge=1)


class GuardrailsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Path of the harness system prompt, placed after the server's
    # instructions (it cannot remove server rules). Empty = the bundled
    # default in prompts/.
    system_prompt_path: str = ""
    roles: dict[str, RolePolicy] = Field(default_factory=_default_roles)
    # The role that may open the audit view (/api/admin/audit). Not a tool
    # policy: it grants no Siebel access.
    admin_role: str = "harness-admin"
    topic_filter: TopicFilterConfig = Field(default_factory=TopicFilterConfig)
    limits: LimitsConfig = Field(default_factory=LimitsConfig)


class AuditConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    retention_days: int = Field(default=90, ge=1)


class StorageConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sqlite_path: str = "harness.db"
    # Name of the environment variable holding the key that encrypts stored
    # tokens at rest (Fernet key).
    encryption_key_env: str = "HARNESS_ENCRYPTION_KEY"


class SessionConfig(BaseModel):
    """Lifetimes of the harness's own browser session (the cookie), separate
    from the IdP's token lifetimes — the access token is refreshed behind the
    session; the session ends when it idles out, reaches its absolute limit,
    or the refresh is refused by the IdP."""

    model_config = ConfigDict(extra="forbid")

    idle_timeout_minutes: int = Field(default=60, ge=1)
    absolute_timeout_hours: int = Field(default=12, ge=1)


class UiConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_language: Literal["en", "de"] = "en"
    # Directory of the built UI (the Next.js static export) served at "/".
    # Empty = no UI mount (API only).
    static_dir: str = ""


class HarnessSettings(BaseSettings):
    """The whole harness configuration. Every field is a section; the JSON
    file uses the same names. Environment overrides use the ``HARNESS_``
    prefix with ``__`` between section and key (``HARNESS_LLM__MODEL``)."""

    model_config = SettingsConfigDict(
        env_prefix="HARNESS_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # Absolute public base URL of the harness (e.g. https://chat.localhost) —
    # used to build redirect URIs.
    public_base_url: str = ""
    oidc: OidcConfig = Field(default_factory=OidcConfig)
    mcp: McpConfig = Field(default_factory=McpConfig)
    llm: LlmConfig = Field(default_factory=LlmConfig)
    guardrails: GuardrailsConfig = Field(default_factory=GuardrailsConfig)
    audit: AuditConfig = Field(default_factory=AuditConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    session: SessionConfig = Field(default_factory=SessionConfig)
    ui: UiConfig = Field(default_factory=UiConfig)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Env (and .env) override the JSON file; the file overrides defaults.
        return (init_settings, env_settings, dotenv_settings, _JsonConfigFileSource(settings_cls), file_secret_settings)


def validate_for_serving(settings: HarnessSettings) -> None:
    """Startup checks for a running harness (not for the app factory, which
    tests build with partial settings): the sign-in cannot work without these,
    so a missing value aborts startup instead of failing at the first login."""
    missing = [
        name
        for name, value in (
            ("public_base_url", settings.public_base_url),
            ("oidc.issuer", settings.oidc.issuer),
            ("oidc.client_id", settings.oidc.client_id),
            ("llm.model", settings.llm.model),
        )
        if not value
    ]
    # Anthropic has a default endpoint; an OpenAI-compatible one does not.
    if settings.llm.provider == "openai_compat" and not settings.llm.base_url:
        missing.append("llm.base_url")
    if missing:
        raise HarnessConfigError(f"missing required setting(s): {', '.join(missing)}")
    if not settings.public_base_url.startswith("https://"):
        # The session cookie is Secure and __Host--prefixed; browsers only
        # keep it over HTTPS.
        raise HarnessConfigError("public_base_url must be an https:// URL (the session cookie is Secure)")


def load_settings() -> HarnessSettings:
    """Build the settings. A bad value raises HarnessConfigError naming the
    setting path, and the config file when one is in use."""
    try:
        return HarnessSettings()
    except ValidationError as exc:
        where = f"{config_file_path()}: " if config_file_path() else ""
        problems = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())
        raise HarnessConfigError(f"{where}invalid setting(s): {problems}") from exc
