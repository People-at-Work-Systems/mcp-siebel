# mcp-siebel

An [MCP](https://modelcontextprotocol.io/) server for **Oracle Siebel CRM 26.2+**.
Exposes Siebel REST as MCP tools — querying, creating, updating, and deleting
records; LOV and repository metadata; aggregations; attachments; date math; and
web search — over two transports: **stdio** (for Claude Desktop and other stdio
MCP clients; development and test) and **HTTP** (Streamable HTTP for production
behind an OAuth edge, plus a legacy SSE variant for development).

## Status & disclaimer

This is a **work in progress**, shared with the community for **educational
purposes**. Expect rough edges, breaking changes without notice, and gaps in
coverage. It is not a supported product.

**Siebel deployment scope.** The server is developed and tested against a
**Siebel vanilla demo database**. Adapting it to a **customized Siebel
deployment** will likely require adaptation work on **both** sides:

- on the **Siebel side** — REST-enabling the business objects/components you
  want to query, granting the connecting identity the right responsibilities,
  and configuring SSO;
- on the **mcp-siebel side** — field names, business-component assumptions
  baked into the tools and the bundled system prompt, and the auth-probe
  BO/BC may all need adjustment to match your Siebel.

Do not expect it to work unmodified against a production-customized Siebel.

Planned direction (not a commitment): [ROADMAP.md](ROADMAP.md).

**Harness (0.3.0).** [`harness/`](harness/README.md) is a separate reference
host application — a browser chat that signs people in through Keycloak and
talks to this server as that person — with a container stack for trying it
locally (`make certs && make up`). It is not part of the server package; the
server never imports it. Documentation: [`docs/harness/`](docs/harness/architecture.md);
guide for integrating your own host: [`docs/harness/host-integration.md`](docs/harness/host-integration.md);
for a customer's identity team: [`docs/keycloak-integration.md`](docs/keycloak-integration.md).

## Siebel prerequisites

- Oracle Siebel **26.2+** with the **REST API** enabled (Siebel REST
  interface).
- Network access from this server to the Siebel REST endpoint
  (`SIEBEL_BASE_URL`, or `SIEBEL_HOST` + `SIEBEL_SCHEME`).
- A Siebel identity — one of two modes, selected by the `auth` section of the
  configuration file (`SIEBEL_CONFIG`, see
  [docs/configuration.md](docs/configuration.md)): **SSO header** auth
  (`sso_header` mode: the server acts as the one configured development user,
  `SIEBEL_SSO_DEV_USER`; development and test only) or **personal sign-in**
  (`oauth2` mode: the OAuth edge forwards the user's verified token; every
  Siebel call runs with that person's visibility — production).
- The business objects/components the tools query must be **REST-enabled** and
  accessible to that identity.
- *(Optional)* a **Brave Search API key** (`SIEBEL_BRAVE_SEARCH_API_KEY`).
  `web_search` is `enabled: false` in the bundled spec — flip `enabled: true`
  on its entry in an override spec (`SIEBEL_TOOLS_SPEC_PATH`) to turn it on. It
  sends free text to an outside service, so it stays off by default.
- *(Optional)* a **bearer token** (`MCP_API_TOKEN`) to guard the HTTP server in
  `sso_header` mode. In `oauth2` mode it is ignored — the verified access
  token decides who may call.

## Install

The package is not yet on PyPI — install from the Git repo. (Once the first
`v*` tag is cut, the release workflow publishes to PyPI and these collapse to
`pip install mcp-siebel` / `pip install mcp-siebel[http]`.)

```bash
# stdio transport (Claude Desktop) — no fastapi needed
pip install git+https://github.com/People-at-Work-Systems/mcp-siebel.git
# or with uv
uv pip install git+https://github.com/People-at-Work-Systems/mcp-siebel.git

# stdio + HTTP/SSE server
pip install "git+https://github.com/People-at-Work-Systems/mcp-siebel.git#egg=mcp-siebel[http]"
uv pip install "mcp-siebel[http] @ git+https://github.com/People-at-Work-Systems/mcp-siebel.git"
```

To get the `mcp-siebel` / `mcp-siebel-http` console scripts on `PATH` as a uv
tool:

```bash
uv tool install mcp-siebel --from git+https://github.com/People-at-Work-Systems/mcp-siebel.git
```

> **Requires `mcp>=2.0,<3`.** The server uses the mcp 2.x lowlevel `Server`
> API (`on_list_tools` / `on_call_tool` constructor kwargs).
>
> Note: the `mcp` SDK itself depends on `uvicorn` and `starlette` (core deps,
> not extras), so a base install does pull them transitively. The `[http]` extra
> gates only `fastapi` and `prometheus-fastapi-instrumentator` — the deps the
> HTTP/SSE server adds on top of what `mcp` already brings.

> Ready-to-paste MCP server entries for Claude Desktop, Claude Code, Cursor,
> VS Code + Copilot, Cline, Zed, and ChatGPT (remote) live in
> [docs/mcp-clients.md](docs/mcp-clients.md).

## Quick start — stdio (Claude Desktop; development and test)

stdio is a development/test transport: it always runs in `sso_header` mode as
the one configured development user — no tool takes a username or password.

Add to `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "siebel": {
      "command": "mcp-siebel",
      "env": {
        "SIEBEL_BASE_URL": "https://siebel.example.com/siebel/v1.0",
        "SIEBEL_SSO_DEV_USER": "DEVUSER"
      }
    }
  }
}
```

**Security note (SSO header mode).** The server sends the configured
development user (`SIEBEL_SSO_DEV_USER`) in a trusted header
(`auth.sso_header.header_name`, default `SBL_USER`) and Siebel accepts it
without verifying it against an IdP. That mode is for **development and test
only**: anyone who can reach a Siebel endpoint that trusts the header can act
as any Siebel user. It is refused in `environment: prod`.

**Personal sign-in (oauth2 mode).** For production, mcp-siebel runs behind
your OAuth edge (Keycloak + reverse proxy, oauth2-proxy, a gateway, or a host
application). Every request carries the user's verified access token; the
server checks it itself and obtains a per-user Siebel token (token exchange
or forward), and every downstream Siebel call runs with that person's
visibility and permissions. Configure it in the `auth` section of the
configuration file — see [`docs/configuration.md`](docs/configuration.md) and
[`docs/deployment-edge.md`](docs/deployment-edge.md). On Windows, run the HTTP
server as a service: [`docs/windows-service.md`](docs/windows-service.md).

## HTTP mode

Run the server (requires the `[http]` extra):

```bash
mcp-siebel-http          # uvicorn on 0.0.0.0:8201
mcp-siebel-http --config /path/to/config.json
```

Two transports, chosen by the auth mode:

- **Streamable HTTP at `/mcp`** — the MCP transport for production; in
  `oauth2` mode every request needs the verified bearer token, transport
  sessions are bound to the person, and RFC 9728 metadata is published for
  MCP discovery. Point Claude Desktop at it via
  [`mcp-remote`](https://www.npmjs.com/package/mcp-remote):

  ```json
  {
    "mcpServers": {
      "siebel": {
        "command": "npx",
        "args": ["-y", "mcp-remote", "https://mcp.example.com/mcp"]
      }
    }
  }
  ```

- **Legacy SSE (`GET /sse`, `POST /messages/`)** — served in `sso_header` mode
  only (never in `oauth2` mode).

REST surface for host applications: `GET /health`, `GET /tools`,
`POST /tools/{name}`, `GET /tools/events`. The body of `POST /tools/{name}`
carries only `arguments` — sessions are created by the server for the
resolved caller and never passed or returned. In `oauth2` mode every protected
route needs the verified bearer token; `MCP_API_TOKEN` alone grants nothing.

## Configuration

Config comes from environment variables (`SIEBEL_` prefix; `MCP_API_TOKEN`
guards the HTTP server if set), a `.env` file, or one flat JSON file named by
`SIEBEL_CONFIG` / `mcp-siebel-http --config <path>`, in that order of
precedence. The file also holds the `auth` section (Siebel-side auth mode and
OAuth2 settings). Secrets stay in the environment; the JSON file refuses them.
[docs/configuration.md](docs/configuration.md) is the complete reference —
parameter tables, the `auth` section and the fail-closed startup rules;
[`config.dev.example.json`](config.dev.example.json) and
[`config.prod.example.json`](config.prod.example.json) are complete,
commented examples.
Client-setup specifics: [docs/mcp-clients.md](docs/mcp-clients.md).
For the identity team: the Keycloak objects a deployment needs and how each
maps to the configuration keys — [docs/keycloak-integration.md](docs/keycloak-integration.md).

### Connection

| Variable | Default | Purpose |
|---|---|---|
| `SIEBEL_BASE_URL` | *(empty — required)* | Siebel REST endpoint, e.g. `https://siebel.example.com/siebel/v1.0` |
| `SIEBEL_HOST` | *(empty)* | Alternative to `BASE_URL`: build the URL from host + `SIEBEL_SCHEME` |
| `SIEBEL_SCHEME` | `http` | Used only when composing from `SIEBEL_HOST` |

### Identity

| Variable | Default | Purpose |
|---|---|---|
| `SIEBEL_SSO_DEV_USER` | *(empty — required in `sso_header` mode)* | The Siebel user the server acts as in `sso_header` mode (dev only; refused in `oauth2` mode). No tool takes a username. |
| `SIEBEL_LANGUAGE_CODE` | `ENU` | Siebel language code passed on data calls |

### TLS

| Variable | Default | Purpose |
|---|---|---|
| `SIEBEL_VERIFY_TLS` | `true` | Verify the Siebel server TLS certificate. Against a self-signed dev Siebel, set `SIEBEL_CA_BUNDLE` to trust it (verification stays on) or set this to `false` (dev only — disables verification). |
| `SIEBEL_CA_BUNDLE` | *(unset → OS roots)* | Path to a CA bundle file used to verify the Siebel certificate. Overrides `SIEBEL_VERIFY_TLS` when set, so a self-signed cert can be trusted with verification still on. |

### Siebel tuning

| Variable | Default | Purpose |
|---|---|---|
| `SIEBEL_DEFAULT_PAGE_SIZE` | `20` | Default page size for paged data calls |
| `SIEBEL_REQUEST_TIMEOUT_MS` | `30000` | Per-request timeout for Siebel REST calls |
| `SIEBEL_MAX_CONCURRENT_REQUESTS` | `5` | Max concurrent outbound Siebel requests |
| `SIEBEL_MAX_QUEUE_DEPTH` | `50` | Max requests queued past the concurrency cap |
| `SIEBEL_AGGREGATE_PAGE_SIZE` | `100` | Page size for the aggregate loop |
| `SIEBEL_AGGREGATE_MAX_PAGES` | `500` | Page cap for the aggregate loop |
| `SIEBEL_QUERY_MAX_RECORDS` | `10000` | Row ceiling for `query_all_records` |
| `SIEBEL_REPOSITORY_WORKSPACE` | `MAIN` | Workspace `describe_repository` reads |
| `SIEBEL_WEEK_START` | `monday` | First day of the week for `calculate_date` (`monday` or `sunday`) |

### HTTP listener (`mcp-siebel-http`)

| Variable | Default | Purpose |
|---|---|---|
| `SIEBEL_HTTP_HOST` | `0.0.0.0` | Bind address (CLI `--host`). Behind an edge, bind to the interface only the edge reaches. |
| `SIEBEL_HTTP_PORT` | `8201` | Bind port (CLI `--port`) |
| `SIEBEL_HEALTH_DETAIL` | `private` | `private`: `/health` returns detail only to loopback or `MCP_API_TOKEN` callers, `{"status":"ok"}` to everyone else. `public`: detail for everyone. |

### Session lifetime

| Variable | Default | Purpose |
|---|---|---|
| `SIEBEL_SESSION_TIMEOUT_MS` | `1800000` | Absolute per-session TTL; an expired session is transparently re-created for the same caller |

### Demo

| Variable | Default | Purpose |
|---|---|---|
| `SIEBEL_DEMO_ENABLED` | `false` | Serve sample data without any Siebel I/O (development/demo only; refused with `oauth2`) |

### Tools & system prompt

| Variable | Default | Purpose |
|---|---|---|
| `SIEBEL_TOOLS_SPEC_PATH` | *(unset → bundled)* | Override the tool-spec JSON file (see [docs/tool-specs.md](docs/tool-specs.md)). The spec defines the complete tool set — kinds, per-tool `enabled` flag, handler references, `preferred_fields` — not just per-tool description/inputSchema. Hot-reloaded (watcher + mtime fallback); first-load failure aborts startup. |
| `SIEBEL_TOOLS_SPEC_WATCH` | `true` | Start a file watcher that pushes spec changes to the registry as they happen (debounced ~300 ms; atomic temp-file + rename replaces detected). Set `false` to rely on the lazy mtime check on the next `tools/list` / `GET /tools`. Python handler modules are not watched — a code change needs a restart. |
| `SIEBEL_SYSTEM_PROMPT_PATH` | *(unset → bundled)* | Override the bundled Siebel system prompt. The server appends its guardrail sections either way. See [System prompt](#system-prompt-siebel_system_prompt_path). |
| *(per-tool `enabled`)* | *(mandatory)* | The single on/off switch for a tool, authored in the spec (not an env var). Mandatory on every entry — there is no silent default, so a deployer opts in to each tool explicitly. The bundled spec sets `enabled: false` on its 8 write/delete/external tools — `create_record`, `create_record_json`, `create_child_record`, `update_record`, `upload_attachment`, `download_attachment`, `delete_record`, `web_search` — and on the 9th opt-in tool `get_employee_responsibilities` (read-only; enable it in an operator spec when the deployment wants it). Everything else is `enabled: true`, so the server is read-only by default. Flip `enabled: true` on an entry in an override spec (`SIEBEL_TOOLS_SPEC_PATH`) to turn a tool on. |

### Auth & secrets

| Variable | Default | Purpose |
|---|---|---|
| `SIEBEL_CONFIG` | *(unset → `sso_header` defaults)* | Path to the one consolidated JSON configuration file — flat settings plus the `auth` section (environment, mode, OAuth2 settings); validated against the bundled JSON schema, read once at startup with fail-closed rules. Alternative on the CLI: `mcp-siebel-http --config <path>`. See [docs/configuration.md](docs/configuration.md). |
| `MCP_API_TOKEN` | *(unset → no auth)* | Bearer token guard on the HTTP server in `sso_header` mode. In `oauth2` mode it guards no tool or MCP route; `/health` and `/metrics` still accept it to show their detail. `SIEBEL_API_TOKEN` is an alias for the same guard. |
| `SIEBEL_OAUTH_CLIENT_SECRET` | *(empty)* | The confidential client's secret for the downstream token exchange — referenced *by name* from the auth section (`oauth2.downstream.client_secret_env`), never stored in the file. |
| `SIEBEL_BRAVE_SEARCH_API_KEY` | *(empty)* | Brave Search API key (only used by the `web_search` tool, which is `enabled: false` by default) |

**Read-only by default.** The bundled spec sets `enabled: false` on its 8
write/delete/external tools — `create_record`, `create_record_json`,
`create_child_record`, `update_record`, `upload_attachment`,
`download_attachment`, `delete_record`, `web_search` — and on the 9th opt-in
tool, `get_employee_responsibilities` (read-only; an operator enables it via
`SIEBEL_TOOLS_SPEC_PATH`, see
[docs/examples/operator-spec-responsibilities.json](docs/examples/operator-spec-responsibilities.json)).
The rest — including `get_signed_in_user` — are `enabled: true`, so the server
is read-only by default and the model can answer "who am I signed in as" from
the session. Discover the current tool set from the
server itself (`list_tools` over stdio, or `GET /tools` on the HTTP server).

> The tool set is defined by a JSON spec file — `mcp_siebel/specs/tool_specs.json`
> by default, overridable with `SIEBEL_TOOLS_SPEC_PATH`. The spec defines the
> complete tool set (kinds, per-tool `enabled` flag, handler references,
> `preferred_fields`), not just per-tool description/inputSchema. A spec edit is
> hot-reloaded: a
> `watchfiles` watcher (`SIEBEL_TOOLS_SPEC_WATCH`, default on) pushes the change
> to connected clients — MCP clients get `notifications/tools/list_changed` (a
> hint; not every client re-lists immediately), and HTTP REST clients get an
> `ETag`/`If-None-Match`→304 on `GET /tools` and a `tools_changed` SSE event on
> `GET /tools/events`. A failed reload sends nothing and keeps the last valid set.
> See [docs/tool-specs.md](docs/tool-specs.md) for the file format, every tool
> kind, the per-tool `enabled` flag, bind/`allowed_fields`/`searchspec_template`,
> how to add a tool (JSON-only or via a `python` handler), and the full
> hot-reload semantics.

## System prompt (`SIEBEL_SYSTEM_PROMPT_PATH`)

The system prompt is **LLM-facing instructions, not an operator doc**: the file's
text becomes the MCP server's `instructions` field, delivered to the client in
the `Initialize` handshake, so the model sees it as server-level guidance for the
session. The bundled default lives at
`mcp_siebel/prompts/siebel-system.md` ("You are a Siebel CRM assistant…").

- **Both transports deliver it** — stdio (`mcp-siebel`) and HTTP/SSE
  (`mcp-siebel-http` via `/sse`).
- **Scenarios:**
  - *unset* → the bundled `prompts/siebel-system.md` is used.
  - *set to a custom file* → that file is used with its own auth guidance,
    except the bundled `## Authentication` section is rewritten to the
    signed-in text (no credentials, no session id, naming no tool) **only if**
    the file contains that exact anchor; otherwise the file's own auth
    guidance is kept.
  - *set to a non-existent/unreadable file* → the bundled prompt is used and a
    startup warning is logged (non-fatal; the server still starts).
- **Guardrails are always appended** — a custom prompt cannot drop them: a
  scope section (the tools are for Siebel CRM tasks only) always, and a
  read-only notice when every enabled tool is read-only (computed once at
  startup — a hot-reload that enables a write tool reaches the text only
  after a restart).
- **Read once at process start** — not hot-reloaded. A change needs a restart,
  unlike `SIEBEL_TOOLS_SPEC_PATH`.

## Development

```bash
pip install -e .[dev]
pytest
ruff check .
mypy src/mcp_siebel
```

## Origin

This project originated as part of UnifiedCRM, developed by People at Work
Systems Software, and was extracted into a standalone package.

## License

MIT — see [LICENSE](LICENSE).