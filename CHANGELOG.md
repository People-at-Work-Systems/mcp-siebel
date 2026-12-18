# Changelog

All notable changes to mcp-siebel are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.0] - unreleased — harness: browser chat, host-side sign-in, extended guardrails

**The MCP server is unchanged** apart from its version number: no source file
under `src/` differs from 0.2.3. This release adds the **harness** (`harness/`),
a reference host application kept strictly separate from the server — its own
package, dependencies and CI; the server never imports it, the harness never
imports the server, and nothing under `harness/` is in the server wheel (both
directions are pinned by tests).

**Removed**
- **`dev/edge-sandbox/`** (nginx + a Keycloak placeholder realm + Siebel mock).
  Its content moved into, and was extended in, the harness stack
  (`harness/deploy/`): Traefik instead of nginx, the example realm
  `siebel-example`, the Siebel mock. `docs/deployment-edge.md`, `docs/mcp-clients.md`
  and `CLAUDE.md` point there now.

### Added
- **Harness backend** (`harness/backend`, Python 3.12, FastAPI): backend-for-frontend
  with OIDC authorization code + PKCE (confidential client), server-side sessions
  with tokens encrypted at rest, refresh and logout; an MCP client that calls
  mcp-siebel over Streamable HTTP with the signed-in person's own access token; an
  agent loop with confirmation before any tool that is not `readOnlyHint: true`;
  streamed turns (Server-Sent Events); stored conversations. LLM providers:
  OpenAI-compatible `/chat/completions` and the Anthropic Messages API, selected
  by configuration.
- **Harness frontend** (`harness/frontend`, Next.js static export + Tailwind): chat
  with streaming, Markdown tables (images are never rendered), tool cards, a
  confirmation dialog, conversation list, admin audit page; English and German.
- **Extended guardrails in the harness:** a configurable harness prompt after the
  server's instructions; a tool policy per role (annotation classes or tool names,
  deny wins); a topic filter (`off`, `rules`, `rules+llm`); per-user rate limit,
  message-size, tool-round and tool-result limits; an audit log with an admin API
  and view. Harness guardrails only narrow what the server allows.
- **Container stack** (`harness/deploy`, `make certs && make up`): Traefik (mkcert
  locally), an example Keycloak with Postgres and the realm `siebel-example`
  (users `cable`, `ccheng`, `mnash`), mcp-siebel in `oauth2` mode, a Siebel mock
  that introspects every bearer token and serves per-user data, a scripted
  `llm-mock`. A `customer-idp` profile runs the stack against a customer's own
  Keycloak ([`docs/harness/deploy-poc.md`](docs/harness/deploy-poc.md)).
- **Keycloak integration guide** ([`docs/keycloak-integration.md`](docs/keycloak-integration.md)):
  what a customer's identity team creates (K1–K9), a partial-import example,
  scripted verification (`harness/eval/idp_verify.py`) and troubleshooting,
  validated against Keycloak 26.8.
- **Evaluation tooling** (`harness/eval`): EN/DE prompt suites, a suite runner with
  per-turn checks, ground-truth and tool-smoke scripts, edge and token-exchange
  checks, an external MCP client check. Derived from the first customer test
  (attribution in `harness/README.md`).
- **CI:** `harness.yml` (backend, frontend, UI tests on GitHub-hosted runners) and
  `harness-e2e.yml` (container end-to-end on a self-hosted runner; push and manual
  runs only, never pull requests — [`docs/harness/ci-runner.md`](docs/harness/ci-runner.md)).
- **Docs:** [`docs/harness/`](docs/harness/) — architecture, configuration,
  guardrails (with privacy notes), local deployment, PoC deployment, host
  integration guide, evaluation, CI runner. `docs/deployment-edge.md` gained a
  Traefik reference setup.

### Fixed
- CI: the stdio isolation check provides `SIEBEL_SSO_DEV_USER` (on `main` before
  this release).

### Known limits
- Verified on the local stack with the mocks: `make test`, `make e2e`,
  `make eval-tools`, `eval-edge` and `eval-smoke` in both topic-filter modes.
- **Not run:** the full suites with a real LLM, `tool_smoke --target siebel`
  against a real Siebel, `harness-e2e.yml` on a runner (none exists yet), and
  the public-domain and `real-siebel` variants of the stack (checklists only).
