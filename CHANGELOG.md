# Changelog

All notable changes to mcp-siebel are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased] — 0.2.3: personal Siebel sign-in (OAuth2) and responsibilities

### Added
- **Auth config file (`SIEBEL_AUTH_CONFIG`)** selecting the Siebel-side auth mode:
  `sso_header` (the 0.2.2 trusted-header behaviour, dev only) or `oauth2`
  (personal sign-in behind the OAuth edge). Read once at startup with fail-closed
  rules (prod+sso_header, non-HTTPS, TLS verification off in prod, demo mode and
  stdio+oauth2 all refuse to start); secrets are referenced by env-var name and
  never appear in a repr, log or error message. `--auth-config` as a CLI
  alternative on `mcp-siebel-http`. Bundled JSON schema; `/health` reports the
  mode and environment. See `docs/auth-config.md`.
- **oauth2 mode**: the edge forwards the user's access token; the server verifies
  it itself (JWKS signature, issuer, expiry, audience, scopes, typ=Bearer — ID
  tokens and its own client-credentials token rejected). Streamable HTTP at
  `/mcp` is the production MCP transport (sessions bound to the principal); the
  REST surface keeps its exact request/response shape with the same token
  verification replacing `MCP_API_TOKEN`; the legacy SSE transport is not served.
  RFC 9728 protected-resource metadata published unless the edge handles MCP
  authorization. Per-user Siebel token via RFC 8693 token exchange (verified:
  same sub, audience, no lifetime/scope growth) or forward (audience-checked) —
  never a fallback to a shared or technical identity. `pyjwt[crypto]` is now an
  explicit `[http]` dependency.
- **`get_employee_responsibilities`** (enabled: false, operator opt-in, no
  arguments): the signed-in user's visible responsibility names — identity from
  the verified session, exact-login search with `ViewMode`, uniqueness before
  use, diagnostic child pagination (duplicate/regressing/unusable cursors
  reported, truncation flagged), error classes distinguished (no blanket
  "404 = user not found"). The mapping (Employee ERM / Employee / Responsibility, field names,
  view mode) lives in the spec entry's `options` block, validated at load
  time by the handler's `validate_options` and hot-reloaded with the spec;
  `ViewMode` is an opt-in query parameter (0.2.2 request shapes unchanged).

### Security
- `sso_header` mode is documented as non-production (README, docs, system
  prompt): it trusts a caller-supplied username and never checks the password
  against Siebel. Refused in `environment: prod`.
- Session ownership: in oauth2 mode a session id alone grants nothing — REST
  sessions are bound to the verified principal, streamable sessions to
  `(principal, Mcp-Session-Id)`, and a foreign principal gets the same answer as
  an unknown session. DELETE on `/mcp` releases the per-user Siebel client,
  caches and session-scoped tokens.
- Siebel client hardening: 401 retries are GET-only and one-shot after a fresh
  exchange (writes are never replayed — closing the previous sso-mode POST/PUT/
  DELETE replay); error bodies are truncated and token/secret material masked in
  the logs; a global request gate caps the process-wide load to Siebel.
- The registry forces an empty session-tool schema in oauth2 mode on every
  (re)load — an operator spec cannot re-open identity arguments.

### Notes
- Gate 0 dependencies (edge, client, Keycloak token exchange, Siebel OAuth
  inbound, identity mapping) are documented in `docs/deployment-edge.md`;
  the local edge sandbox lives under `dev/edge-sandbox/`. Live acceptance on a
  real Siebel is pending and tracked separately from the automated suite.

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
[0.2.0...v0.2.1]: https://github.com/People-at-Work-Systems/mcp-siebel/compare/v0.2.0...v0.2.1
[0.1.0...v0.2.0]: https://github.com/People-at-Work-Systems/mcp-siebel/compare/v0.1.0...v0.2.0