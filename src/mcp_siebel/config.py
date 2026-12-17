"""Runtime configuration for the Siebel MCP service.

Sources, highest precedence first: CLI flags (the entry points turn them into
env vars), environment variables (``SIEBEL_`` prefix), ``.env``, the JSON
server config file named by ``SIEBEL_CONFIG`` (or ``--config``), then the
defaults below. The JSON file uses the setting names as keys
(``"http_port": 8201``) plus one ``auth`` section (consumed by
``auth_config.py`` — see docs/configuration.md). It is read once at startup,
never hot-reloaded.
"""

from __future__ import annotations

import json
import os
from typing import Any

from pydantic import AliasChoices, Field, ValidationError, model_validator
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

# Settings that must not come from the JSON file: secrets stay in env vars (or
# a secret store that sets them), so the config file can be shared and diffed.
_SECRET_SETTINGS = frozenset({"api_token", "brave_search_api_key"})


class ConfigFileError(ValueError):
    """The JSON server config file is unreadable or invalid. The message names
    the file and the key."""


def config_file_path() -> str:
    """The consolidated configuration file named by ``SIEBEL_CONFIG`` /
    ``--config`` — one file for the flat settings and the ``auth`` section.
    Empty when no file is configured."""
    return os.environ.get("SIEBEL_CONFIG", "").strip()


