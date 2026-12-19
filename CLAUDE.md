# CLAUDE.md — mcp-siebel

Guidance for Claude Code working in this repo. Read this first; it is the map of
the project, the architecture, the invariants that must not be broken, and how to
run things.

## What this is

mcp-siebel is an MCP (Model Context Protocol) tool server for Oracle Siebel
26.2+. The tool set is **spec-driven**: a JSON file (`src/mcp_siebel/specs/tool_specs.json`)
defines every tool — its kind, description, `input_schema`, per-tool `enabled`
flag, and (for the `python` kind) a handler reference. The registry reads it at
startup, resolves a generic executor per tool from the entry's `kind`, and
hot-reloads it on change. Two transports: **stdio** (`mcp-siebel`, development
and test — `sso_header` mode acting as the configured development user) and
**HTTP** (`mcp-siebel-http`, the `[http]` extra — Streamable HTTP at `/mcp` for
production behind an OAuth edge, legacy SSE for development). No tool takes a
username, password, token or session id; sessions are created by the transport
for the resolved caller.

Authoring reference: [`docs/tool-specs.md`](docs/tool-specs.md).
Review/remediation history: [`docs/reviews/`](docs/reviews/).
Roadmap (planning, not commitments): [`ROADMAP.md`](ROADMAP.md).

## Repo layout

```
src/mcp_siebel/
  config.py          AppSettings (env-driven, SIEBEL_ prefix + MCP_API_TOKEN alias);
                     the consolidated JSON config file (SIEBEL_CONFIG) is a source
  auth_config.py     the auth section of the config file: sso_header/oauth2 modes,
                     fail-closed startup rules — dependency-light (stdio-safe)
  tools.py           ToolRegistry, spec loader, _deref, ToolSnapshot, call();
                     python-kind `options` blocks + the validate_options hook
  kinds.py            _KindSpec, _SpecError, _COMMON_FIELDS (no deps on tools/executors)
  common.py          shared framework helpers (_error, _require_auth, _format_arg_errors, …)
  renderers.py        renderer registry + families; validate_render
  siebel_client.py   httpx AsyncClient wrapper; TLS verify; bearer/sso/basic modes;
                     GET-only 401 retry, redacted error logs, opt-in ViewMode
  schema_cache.py     BC descriptor cache
  sessions.py        per-session Siebel client construction (dev SSO client,
                     per-user bearer client, demo) — framework, no handler imports;
                     identity/oauth imported lazily (stdio-safe)
  context.py         correlation middleware (contextvars)
  identity.py        inbound identity: IdentityResolver protocol, CallerIdentity
                     (human / trusted_header) — [http]-gated surface
  oauth.py           EdgeTokenVerifier (JWKS/JWT checks) + UserTokenProvider
                     (token exchange / forward) — [http]-gated surface
  stdio.py            stdio transport (no fastapi import; one process session
                     for the configured development user)
  http_server.py       FastAPI; mode-dependent: legacy SSE + api-token guard
                      (sso_header) / Streamable HTTP at /mcp + bearer-guarded REST
                      with caller-bound sessions (oauth2). REST bodies carry only
                      `arguments`; no /sessions routes, no session ids
  notifications.py    tools/list_changed + REST ETag/SSE fan-out
  watcher.py          watchfiles spec hot-reload watcher
  executors/          one generic executor per kind (bc_query, bc_upsert, bc_read,
                      bc_delete, bc_describe, static_text); _validation.py (bind/required)
  handlers/           the "python"-kind escape hatch (records, children, metadata,
                      responsibilities, util, whoami). Framework code must NOT import
                      from here; optional module-level validate_options(options) is the
                      fail-closed load-time hook for python-kind `options` blocks.
  specs/
    tool_specs.json         the bundled tool spec (the single source of truth)
    tool_specs.schema.json  JSON Schema for editor validation (authoring aid)
    config.schema.json      JSON Schema of the config file (generated from the
                            models by dev/generate_config_schema.py)
  prompts/               siebel-system.md (the system prompt), scope.md and
                         read-only.md (the guardrail sections the server always
                         appends to the instructions)
tests/                 mocked HTTP (no live Siebel needed); fixtures/siebel_26x
                       holds recorded Siebel responses; conftest sets the suite's
                       development user (SIEBEL_SSO_DEV_USER)
docs/                  tool-specs.md, configuration.md (the one config reference,
                       incl. the auth section), deployment-edge.md,
                       keycloak-integration.md (guide for a customer's identity
                       team), oauth2_token_exchange.md, tool-verification.md,
                       windows-service.md, mcp-clients.md, harness/ (the harness
                       docs: architecture, configuration, guardrails,
                       deploy-local, deploy-poc, host-integration, eval,
                       ci-runner), examples/, reviews/, specs/
dev/                   dev/generate_config_schema.py regenerates
                       config.schema.json
harness/               the reference host application of release 0.3.0 (BFF +
                       chat UI + container stack + evaluation tooling),
                       strictly separate from the server — harness/README.md,
                       docs/harness/, the repo Makefile and handoff/0.3.0/;
                       never imported by the server, never in the wheel
```

