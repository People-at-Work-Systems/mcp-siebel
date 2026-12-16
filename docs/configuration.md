# Server configuration

Every operator-facing parameter of mcp-siebel is a field of `AppSettings`
(`src/mcp_siebel/config.py`). Each one can be set three ways. When the same
setting comes from more than one place, the first one in this list wins:

1. **Environment variable** (`SIEBEL_` prefix, or the alias in the table).
2. **`.env` file** in the working directory.
3. **JSON config file** named by `SIEBEL_CONFIG`, or by
   `mcp-siebel-http --config <path>`.

The JSON file is flat: one key per setting, named as in the "JSON key" column.
Keys starting with `_` or `$` are comments and are ignored. An unknown key, or
a value outside its range, stops startup with `config error: <path>: ...`.
Secrets are refused in the file and must come from the environment. See
[`server-config.example.json`](../server-config.example.json) for a file with every key at
its default.

Both transports read the same settings. Nothing here is hot-reloaded: a change
needs a restart. The tool spec (`tools_spec_path`) is the exception: its
*content* is hot-reloaded, but its path is not.

## Parameters

"Who" is the operator for all of them. Tool authors work in the tool spec, not here.

### Listener (HTTP transport only)

| JSON key | Env var | CLI flag | Default | Range | Notes |
|---|---|---|---|---|---|
| `http_host` | `SIEBEL_HTTP_HOST` | `--host` | `0.0.0.0` | any bind address | Behind an edge, bind to the interface only the edge reaches. |
| `http_port` | `SIEBEL_HTTP_PORT` | `--port` | `8201` | 1 to 65535 | |
| `health_detail` | `SIEBEL_HEALTH_DETAIL` | | `private` | `private`, `public` | `private`: `/health` shows detail only to loopback or `MCP_API_TOKEN` callers. |

### Siebel connection

| JSON key | Env var | Default | Range | Notes |
|---|---|---|---|---|
| `base_url` | `SIEBEL_BASE_URL` | empty | URL | e.g. `https://siebel.example.com/siebel/v1.0`. Required unless `host` is set. |
| `host` | `SIEBEL_HOST` | empty | host[:port] | Alternative to `base_url`. |
| `scheme` | `SIEBEL_SCHEME` | `http` | `http`, `https` | Only used with `host`. |
| `verify_tls` | `SIEBEL_VERIFY_TLS` | `true` | bool | `false` is for development only. |
| `ca_bundle` | `SIEBEL_CA_BUNDLE` | empty (OS roots) | file path | Overrides `verify_tls` when set. |
| `language_code` | `SIEBEL_LANGUAGE_CODE` | `ENU` | Siebel language code | |
| `repository_workspace` | `SIEBEL_REPOSITORY_WORKSPACE` | `MAIN` | workspace name | Workspace `describe_repository` reads. |

### Mode and authentication

| JSON key | Env var | CLI flag | Default | Range | Notes |
|---|---|---|---|---|---|
| `mcp_mode` | `SIEBEL_MCP_MODE` | | `standalone` | `standalone`, `gateway` | |
| `sso_header` | `SIEBEL_SSO_HEADER` | | `SBL_USER` | header name | `sso_header` auth mode. |
| `auth_config_path` | `SIEBEL_AUTH_CONFIG` | `--auth-config` | empty | file path | Auth mode and OAuth2 settings, see [auth-config.md](auth-config.md). |
| `probe_business_object` | `SIEBEL_PROBE_BUSINESS_OBJECT` | | `Account` | BO name | Must be REST-enabled and not readable by a guest. |
| `probe_business_component` | `SIEBEL_PROBE_BUSINESS_COMPONENT` | | `Account` | BC name | Same constraint. |
| `session_timeout_ms` | `SIEBEL_SESSION_TIMEOUT_MS` | | `1800000` | >= 60000 | Absolute session TTL. |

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
| `demo_enabled` | `SIEBEL_DEMO_ENABLED` | `false` | bool | Sample data, no Siebel I/O. |

### Secrets (environment only, refused in the JSON file)

| Setting | Env var | Notes |
|---|---|---|
| `api_token` | `MCP_API_TOKEN` (alias `SIEBEL_API_TOKEN`) | Bearer guard on the HTTP server in `sso_header` mode. |
| `brave_search_api_key` | `SIEBEL_BRAVE_SEARCH_API_KEY` | `web_search` only. |
| (by name from the auth config) | `SIEBEL_OAUTH_CLIENT_SECRET` | Named by `oauth2.downstream.client_secret_env`. |

### Not settings, but read from the environment

| Env var | Notes |
|---|---|
| `SIEBEL_CONFIG` | Path of the JSON config file itself. |
| `SIEBEL_SYSTEM_PROMPT_PATH` | System prompt override, read once at startup by `system_prompt.py`. |

## What stays in the code

These values were reviewed and left in the code on purpose:

- Responsibility lookup page sizes in `handlers/responsibilities.py` (2 to
  detect "more than one", 100 as a page cap). They are part of the lookup
  logic, not tuning.
- Siebel REST protocol details: `uniformresponse=y`, status code handling,
  URL shapes, the repository page size of 100 and page cap of 30 in
  `siebel_client.py`.
- Hot-reload debounce (about 300 ms) in `watcher.py`.
- MCP protocol constants and the session tool's description.