def _read_config_file(settings_cls: type[BaseSettings]) -> dict[str, Any]:
    """Load and check the JSON server config file. Keys are setting names;
    keys starting with '_' or '$' are comments and ignored. Unknown keys and
    secrets fail closed, like the auth section. The ``auth`` section is
    accepted here but consumed by ``auth_config.load_auth_config``."""
    path = config_file_path()
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError as exc:
        raise ConfigFileError(f"{path}: not readable: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigFileError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigFileError(f"{path}: must be a JSON object")
    known = set(settings_cls.model_fields)
    values: dict[str, Any] = {}
    for key, value in data.items():
        if key.startswith(("_", "$")):
            continue
        if key == "auth":
            # Not an AppSettings field — validated and consumed by
            # auth_config.load_auth_config from the same file.
            continue
        if key in _SECRET_SETTINGS:
            raise ConfigFileError(f"{path}: '{key}' is a secret; set it as an environment variable instead")
        if key not in known:
            raise ConfigFileError(f"{path}: unknown key '{key}'")
        values[key] = value
    return values


class _JsonConfigFileSource(PydanticBaseSettingsSource):
    """Settings source for the JSON server config file (SIEBEL_CONFIG)."""

    def __init__(self, settings_cls: type[BaseSettings]) -> None:
        super().__init__(settings_cls)
        self._values = _read_config_file(settings_cls)

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return self._values.get(field_name), field_name, False

    def __call__(self) -> dict[str, Any]:
        return dict(self._values)


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SIEBEL_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # Field names are also accepted as population sources (init kwarg or
        # prefix env var) alongside any explicit alias. Without this, an aliased
        # field could only be set via its alias.
        populate_by_name=True,
    )

    # -- Mode -----------------------------------------------------------------
    mcp_mode: str = "standalone"

    # -- Siebel connection ----------------------------------------------------
    base_url: str = ""
    # Alternative to base_url: build from host + scheme
    host: str = ""
    scheme: str = "http"
    sso_header: str = "SBL_USER"
    language_code: str = "ENU"
    # TLS verification for outbound calls to Siebel. Default true (verify the
    # server certificate). Against a self-signed dev Siebel, set SIEBEL_CA_BUNDLE
    # to the CA bundle path (verification stays on, or SIEBEL_VERIFY_TLS=false to
    # disable verification (dev only).
    verify_tls: bool = True
    ca_bundle: str = ""

    # -- Auth probe (standalone) ---------------------------------------------
    # In standalone mode _authenticate probes the SSO identity with a real data
    # query against this business object/component (page_size=1): a 200 means
    # the SSO header is trusted; any error means it isn't. The catalogue
    # (/data/describe) is guest-accessible on some Siebel instances and can't
    # validate the identity, so a data query is required.
    #
    # The probe BO/BC must be (a) REST-enabled and (b) NOT accessible to an
    # unauthenticated/guest identity — a bogus SSO header must yield an error
    # (>=400), not a 200. If it returns 200 for guest (e.g. Account on instances
    # that grant guest read access), the probe can't detect an invalid header
    # and will report success. Override per instance; Account/Account is a
    # reasonable default for standard Siebel sample DBs.
    probe_business_object: str = "Account"
    probe_business_component: str = "Account"

    # -- Siebel tuning --------------------------------------------------------
    default_page_size: int = Field(default=20, ge=1, le=100)
    request_timeout_ms: int = Field(default=30_000, ge=1_000)
    max_concurrent_requests: int = Field(default=5, ge=1)
    max_queue_depth: int = Field(default=50, ge=1)
    aggregate_page_size: int = Field(default=100, ge=1, le=100)
    aggregate_max_pages: int = Field(default=500, ge=1)
    # Upper bound on the bytes returned by download_attachment. A download whose
    # decoded size exceeds this returns metadata only (name, ext, size, id) plus
    # a notice, instead of the base64 body — protecting the MCP response budget.
    # Hard ceiling 25 MiB mirrors Siebel's typical server-side attachment cap.
    attachment_max_bytes: int = Field(default=2_097_152, ge=1, le=26_214_400)
    # Per-call row ceiling for query_all_records (the "scroll all" helper). A
    # caller-supplied max_records is clamped to this, so the caller can ask for
    # fewer rows but never more. Hard ceiling 50k matches the aggregate loop's
    # max (aggregate_max_pages x aggregate_page_size).
    query_max_records: int = Field(default=10_000, ge=1, le=50_000)
    # Cap on the number of Business Objects enumerated by
    # list_rest_enabled_components when no business_object is given. Each BO costs
    # one REST describe call, so this bounds the N+1 worst case.
    discovery_max_business_objects: int = Field(default=100, ge=1, le=500)
    # Siebel workspace whose repository describe_repository reads (repository
    # resource API, /workspace/<name>/Business Component/<bc>/Field).
    repository_workspace: str = "MAIN"
    # First day of the week for calculate_date ("this week", "start of week").
    week_start: str = Field(default="monday", pattern="^(?i)(monday|sunday)$")

    # -- Demo mode ------------------------------------------------------------
    demo_enabled: bool = False

    # -- Session lifetime -----------------------------------------------------
    # Absolute per-session TTL in ms. A session expires this long after its
    # creation (mirrors the fixed Siebel REST session lifetime). Must stay
    # above any caller's session-cache TTL so the caller re-authenticates
    # before this server's session dies.
    session_timeout_ms: int = Field(default=30 * 60 * 1000, ge=60_000)

    # -- Tools ----------------------------------------------------------------
    # Path to an external tool-spec JSON file (name/description/inputSchema per
    # tool). Empty = use the bundled mcp_siebel/specs/tool_specs.json. The
    # registry hot-reloads this file by mtime, so edits take effect on the next
    # tools/list with no restart. Mirrors SIEBEL_SYSTEM_PROMPT_PATH.
    tools_spec_path: str = Field(default="", alias="SIEBEL_TOOLS_SPEC_PATH")

    # Whether to start a watchfiles file watcher that pushes spec changes to the
    # registry as they happen (instead of waiting for the next tools/list). The
    # watcher watches the spec file's directory and filters to the spec path, so
    # an editor's atomic temp-file + rename replace is detected; bursts are
    # debounced (~300 ms). Default true; set false to disable. The lazy mtime
    # check in list_tools() stays as a fallback either way. Python handler
    # modules are NOT watched — a code change still needs a restart; only the
    # JSON spec is hot-reloaded.
    tools_spec_watch: bool = Field(default=True, alias="SIEBEL_TOOLS_SPEC_WATCH")

    # -- Authentication --------------------------------------------------------
    # The Siebel user the server acts as in ``sso_header`` mode (dev only):
    # every session of that mode runs with this development user — no tool
    # takes a username. Env SIEBEL_SSO_DEV_USER; also accepted as a flat key
    # in the config file or in ``.env`` (same precedence as every setting).
    # Required in ``sso_header`` mode; forbidden in ``oauth2`` mode (checked
    # in auth_config.py with the rest of the startup rules).
    sso_dev_user: str = Field(default="", alias="SIEBEL_SSO_DEV_USER")

    # -- HTTP listener (mcp-siebel-http only) ----------------------------------
    # Bind address and port of the HTTP server. Defaults keep the 0.2.2
    # behaviour (all interfaces, 8201). Behind an edge, bind to the one
    # interface the edge reaches (e.g. 127.0.0.1, or the WSL vEthernet address
    # when the edge runs in a container) so nothing else can bypass it.
    # CLI alternative: mcp-siebel-http --host <addr> --port <n>.
    http_host: str = Field(default="0.0.0.0", alias="SIEBEL_HTTP_HOST")
    http_port: int = Field(default=8201, ge=1, le=65535, alias="SIEBEL_HTTP_PORT")

    # -- Health endpoint --------------------------------------------------------
    # private: GET /health shows its detail (auth mode, environment, sessions,
    # spec path) only to loopback callers or holders of MCP_API_TOKEN; everyone
    # else gets {"status": "ok"}. public: detail for everyone (0.2.3 behaviour).
    health_detail: str = Field(default="private", pattern="^(private|public)$")

    # -- External services ----------------------------------------------------
    # HTTP timeout for web_search (Brave Search API), separate from Siebel's.
    web_search_timeout_ms: int = Field(default=20_000, ge=1_000)

    # -- Secrets (prefixed to stay consistent with SIEBEL_ namespace) ---------
    brave_search_api_key: str = ""
    # Bearer token guarding the HTTP/SSE server. Accepts both MCP_API_TOKEN
    # (the documented name) and SIEBEL_API_TOKEN (the prefixed form) so existing
    # deployments keep working. Empty = no auth (server is open; a startup
    # warning is logged).
    api_token: str = Field(
        default="",
        validation_alias=AliasChoices("MCP_API_TOKEN", "SIEBEL_API_TOKEN"),
    )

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

    @model_validator(mode="after")
    def _compose_url(self) -> AppSettings:
        """If base_url is empty and SIEBEL_HOST is set, build the URL from host+scheme."""
        if self.base_url or not self.host:
            return self
        host = self.host.rstrip("/")
        if "://" in host:
            url = host if host.endswith("/siebel/v1.0") else f"{host}/siebel/v1.0"
        else:
            suffix = "" if host.endswith("/siebel/v1.0") else "/siebel/v1.0"
            url = f"{self.scheme}://{host}{suffix}"
        self.base_url = url
        return self


def load_settings() -> AppSettings:
    """Build the settings. A bad value raises ConfigFileError naming the
    setting, and the config file when one is in use."""
    try:
        return AppSettings()
    except ValidationError as exc:
        where = f"{config_file_path()}: " if config_file_path() else ""
        problems = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())
        raise ConfigFileError(f"{where}invalid setting(s): {problems}") from exc