Entry points: `mcp-siebel` → `stdio:main`; `mcp-siebel-http` → `_http_entry:main`.

## Architecture

**Spec → loader → snapshot → call.** `_load_valid_tools` runs the full pipeline
(parse with duplicate-key detection → `_deref` `$ref` → validate → per-entry kind +
executor + `enabled` resolution) and, on success, builds a fresh
immutable `ToolSnapshot` and swaps the registry's single `_snapshot` reference
under a lock. `list_tools()` and `call()` read that reference exactly once per
request, so a request never mixes data from two spec versions.

**Per-tool `enabled` is mandatory** (fail-closed — no silent default). The
bundled spec sets `enabled: false` on the write/delete/external tools and on
`get_employee_responsibilities` (read-only by default) and `enabled: true` on
the rest. `tests/test_tool_annotations.py` holds the per-tool list.

**No session tool, no credential arguments.** `authenticate` and the
`establishes_session` spec field are gone (a spec carrying the field fails to
load with an explanatory message), and a tool property named like a credential
or a session id (`username`, `password`, `passwd`, `token`, `access_token`,
`secret`, `credential`, `session_id`, case-insensitive, checked on the resolved
schema) is a load error. Sessions are created by the transport for the resolved
caller: one process session on stdio, one per SSE connection, one per principal
on the oauth2 REST surface, one shared development-user session on the
`sso_header` REST surface. `sessions.py` builds the per-session Siebel client
(dev SSO client for `SIEBEL_SSO_DEV_USER`, per-user bearer client with the
session-scoped token provider, demo session); `_require_auth` reports
"No Siebel session for this connection." without naming any tool.

**Argument validation at call time.** `call()` hot-reloads, then validates
`arguments` against the tool's resolved `input_schema` (a `Draft202012Validator`
built per tool at load time and cached on `ToolSnapshot.validators`) before
dispatch, returning a specific param/expected/received error (via
`_format_arg_errors`) — not the internal mask. `additionalProperties: false`
is set on every bundled top-level `input_schema`; `page_size` is min 1 / max 100
and `offset` min 0.

**Bind pins win.** `bind` fixes values merged as `{**args, **bind}` — a pinned
key cannot be overridden by the caller. Bound keys are disjoint from
`input_schema.properties` (enforced at load), so a caller supplying a bound key
is rejected as an unknown property.

**Allowed/required options are enforced once, centrally** in `_load_valid_tools`
from each `_KindSpec`; the per-executor `validate` callbacks hold only
kind-specific logic (enums, render family, bind, bind types).

**Python-kind `options` blocks.** A `python` entry may carry an `options`
object (string keys). `ToolRegistry.call` hands it to the handler via
`ctx.tool_options`, taken from the same snapshot as the handler (atomicity).
A handler module may offer `validate_options(options)`; the loader calls it on
EVERY load — including entries without a block (then `{}`) — so a handler can
reject a spec omitting required options at load time. An options-only change
swaps the snapshot without bumping `spec_version`/firing `tools/list_changed`.

