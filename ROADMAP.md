# Roadmap

A living planning document for mcp-siebel. It is **not a commitment**: the
project is a work in progress and ships breaking changes without notice (see
the README disclaimer). Use it to coordinate direction; track what actually
landed in [`CHANGELOG.md`](CHANGELOG.md).

Legend for the matrix: **✓** shipped · **●** slotted for that release · **○**
partial work lands there · **–** not planned · blank = not yet slotted.

## Feature × release matrix

| Feature | 0.2.2 | 0.2.3 | 0.3.0 | 0.4.0 | 0.5.0 | 0.6.0 | Future |
|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|
| **Tool-set gaps** | | | | | | | |
| Attachment download | ✓ | | | | | | |
| "Scroll all" cursor helper | ✓ | | | | | | |
| Repository discovery (REST-enabled BO/BC) | ✓ | | | | | | |
| Employee responsibilities lookup | | ● | | | | | |
| Batch / multi-BC tool | | | | | | | ● |
| **CLI & operability** | | | | | | | |
| `--list-tools` | | | ● | | | | |
| `--check-config` | | | ● | | | | |
| `--validate-spec <file>` | | | ● | | | | |
| `/ready` vs `/health` split | | | ● | | | | |
| Structured, documented log format | | | ● | | | | |
| **Publishing** | | | | | | | |
| PyPI publish (first `v*` tag → workflow) | | | ● | | | | |
| Published container image | | | ● | | | | |
| **Extensibility** | | | | | | | |
| External tool specs | | | | ● | | | |
| Embedding guide | | | | ● | ○ | | |
| **Identity seams** | | | | | | | |
| Pluggable auth hook | | | | | ● | | |
| Gateway / SSO header passthrough | | | | | ● | | |
| OAuth2 / Keycloak (Siebel-side auth) | | ● | | | | | |
| **MCP surface & observability** | | | | | | | |
| MCP `resources` | | | | | | ● | |
| MCP `prompts` | | | | | | ● | |
| OpenTelemetry tracing | | | | | | ● | |
| **Host responsibility (out of scope)** | | | | | | | |
| Redis `SessionStore` | | | | | | | – |
| Per-key scopes and rate limits | | | | | | | – |
| Multi-tenancy | | | | | | | – |

## 0.2.2 — Tool-set gaps

**Shipped in 0.2.2** — see [`CHANGELOG.md`](CHANGELOG.md).

**Theme:** close the most visible gaps in the bundled tool set.

- **Attachment download** — a counterpart to the existing `upload_attachment`
  (currently disabled). It follows the same fail-closed `enabled` convention.
  It needs a size cap and a decision on returning content versus a reference.
- **"Scroll all" cursor helper** — pagination over `query_data` with an upper
  bound on the number of records fetched.
- **Repository discovery (REST-enabled BO/BC)** — builds on
  `list_business_objects` and `describe_repository`, so clients can find what
  is actually exposed.

## 0.2.3 — Employee responsibilities & OAuth2

**Theme:** extend the identity story — look up what a Siebel employee may do,
and move Siebel-side authentication to OAuth2 with Keycloak.

- **Employee responsibilities lookup** — a new `get_employee_responsibilities`
  tool (read-only, `enabled: true`) taking a `login` name. It chains two REST
  calls: first
  `GET /data/Employee ERM/Employee?ViewMode=Organization&fields=Id,Login Name&searchspec=([Login Name] = '<login>')`
  (a 404 becomes a "user not found" error), then
  `GET /data/Employee ERM/Employee/<id>/Responsibility?ViewMode=Organization&fields=Name`
  returning the responsibility names. First multi-call `python`-kind handler;
  `ViewMode=Organization` is new surface — `_query_params` in `siebel_client.py`
  never sends it today, so the handler adds it or the query-param plumbing gains
  a `view_mode` argument.