- The harness is PoC-grade example code: one worker (in-memory rate limiter and
  pending confirmations), no high availability, no backups.

## [0.2.3] - 2026-12-17 — personal Siebel sign-in (OAuth2), responsibilities, no credential tool

**Breaking changes** (each in bold below):

- **The `authenticate` tool and the `establishes_session` spec field are
  removed.** `authenticate` asked the model to pass a user's username and
  password as tool arguments, in clear text; a session is now created by the
  transport for the resolved caller (the verified OAuth principal, or the
  configured development user in `sso_header` mode). A spec still carrying
  `establishes_session` fails to load with an explanatory message.
- **`POST /sessions`, `GET /sessions/{id}` and `session_id` in the REST body
  are removed.** The body of `/tools/{name}` carries only `arguments`; a body
  still carrying `session_id` is rejected with 400 ("sessions are bound to the
  caller"). No tool takes or returns a session id, and no tool property may be
  named like a credential or a session id (`username`, `password`, `passwd`,
  `token`, `access_token`, `secret`, `credential`, `session_id`,
  case-insensitive — a load error for bundled and operator specs alike).
- **`SIEBEL_AUTH_CONFIG`, `--auth-config`, `SIEBEL_MCP_MODE`,
  `SIEBEL_SSO_HEADER` and `SIEBEL_PROBE_BUSINESS_OBJECT`/`_COMPONENT` are
  removed.** One consolidated JSON configuration file (`SIEBEL_CONFIG` /
  `mcp-siebel-http --config`) now holds every setting including the `auth`
  section; the SSO header name lives only in `auth.sso_header.header_name`.
- **`SIEBEL_SSO_DEV_USER` is new and mandatory in `sso_header` mode** (and
  refused in `oauth2` mode): the Siebel user this server acts as in
  development. No tool takes a username.
- **An unknown or non-REST Business Object is an error** (`isError: true`),
  not plain "not found" text (from the first customer test).

### Added
- **Consolidated configuration file (`SIEBEL_CONFIG` / `--config`)**: every
  setting in one JSON file — the flat `AppSettings` keys plus the `auth`
  section (environment, mode, oauth2 settings; replaces the separate auth
  config file). Precedence CLI → env → `.env` → file → default; read once at
  startup, never hot-reloaded. Unknown keys, bad values and secrets in the
  file are startup errors naming the file and key; the OAuth client secret is
  referenced by env-var name (`client_secret_env`) and never stored. Bundled
  JSON Schema (`specs/config.schema.json`, generated from the models,
  `dev/generate_config_schema.py`); `config.dev.example.json` and
  `config.prod.example.json`. Fail-closed startup rules: `sso_header` outside
  `dev`, `sso_header` without `SIEBEL_SSO_DEV_USER`, `oauth2` with the dev
  user, `oauth2` without HTTPS or (in prod) TLS verification, `oauth2` with
  demo mode, and stdio with `oauth2` all refuse to start.
- **oauth2 mode**: the edge forwards the user's access token; the server
  verifies it itself (JWKS signature, issuer, expiry, audience, scopes,
  typ=Bearer — ID tokens and client-credentials tokens rejected). Streamable
  HTTP at `/mcp` is the production MCP transport (sessions bound to the
  principal); the REST surface verifies the same token (a session is bound to
  the caller's principal); the legacy SSE transport is not served. RFC 9728
  protected-resource metadata published unless the edge handles MCP
  authorization. Per-user Siebel token via RFC 8693 token exchange (verified:
  same sub, audience, no lifetime/scope growth) or forward
  (audience-checked) — never a fallback to a shared or technical identity.
  `pyjwt[crypto]` is an explicit `[http]` dependency.
- **`get_employee_responsibilities`** (enabled: false, operator opt-in, no
  arguments): the signed-in user's visible responsibility names — identity from
  the session, exact-login search with `ViewMode`, uniqueness before use,
  diagnostic child pagination (duplicate/regressing/unusable cursors reported,
  truncation flagged), error classes distinguished (no blanket "404 = user not
  found"). The mapping (Employee ERM / Employee / Responsibility, field names,
  view mode) lives in the spec entry's `options` block, validated at load time
  by the handler's `validate_options` and hot-reloaded with the spec;
  `ViewMode` is an opt-in query parameter (0.2.2 request shapes unchanged).
- **`get_signed_in_user`** (enabled by default, operator can turn it off, no
  arguments): JSON text with the acting Siebel login, the identity kind
  (`human`/`trusted_header`/`demo`) and whether Siebel has confirmed the
  session. No Siebel call, no tokens, no subject, no issuer.
- **Server-instruction guardrails**: a scope section (Siebel CRM tasks only)
  is always appended to the instructions — even to a custom
  `SIEBEL_SYSTEM_PROMPT_PATH` prompt — and a read-only notice is appended
  when every exposed tool is `readOnlyHint: true` (computed once at startup).
  They steer the model; the hard limit is the tool set itself.
- **MCP tool annotations** for every tool (`readOnlyHint`,
  `destructiveHint`, `openWorldHint`, with kind defaults) — clients such as
  ChatGPT stop asking for confirmation on every read-only call.
- **Customer-test fixes** (live against Siebel 26.x behind an nginx OAuth edge
  with Keycloak): configurable bind address and port (`SIEBEL_HTTP_HOST`/
  `SIEBEL_HTTP_PORT`, `--host`/`--port`); `describe_repository` through the
  26.x repository resource API (LOV type per picklist field, optional
  `field_names`, `SIEBEL_REPOSITORY_WORKSPACE`); `calculate_date` with
  weeks, months, quarters, years, ranges and a ready searchspec condition
  (`SIEBEL_WEEK_START`); `sort_spec` sent in the form Siebel honours
  (`FIELD:desc`); actionable masked error texts for SBL-EAI-50297, SBL-DAT-00501
  and SBL-DAT-00416; placeholder-only examples and verified query guidance in
  the spec; the no-substitution rule in the Business Object listing tools; a
  private `/health` detail (`SIEBEL_HEALTH_DETAIL`); recorded 26.x-response
  contract tests (`tests/fixtures/siebel_26x/`); `docs/configuration.md`,
  `docs/windows-service.md`, `docs/tool-verification.md`.

### Security
- No tool takes a username, password, token, secret or session id: the loader
  rejects such properties at load time, and sessions are created by the
  transport for the resolved caller. A session id alone never grants anything;
  streamable sessions are bound to `(principal, Mcp-Session-Id)` and REST
  sessions to the caller's principal; DELETE on `/mcp` releases the per-user
  Siebel client, caches and session-scoped tokens.
- `sso_header` mode is dev-only and now always acts as the one configured
  development user (`SIEBEL_SSO_DEV_USER`) — it never trusts a caller-supplied
  username. Refused in `environment: prod`.
- Siebel client hardening: 401 retries are GET-only and one-shot after a fresh
  exchange (writes are never replayed); error bodies are truncated and
  token/secret material masked in the logs.
- Secrets never live in the configuration file (`api_token`,
  `brave_search_api_key`, the OAuth client secret): a secret in the file is a
  startup error; secrets are referenced by env-var name and never appear in a
  repr, log or error message.

### Notes
- Gate 0 dependencies (edge, client, Keycloak token exchange, Siebel OAuth
  inbound, identity mapping) are documented in `docs/deployment-edge.md`; the
  local edge sandbox lives under `dev/edge-sandbox/`. Live acceptance on a
  real Siebel is tracked separately from the automated suite
  (`docs/acceptance-report-template.md`).

## [0.2.2] - 2026-11-05

Tool-set gaps: three new tools (two enabled by default, one fail-closed), each
behind new `SIEBEL_` settings. No framework, kind, or renderer changes — all
three are `python`-kind handlers, so `tool_specs.schema.json` is unchanged.
Tool count rises from 26 to 29 (21 enabled / 8 disabled).

### Added
- `download_attachment` (enabled: false, fail-closed like `upload_attachment`):
  downloads one attachment and returns the file contents base64-encoded when
  the decoded size is under `SIEBEL_ATTACHMENT_MAX_BYTES` (default 2 MiB, hard
  ceiling 25 MiB); over the cap it returns metadata only (name, extension,
  size, attachment id) with a notice. Counterpart to `upload_attachment`.
- `query_all_records` (enabled: true): the "scroll all" helper — pages through
  every record matching a searchspec in one call, up to a per-call row ceiling
  clamped by `SIEBEL_QUERY_MAX_RECORDS` (default 10 000, hard ceiling 50 000).
  Results are a Markdown table; the result is marked truncated when the ceiling
  stops the loop before the end. A caller-supplied `max_records` can ask for
  fewer rows but never more than the setting.
- `list_rest_enabled_components` (enabled: true): discovers the Business
  Components actually exposed through the REST data API. With a
  `business_object`, lists BCs under that one BO; without it, enumerates BOs
  (capped by `SIEBEL_DISCOVERY_MAX_BUSINESS_OBJECTS`, default 100, hard ceiling
  500) and lists BCs per BO. Builds on `list_business_objects` and
  `describe_repository`; a BO whose describe fails shows `(none)` rather than
  aborting the sweep.

### Notes
- The `download_attachment` GET endpoint (`/data/{bo}/{bc}/{parent_id}/{attachment_bc}/{attachment_id}`)
  and the per-BO `list_business_components` endpoint (`/data/{bo}/describe`) are
  not exercised elsewhere in this codebase and were implemented against the
  documented Siebel REST surface. Both parse defensively; validate the response
  shape on first live-Siebel run and patch if needed.

## [0.2.1] - 2026-10-21

Remediation of the external design/security review of the 0.2.0 refactor, plus a
follow-up documentation round. Review inputs and the per-finding mapping live in
[`docs/reviews/`](docs/reviews/). PyPI publishing is still deferred — installs
pull from the git repo for now.

### Security
- `MCP_API_TOKEN` is now actually read (it was declared but never consumed):
  an `AppSettings` alias accepting both `MCP_API_TOKEN` and the legacy
  `SIEBEL_API_TOKEN`. The MCP SSE transport (`/sse`, `/messages/`) is now
  guarded by the same token — previously it bypassed the guard entirely.
- Spec `bind` now wins over caller args (`{**args, **bind}`), so a pinned
  Business Component can no longer be overridden by the caller.
- Tool-call arguments are now validated against the tool's resolved
  `input_schema` before dispatch (`jsonschema>=4.20` is now an explicit runtime
  dep). A missing required, wrong-type, out-of-range, or unknown property returns
  a specific param/expected/received error instead of the internal mask.
  Every bundled `input_schema` carries `additionalProperties: false`; `page_size`
  is min 1 / max 100, `offset` min 0.
- `enabled` is mandatory on every spec entry — no silent fail-open default. Bundled
  spec: 19 `enabled: true` / 7 `enabled: false` (read-only by default).
- `ToolRegistry.call()` hot-reloads the spec before dispatch, so a tool flipped
  to `enabled: false` in an override spec is refused even when the caller
  never re-listed.
- Session hijack via `authenticate` rebind is closed: both transports always
  create a fresh session for the session tool; the old id keeps working for its
  original owner.
- TLS verification is on by default (`SIEBEL_VERIFY_TLS`, `SIEBEL_CA_BUNDLE`),
  replacing hardcoded `verify=False` on every outbound Siebel call.

### Changed
- `bc_upsert` rejects `operation: "update"` with `scope: "child"` (child-update
  was never implemented; the update path ignores scope). The `upsert` render
  family is split into `create` / `update` / `child_create` so a create tool
  can't render an update (or vice versa).
- `_deref` rejects a `$ref` carrying sibling keys (previously silently dropped)
  and caps `$ref` chain depth at 100 (a deep non-cyclic chain is a load
  error, not an uncaught `RecursionError`).
- Allowed/required option enforcement is centralized in the registry from each
  `_KindSpec`; the duplicate extra/missing checks are removed from the six
  executors.
- `SIEBEL_SYSTEM_PROMPT_PATH` is now delivered on both transports: the loader is
  extracted into a shared `system_prompt.py` so the HTTP/SSE `Server` gets
  `instructions=` too (previously only stdio delivered it). A non-existent
  override now falls back to the bundled prompt instead of crashing stdio
  startup.

### Removed
- Dead OAuth/Keycloak stub: `oauth_client_id`, `oauth_client_secret`, and
  `keycloak_token_url` were declared in `config.py` but never read by any
  runtime code (`SiebelClient` has no oauth mode; no token-exchange code
  exists). Removed from `config.py`, `.env.example`, the README "Siebel
  prerequisites", and the publish-design doc.

### Added
- `CLAUDE.md` — project map for Claude Code sessions.
- Full env-var reference: the README Configuration table is expanded from an
  "essentials" table (11 rows) to the complete reference (all 23 env vars,
  grouped). `docs/mcp-clients.md` points to it.
- `docs/reviews/2026-10-21-external-tool-specs-remediation.md` — the
  per-finding remediation write-up.

## [0.2.0] - 2026-10-20

Spec-driven tool registry: the tool set is now defined by a JSON spec file
(`src/mcp_siebel/specs/tool_specs.json`) — not by code — and hot-reloaded on
change. Migrated to mcp 2.x.

### Added
- Spec-driven tool registry: each tool's kind, description, `input_schema`,
  per-tool `enabled` flag, and (for the `python` kind) handler reference come
  from the spec. Generic executors (one per kind: `bc_query`, `bc_upsert`,
  `bc_read`, `bc_delete`, `bc_describe`, `static_text`) bind to an entry at
  load time.
- Hot-reload: a `watchfiles` watcher (`SIEBEL_TOOLS_SPEC_WATCH`) plus a lazy
  mtime fallback rebuild the tool set on a spec edit; connected clients are
  notified — MCP clients get `notifications/tools/list_changed`, HTTP REST
  clients get an `ETag`/`If-None-Match`→304 on `GET /tools` and a
  `tools_changed` SSE event on `GET /tools/events`. Keep-last-valid-on-reload /
  clear-on-first-load contract.
- JSON Schema for `tool_specs.json` (`tool_specs.schema.json`), referenced via
  `"$schema"` for editor validation/autocomplete.
- Per-tool `enabled` flag (authored in the spec) replaces the
  `SIEBEL_ALLOW_WRITE` / `SIEBEL_ALLOW_DELETE` / `SIEBEL_ALLOW_EXTERNAL`
  access-gate env vars. The bundled spec ships read-only by default (7
  write/delete/external tools `enabled: false`).
- Framework/handler layering refactor: shared helpers move out of `handlers/`
  into framework modules (`common.py`, `executors/`, `kinds.py`, `renderers.py`).
  Framework code no longer imports from `handlers/` (pinned by
  `tests/test_framework_no_handler_imports.py`).
- `bc_read` executor; `get_record` and `get_record_with_children` migrated to
  it (per-mode render family + per-mode bind keys).
- Atomic `ToolSnapshot` (swapped under a lock; carries `spec_version` and a
  SHA-256 `content_hash` of the exposed tool list).

### Changed
- Migrated to mcp 2.x (`on_list_tools`/`on_call_tool` constructor kwargs).
- `get_query_syntax`'s `user_question` argument is now optional.

## [0.1.0] - 2026-10-13

Initial release. MCP server for Oracle Siebel CRM 26.2+.

### Added
- stdio (`mcp-siebel`) and HTTP/SSE (`mcp-siebel-http`, the `[http]` extra)
  transports.
- SSO-header auth (`SIEBEL_SSO_HEADER`); server-side per-session Siebel
  authentication.
- The initial tool set: query/count, get/list records, describe, create/update/
  delete records, attachments, aggregate, web search, calculate date, get query
  syntax.
- Auth-probe (`SIEBEL_PROBE_BUSINESS_OBJECT`/`_COMPONENT`) to validate the SSO
  identity with a real data query.
- `MCP_API_TOKEN` bearer guard on the HTTP server.
- Bundled Siebel system prompt; `SIEBEL_SYSTEM_PROMPT_PATH` override.
- Prometheus `/metrics`, `/health`.
- Demo mode (`SIEBEL_DEMO_ENABLED`) serving sample data without Siebel I/O.

[0.2.1...v0.2.2]: https://github.com/People-at-Work-Systems/mcp-siebel/compare/v0.2.1...v0.2.2
[0.2.2...v0.2.3]: https://github.com/People-at-Work-Systems/mcp-siebel/compare/v0.2.2...v0.2.3
[0.2.0...v0.2.1]: https://github.com/People-at-Work-Systems/mcp-siebel/compare/v0.2.0...v0.2.1
[0.1.0...v0.2.0]: https://github.com/People-at-Work-Systems/mcp-siebel/compare/v0.1.0...v0.2.0