**Hot-reload.** A `watchfiles` watcher (started by both transports) plus a
lazy mtime fallback in `list_tools()`/`snapshot()`/`call()` rebuilds the
snapshot on a spec change. Keep-last-valid-on-reload / clear-on-first-load: a
failed reload keeps the last valid set serving and logs; a failed first load
aborts startup (non-zero exit). `call()` reloads before dispatch too, so a
tool flipped to `enabled: false` is refused even with no prior `list_tools()`.

**`_deref` rules.** Only `#/$defs/<name>` refs; cycles rejected; a `$ref` with
sibling keys rejected (merge the definition instead); `$ref` chain depth capped
at 100 (a deeper non-cyclic chain is a load error, not a crash).

**Configuration.** One consolidated JSON file (`SIEBEL_CONFIG` /
`mcp-siebel-http --config`): the flat `AppSettings` keys plus the `auth`
section. Precedence CLI → env → `.env` → file → default; read once at startup,
never hot-reloaded. Secrets never live in the file (a secret there is a
startup error; the OAuth client secret is referenced by env-var name).
`specs/config.schema.json` is generated from the models and kept in sync by a
test. Examples: `config.dev.example.json`, `config.prod.example.json`.

**Auth modes** (`docs/configuration.md`, `docs/deployment-edge.md`). The
`auth` section (fail-closed) selects the Siebel-side mode: `sso_header`
(development and test only — the server acts as the one configured development
user `SIEBEL_SSO_DEV_USER`, required there and refused in `prod`) or `oauth2`
(production): the OAuth edge forwards the user's access token;
`EdgeTokenVerifier` checks it locally (JWKS, issuer, expiry, audience, scopes,
typ=Bearer), `UserTokenProvider` obtains the per-user Siebel token (RFC 8693
exchange or audience-checked forward — never a fallback to a shared/technical
identity), and Streamable HTTP at `/mcp` is the MCP transport with
principal-bound sessions (the legacy SSE transport is not served in this
mode). No login/redirect/callback endpoint exists in the server — the edge
authenticates the person.

**Server-instruction guardrails.** `system_prompt.load_instructions` always
appends `prompts/scope.md` and — when every exposed tool is `readOnlyHint:
true` — `prompts/read-only.md`, even to a custom `SIEBEL_SYSTEM_PROMPT_PATH`
prompt (a custom prompt cannot drop them). Both are computed once at startup;
a hot-reload that enables a write tool reaches the text only after a restart.
They steer the model; the hard limit is the tool set.

**TLS.** `SiebelClient` verifies the Siebel certificate by default
(`SIEBEL_VERIFY_TLS=true`; `SIEBEL_CA_BUNDLE` overrides to a CA bundle path).
`verify=False` is never hardcoded; dev-only opt-out via `SIEBEL_VERIFY_TLS=false`.

**Token guard.** `MCP_API_TOKEN` (alias `SIEBEL_API_TOKEN`) guards the HTTP
server in `sso_header` mode when set; `/sse` and `/messages/` are guarded too
(the mounted `/messages/` sub-app via a scoped middleware). The HTTP server logs
a startup warning when no token is set; in `oauth2` mode the token is ignored.

## Invariants pinned by tests (do not break)

- **`tests/test_packaging.py`** — `import mcp_siebel.stdio` must not pull
  `fastapi`/`prometheus_fastapi_instrumentator` (nor the oauth/http modules:
  `mcp_siebel.oauth`, `mcp_siebel.identity`, `mcp_siebel.http_server`) into
  `sys.modules` (those are `[http]`-gated); `auth_config` stays dependency-light
  (no fastapi/jwt); the prompt files ship with the package. Do not add such an
  import to `__init__.py`, `stdio.py`, `tools.py`, `sessions.py`, or
  `common.py` (the [http]-gated pieces in `sessions.py` are imported lazily).
