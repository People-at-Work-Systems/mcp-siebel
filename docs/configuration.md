# Server configuration

mcp-siebel is configured by **one JSON file** plus environment variables.
The file is named by `SIEBEL_CONFIG` or `mcp-siebel-http --config <path>`; it
holds every operator-facing setting — the flat `AppSettings` keys and one
`auth` section for the Siebel-side authentication mode. It is read **once at
startup** and never hot-reloaded — a mode change at runtime would be a
security risk.

Each setting can come from more than one place. When it does, the first entry
in this list wins:

1. **CLI flag** (`mcp-siebel-http --host/--port/--config`; the flags set env
   variables).
2. **Environment variable** (`SIEBEL_` prefix, or the alias in the table).
3. **`.env` file** in the working directory.
4. **The JSON config file** (`SIEBEL_CONFIG`).
5. The default.

The flat keys are the setting names as in the "JSON key" column
(`"http_port": 8201`). Keys starting with `_` or `$` are comments and are
ignored. An unknown key, a value outside its range, an unreadable file or a
non-object stops startup with `config error: <path>: ...`. Secrets are
refused in the file and must come from the environment.

Both transports read the same settings. The tool spec (`tools_spec_path`) is
the one exception to "nothing hot-reloads": its *content* is hot-reloaded,
but its path is not.

Validate a file against the shipped schema
(`src/mcp_siebel/specs/config.schema.json`, referenced through `"$schema"`);
it is generated from the models with
`uv run python dev/generate_config_schema.py`, and a test keeps it in sync.
[`config.dev.example.json`](../config.dev.example.json) and
[`config.prod.example.json`](../config.prod.example.json) are complete,
commented examples.

## Parameters

"Who" is the operator for all of them. Tool authors work in the tool spec,
not here.

### Listener (HTTP transport only)

| JSON key | Env var | CLI flag | Default | Range | Notes |
|---|---|---|---|---|---|
| `http_host` | `SIEBEL_HTTP_HOST` | `--host` | `0.0.0.0` | any bind address | Behind an edge, bind to the interface only the edge reaches. |
| `http_port` | `SIEBEL_HTTP_PORT` | `--port` | `8201` | 1 to 65535 | |
| `health_detail` | `SIEBEL_HEALTH_DETAIL` | | `private` | `private`, `public` | `private`: `/health` shows detail only to loopback or `MCP_API_TOKEN` callers — and `/metrics` follows the same rule (loopback or token, 403 for everyone else). Do not publish `/health` or `/metrics` through a proxy on the same host without `X-Forwarded-For` — the proxy's loopback address would unlock them for everyone. |

### Siebel connection

| JSON key | Env var | Default | Range | Notes |
|---|---|---|---|---|
| `base_url` | `SIEBEL_BASE_URL` | empty | URL | e.g. `https://siebel.example.com/siebel/v1.0`. Required unless `host` is set. |
| `host` | `SIEBEL_HOST` | empty | host[:port] | Alternative to `base_url`. |
| `scheme` | `SIEBEL_SCHEME` | `http` | `http`, `https` | Only used with `host`. |
| `verify_tls` | `SIEBEL_VERIFY_TLS` | `true` | bool | `false` is for development only; refused in `prod` with `oauth2`. |
| `ca_bundle` | `SIEBEL_CA_BUNDLE` | empty (OS roots) | file path | Overrides `verify_tls` when set. |
| `language_code` | `SIEBEL_LANGUAGE_CODE` | `ENU` | Siebel language code | |
| `repository_workspace` | `SIEBEL_REPOSITORY_WORKSPACE` | `MAIN` | workspace name | Workspace `describe_repository` reads. |

### Sessions and demo mode

| JSON key | Env var | Default | Range | Notes |
|---|---|---|---|---|
| `sso_dev_user` | `SIEBEL_SSO_DEV_USER` | empty | Siebel login | The development user of `sso_header` mode. **Required there, refused in `oauth2` mode.** |
| `session_timeout_ms` | `SIEBEL_SESSION_TIMEOUT_MS` | `1800000` | >= 60000 | Absolute session TTL; an expired caller is transparently re-created. |
| `demo_enabled` | `SIEBEL_DEMO_ENABLED` | `false` | bool | Sample data, no Siebel I/O; refused with `oauth2`. |

### Limits and tuning