- **OAuth2 authentication with Siebel (Keycloak)** — a full server-side OAuth2
  flow: the server obtains/validates tokens from a Keycloak realm and uses them
  for Siebel REST calls. Three grants — client credentials (machine-to-machine),
  authorization code + PKCE (interactive user login), and token passthrough
  (`authenticate` accepts an access token instead of a password) — with token
  introspection at the IdP before a session is bound. Reintroduces the
  `oauth_client_id` / `oauth_client_secret` / `keycloak_token_url` settings
  (removed as never-read stubs in 0.2.1) and adds an OAuth2 mode to
  `SiebelClient` beside the existing `sso` mode. The MCP-transport guard stays
  `MCP_API_TOKEN`; caller-facing identity seams remain a 0.5.0 concern.

## 0.3.0 — CLI, operability & publishing

**Theme:** make the server easy to check, run and install.

- **`mcp-siebel --list-tools`** — prints the resolved tool set with kind and
  enabled state.
- **`mcp-siebel --check-config`** — validates env and spec without starting a
  server. It exits non-zero on failure so it works in CI.
- **`mcp-siebel --validate-spec <file>`** — validates an external spec against
  the schema, which fits the `feat/external-tool-specs` work.
- **`/ready` vs `/health` split** — `/health` means the process is up;
  `/ready` means Siebel is reachable.
- **Structured logs** — the existing correlation id plus a documented log
  format, so a host can ingest them.
- **PyPI publish** — the first `v*` tag fires the release workflow, replacing
  the git-install instructions.
- **Published container image** — an image for the HTTP/SSE transport,
  stateless and single-replica by default.

## 0.4.0 — Extensibility

**Theme:** let a host project adapt mcp-siebel to its own needs without forking
or patching it.

- **External tool specs** — a host supplies its own tool-spec file that is
  layered over the bundled one: it can add tools, override descriptions and
  schemas, and switch tools on or off via `enabled`. The bundled spec stays
  untouched, and the existing validation, fail-closed `enabled` and
  hot-reload rules apply to the combined result.
- **Embedding guide** — documentation for integrating the server into another
  project, covering both ways of running it (mounted in a host app, or as a
  separate sidecar process). It lists which environment variables and spec
  files the host owns, and what the server guarantees.

## 0.5.0 — Identity seams

**Theme:** let a host decide who a caller is, without mcp-siebel growing user
management. Siebel keeps enforcing what each user may see, as it does today.

- **Pluggable auth hook** — one narrow interface: a callable that receives the
  incoming request and returns a caller identity or rejects the request. The
  default stays today's `MCP_API_TOKEN` check. A host such as UnifiedCRM or a
  gateway supplies its own callable. This is the only auth extension point;
  API keys and tenants are deliberately left to the host; Siebel-facing
  OAuth2 lands in 0.2.3.
- **Gateway / SSO header passthrough** — accept an identity already resolved
  upstream (for example a username set by an SSO gateway) instead of requiring
  username and password through `authenticate`. The server does no caller-facing
  IdP or token handling itself (Siebel-facing OAuth2 is 0.2.3). It is the first
  implementation built on the auth hook.
- **Embedding guide update** — add the auth section: how to plug in a hook and
  how to run behind a gateway.

## 0.6.0 — MCP surface & observability

**Theme:** expose more of what the server knows to MCP clients, and make it
observable. Both are additive and optional.

- **MCP `resources`** — expose repository metadata (business objects,
  components, fields) as MCP resources, so clients can read it directly
  instead of calling a tool.
- **MCP `prompts`** — publish reusable prompt templates, starting with the
  bundled Siebel system prompt.
- **OpenTelemetry tracing** — spans for tool calls and Siebel requests, tied
  to the existing correlation id. It ships as an optional extra and is imported
  lazily, so a base install pulls no tracing dependencies. The packaging test
  is extended to cover it.

## Future / on request

- **Batch / multi-BC tool** — query or update several business components in
  one call.

## Out of scope (host responsibility)

These belong to the architecture around the server. They are only revisited if
a host project shows it cannot handle them itself.

- **Redis `SessionStore`** — shared session state for multiple replicas.
- **Per-key scopes and rate limits** — better enforced at the gateway or
  reverse proxy.
- **Multi-tenancy** — one process serving several Siebel backends. Run one
  instance per Siebel instead.