- **`tests/test_auth_config.py` / `test_config_file.py` /
  `test_config_schema.py` / `test_oauth2_http.py`** — every configuration and
  auth startup rule (secrets in the file, the dev-user rules, prod+sso_header,
  HTTPS, TLS, demo, stdio+oauth2); precedence; both example files; the schema
  sync; the oauth2 surface (401 challenge, RFC 9728, principal-bound
  sessions, arguments-only REST bodies, no legacy SSE in oauth2).
- **`tests/test_implicit_sessions.py`** — the session-free world: no session
  tool, `establishes_session`/credential-property load errors, implicit
  sessions per transport, REST `session_id` body → 400, no session ids in any
  schema or result.
- **`tests/test_python_options.py`** — the `options`/`validate_options`
  contract incl. the always-run rule (a spec omitting required options fails
  at load, not at the first call).
- **`tests/test_framework_no_handler_imports.py`** — framework code
  (`tools`, `kinds`, `common`, `renderers`, `executors/`, `sessions`, `context`,
  `notifications`, `watcher`, `siebel_client`, `schema_cache`) must not import
  from `mcp_siebel.handlers`. Handlers are the escape hatch, not a framework
  dependency.
- **`tests/test_harness_separation.py`** (server suite) and
  **`harness/backend/tests/test_separation.py`** (harness suite) — the
  harness/server separation, both directions: no file under `src/mcp_siebel`
  imports the harness package, and the harness (source, dev scripts, tests)
  never imports `mcp_siebel`; the wheel's `packages` stay
  `["src/mcp_siebel"]`, so nothing under `harness/` ships with the server. The
  harness talks to the server only through the public MCP interface.
- **`tests/test_no_sibling_refs.py`** — the bundled spec has no `$ref` with
  sibling keys.
- **`tests/test_spec_schema.py`** — the JSON Schema's render enums cover every
  renderer; the schema's kinds match the registry's `_KINDS`; `enabled` is
  required (no default).
- **`tests/test_tool_specs.py`** — every bundled entry declares a known kind
  with valid options, resolves a real handler (for `python`), and carries an
  explicit `enabled`; every bundled entry loads.
- **`tests/test_system_prompt.py`** — the guardrail sections are always
  appended, even to a custom prompt.

## Running things

```bash
uv sync --extra dev          # install runtime + dev/http extras
uv run python -m pytest -q   # full suite (mocked HTTP — no live Siebel)
uv run ruff check src tests
uv run mypy src              # src only; tests carry pre-existing annotation debt
```

Configuration is env-driven (`SIEBEL_` prefix; `MCP_API_TOKEN`/
`SIEBEL_API_TOKEN` alias) with one consolidated JSON file on top
(`SIEBEL_CONFIG`). Full reference: [`docs/configuration.md`](docs/configuration.md);
client setup: [`docs/mcp-clients.md`](docs/mcp-clients.md).

## Conventions

- **No tool names in `tools.py`/`executors/`/`kinds.py`/`common.py`.** Adding a
  tool is a spec edit (and, for the `python` kind, a handler function); the
  framework stays name-free.
- **No tool takes credentials or session ids** — the loader rejects such
  properties at load time; signing in is the transport's job.
- **Model-facing text lives in the spec or under `prompts/`**, never in Python
  code.
- **The harness stays separate** — its own directory (`harness/`), package
  (`mcp-siebel-harness`), dependencies, CI (`harness.yml`, `harness-e2e.yml`)
  and checks (`make test` from the repo root). The server never imports it, a
  server install never pulls it in, and a server change for the harness is
  not made without a recorded decision (0.3.0 needed none). Harness checks:
  `make test`; the container stack: `make certs && make up`, `make e2e`, the
  `eval-*` targets (see `harness/README.md`). The server's own checks above do
  not run the harness.
- **Match the surrounding code** — comment density, naming, the `_`prefixed
  internal helper style, `from __future__ import annotations` at the top.
- **Commits** end with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
  Don't push unless asked.
- The bundled spec is normalized to a conventional key order (description, kind,
  enabled, …kind-specific options…, input_schema last); `json.dumps(indent=2,
  ensure_ascii=True)` with no trailing newline round-trips it cleanly.