| JSON key | Env var | Default | Range | Notes |
|---|---|---|---|---|
| `default_page_size` | `SIEBEL_DEFAULT_PAGE_SIZE` | `20` | 1 to 100 | Used when a query call gives no `page_size`. |
| `request_timeout_ms` | `SIEBEL_REQUEST_TIMEOUT_MS` | `30000` | >= 1000 | Per Siebel REST call. |
| `max_concurrent_requests` | `SIEBEL_MAX_CONCURRENT_REQUESTS` | `5` | >= 1 | Outbound Siebel calls in flight. |
| `max_queue_depth` | `SIEBEL_MAX_QUEUE_DEPTH` | `50` | >= 1 | Calls queued past the concurrency cap. |
| `aggregate_page_size` | `SIEBEL_AGGREGATE_PAGE_SIZE` | `100` | 1 to 100 | Page size of the aggregate loop. |
| `aggregate_max_pages` | `SIEBEL_AGGREGATE_MAX_PAGES` | `500` | >= 1 | |
| `query_max_records` | `SIEBEL_QUERY_MAX_RECORDS` | `10000` | 1 to 50000 | Ceiling for `query_all_records`. |
| `discovery_max_business_objects` | `SIEBEL_DISCOVERY_MAX_BUSINESS_OBJECTS` | `100` | 1 to 500 | BOs enumerated by `list_rest_enabled_components`. |
| `attachment_max_bytes` | `SIEBEL_ATTACHMENT_MAX_BYTES` | `2097152` | 1 to 26214400 | Larger downloads return metadata only. |
| `week_start` | `SIEBEL_WEEK_START` | `monday` | `monday`, `sunday` | First day of week for `calculate_date`. |
| `web_search_timeout_ms` | `SIEBEL_WEB_SEARCH_TIMEOUT_MS` | `20000` | >= 1000 | Brave Search calls, separate from Siebel's timeout. |

### Tools

| JSON key | Env var | Default | Range | Notes |
|---|---|---|---|---|
| `tools_spec_path` | `SIEBEL_TOOLS_SPEC_PATH` | empty (bundled spec) | file path | Content is hot-reloaded. |
| `tools_spec_watch` | `SIEBEL_TOOLS_SPEC_WATCH` | `true` | bool | `false` falls back to the mtime check. |

### Secrets (environment only, refused in the JSON file)

| Setting | Env var | Notes |
|---|---|---|
| `api_token` | `MCP_API_TOKEN` (alias `SIEBEL_API_TOKEN`) | Bearer guard on the HTTP server in `sso_header` mode. In `oauth2` mode it guards no tool or MCP route; `/health` and `/metrics` still accept it to show their detail. |
| `brave_search_api_key` | `SIEBEL_BRAVE_SEARCH_API_KEY` | `web_search` only. |
| (by name from the auth section) | `SIEBEL_OAUTH_CLIENT_SECRET` | Named by `auth.oauth2.downstream.client_secret_env`. |

### Not settings, but read from the environment

| Env var | Notes |
|---|---|
| `SIEBEL_CONFIG` | Path of the JSON config file itself. |
| `SIEBEL_SYSTEM_PROMPT_PATH` | System prompt override, read once at startup by `system_prompt.py`. The server appends its guardrail sections either way. |

## The `auth` section

The `auth` section selects how mcp-siebel authenticates to Siebel. Unknown
fields are an error. Every startup rule below is fail-closed: an unsafe
combination refuses to start, not warn-and-run. Without a file — or a file
without an `auth` section — the default is
`{"environment": "dev", "mode": "sso_header"}`, and the `sso_dev_user` rule
applies.

| Mode | What it does | Environments |
|---|---|---|
| `sso_header` | The server sends the one configured development user (`SIEBEL_SSO_DEV_USER` / the `sso_dev_user` key) in a trusted header. Siebel accepts it without IdP verification — anyone who can reach a Siebel endpoint that trusts the header can act as any user. **Development and test only.** | `dev` only |
| `oauth2` | Every request must carry the user's OAuth2 access token, forwarded by your OAuth edge. The server verifies it itself and obtains a per-user Siebel token; every downstream call runs as that person. See [`deployment-edge.md`](deployment-edge.md). | `dev` and `prod` |

### Top level

| Field | Meaning |
|---|---|
| `version` | Must be `1`. |
| `environment` | `dev` or `prod`. |
| `mode` | `sso_header` or `oauth2`. The matching block (`sso_header` / `oauth2`) is required; a mismatched block is an error. |

### `sso_header` (mode `sso_header`)

| Field | Meaning |
|---|---|
| `header_name` | The trusted header name, default `SBL_USER`. |

The user itself always comes from `SIEBEL_SSO_DEV_USER` (env, `.env`, or the
flat `sso_dev_user` key) — never from a tool argument or an inbound header.

### `oauth2.inbound` — verification of the edge-forwarded token

| Field | Meaning |
|---|---|
| `token_header` | `Authorization` (Bearer) or the name of a forwarding header whose raw value is the token. |
| `audience` | The audience this server accepts (an absolute http(s) URL — it is compared as the RFC 8707 resource and published in RFC 9728 metadata). ID tokens and tokens for other audiences are rejected. It must match the audience mapper (*Included Custom Audience*) of the Keycloak client scope that puts it into user tokens — see [docs/keycloak-integration.md](keycloak-integration.md). |
| `required_scopes` | Every scope listed must be present in the token. |
| `clock_skew_seconds` | Leeway for `exp`/`nbf`, default 30. |
| `jwks_cache_seconds` | JWKS cache lifetime, default 300. An unknown `kid` forces one rate-limited reload — rotated keys show up, floods don't hammer the IdP. |
| `publish_resource_metadata` | Publish RFC 9728 protected-resource metadata (and the `WWW-Authenticate` challenge's `resource_metadata`). Turn off when the edge handles MCP authorization itself. |

### `oauth2.downstream` — the per-user Siebel token

`strategy` is **required with no default**; the deployment must choose:

| Strategy | Behaviour |
|---|---|
| `token_exchange` | The server exchanges the current request's token for a Siebel-audience token at the IdP (RFC 8693), authenticating its confidential client (`client_id` + the secret in the env var named by `client_secret_env` — never in the file). The exchange result is verified: same `sub`, expected audience, no lifetime or scope growth. The cleanest audience separation; recommended for production. |
| `forward` | The edge already issued a token for Siebel; the server verifies the Siebel audience is in it and sends it unchanged. The weaker separation — one token is valid for two targets — named as such in `docs/deployment-edge.md`. |

On any exchange/verification failure there is **no fallback**: no SSO header,
no shared account, no technical user — the Siebel call simply does not happen.

`client_id` is the **server's own confidential client** at the IdP — the
requesting client of the token exchange. `mcp-siebel` in
[`config.prod.example.json`](../config.prod.example.json) is the example ID
of that Keycloak client, not a name baked into the server; it must match the
Keycloak client the deployment creates, under whatever name. `audience`
likewise names the Keycloak client used as the exchange target (`siebel-rest`
in the example). The full list of Keycloak objects and how each maps to these
keys is in [docs/keycloak-integration.md](keycloak-integration.md).

### `oauth2.identity`

| Field | Meaning |
|---|---|
| `login_claim` | Claim used for display and the responsibility self-lookup only (`preferred_username` by default). Which Siebel user acts is decided by Siebel from the introspected token, never by this claim. In a Keycloak deployment the claim typically carries the Siebel login through a user-attribute mapper (`siebel_user`) — see [docs/keycloak-integration.md](keycloak-integration.md). |
| `resolver` | Optional `module:attr` to a host-supplied inbound identity resolver. In `oauth2` mode verification always runs before it, so a custom resolver can only remap claims. |

## Startup rules (fail closed)

| Condition | Result |
|---|---|
| Unknown key, invalid value, unreadable file, or a non-object | Startup error naming the file and key |
| A secret in the file (`api_token`, `brave_search_api_key`, a literal client secret) | Startup error: "set it as an environment variable instead" |
| `auth.mode=sso_header` and `environment` ≠ `dev` | Startup error |
| `auth.mode=sso_header` and `sso_dev_user` empty | Startup error — set `SIEBEL_SSO_DEV_USER` |
| `auth.mode=oauth2` and `sso_dev_user` set | Startup error — the dev user belongs to `sso_header` mode |
| `auth.mode=oauth2` and issuer, token endpoint or `SIEBEL_BASE_URL` not HTTPS | Startup error |
| `auth.mode=oauth2` and `SIEBEL_VERIFY_TLS=false` | Startup error in `prod`; warning in `dev` (prefer `SIEBEL_CA_BUNDLE` with verification on) |
| `auth.mode=oauth2` and `SIEBEL_DEMO_ENABLED=true` | Startup error |
| stdio entry point (`mcp-siebel`) and `auth.mode=oauth2` | Startup error — stdio is a development/test transport using the SSO header |
| `auth.mode=oauth2` and the secret env named by `client_secret_env` unset/empty | Startup error |
| `auth.mode=oauth2` and `MCP_API_TOKEN`/`SIEBEL_API_TOKEN` set | Warning: ignored, grants nothing |
| `environment=prod` and `strategy=forward` | Warning with a pointer to the operations handbook |
| No file (or no `auth` section) | Default `auth` = `{"environment": "dev", "mode": "sso_header"}`; then the `sso_dev_user` rule applies |

## What stays in the code

These values were reviewed and left in the code on purpose:

- Responsibility lookup page sizes in `handlers/responsibilities.py` (2 to
  detect "more than one", 100 as a page cap). They are part of the lookup
  logic, not tuning.
- Siebel REST protocol details: `uniformresponse=y`, status code handling,
  URL shapes, the repository page size of 100 and page cap of 30 in
  `siebel_client.py`.
- Hot-reload debounce (about 300 ms) in `watcher.py`.
- MCP protocol constants and the bundled prompt texts.
