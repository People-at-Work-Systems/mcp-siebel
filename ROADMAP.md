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
| Employee responsibility names (read-only, operator opt-in) | | ● | | | | | |
| Batch / multi-BC tool | | | | | | | ● |
| **CLI & operability** | | | | | | | |
| `--list-tools` | | | ● | | | | |
| `--check-config` | | | ● | | | | |
| `--validate-spec <file>` | | | ● | | | | |
| `/ready` vs `/health` split | | | ● | | | | |
| Structured, documented log format | | | ● | | | | |
| **Publishing** | | | | | | | |
| Enable PyPI publishing in the release workflow | | | ● | | | | |
| Published container image | | | ● | | | | |
| **Extensibility** | | | | | | | |
| External tool specs | | | | ● | | | |
| Embedding guide | | | | ● | ○ | | |
| **Identity seams** | | | | | | | |
| Pluggable auth hook | | | | | ● | | |
| Gateway / trusted upstream identity | | | | | ● | | |
| Keycloak client credentials for classic Siebel REST (service account) | | ● | | | | | |
| Delegated Siebel user sign-in (authorization code + PKCE, subject to demand) | | | | | | | ● |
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

## 0.2.3 — Keycloak service account and employee responsibility lookup

**Goal.** Demonstrate one read-only business use case against the classic
Siebel REST API using a technical Siebel identity. Every downstream request in
this mode runs with that account's visibility.

- **Outbound OAuth 2.0 client credentials.** The server obtains a short-lived
  access token from the configured Keycloak realm and sends it to the
  configured Siebel REST endpoint. The client secret and access token stay on
  the server. Obtain a new token before expiry. Bind a session only after a
  protected Siebel read succeeds. Keep the existing Siebel session-token
  mechanism distinct. Document the identity boundary of the existing
  SSO-header mode.
- **Deployment requirements.** Configure
  [OAuth for REST Inbound](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.10/szsec/c-Using-OAuth-with-REST-Inbound-Web-Services.html)
  on the target Siebel Application Interface, the required SSO settings on the
  Object Manager and security adapter, the trust chain and the mapping from
  the introspected identity to the intended technical Siebel login. The
  classic Siebel endpoint performs introspection in Oracle's documented
  configuration. The HTTP transport token guards entry to the MCP service.
  Individual end-user delegation is a separate capability.
- **Employee responsibility names.** Add an operator-enabled, read-only
  `get_employee_responsibilities(login)` tool, disabled in the bundled
  specification. Query the visible employee by exact login, then read the
  linked responsibility names under that employee. The candidate mapping is
  `Employee ERM / Employee / Responsibility` with `Login Name`, `Id` and
  `Name`. Verify it against the target repository. Use a configured GET view
  mode only where supported; [integration-object visibility takes
  precedence](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.7/szapi/c-About-Access-Controls-for-Siebel-Business-Component-REST-Requests-ti1018560.html).
  Follow child pagination up to a documented limit and indicate incomplete
  results. Distinguish an empty assignment list, an employee outside the
  caller's visible results and an unavailable resource. The output describes
  visible assignments and makes no authorization decisions.
- **Acceptance.** On an identified Siebel release, demonstrate a protected
  read under the expected service account, a denied control case, token
  renewal, and a responsibility list matching a known reference employee in
  the same visibility context. Report automated test results and
  target-system verification separately. Keep delegated authorization code +
  PKCE as a future option if individual Siebel visibility is required.

Oracle introduced [Siebel AI
Connectors](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.8/szsig/siebel-ai-connectors.html)
in Siebel CRM [26.7](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.7/szwhn/wn-26-7.html).
They publish selected Siebel Open Integration REST operations as MCP tools.
This project targets the classic Siebel REST endpoint directly and offers
stdio access and composed tools such as employee responsibility lookup.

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
- **Enable PyPI publishing in the release workflow** — the workflow already
  cuts a GitHub Release on a `v*` tag; the deferred PyPI step is turned back
  on, replacing the git-install instructions.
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
  API keys and tenants are deliberately left to the host. The outbound
  service-account authentication planned for 0.2.3 is a separate,
  Siebel-facing mechanism.
- **Gateway / trusted upstream identity** — accept an identity that a trusted
  host has already resolved and verified upstream (for example a username set
  by an SSO gateway) instead of requiring username and password through
  `authenticate`. It is the first implementation built on the auth hook. The
  server itself does no caller-facing IdP or token handling; the outbound
  service-account authentication planned for 0.2.3 is a different system
  boundary. A shared `MCP_API_TOKEN` does not identify an individual Siebel
  user.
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
- **Delegated Siebel user sign-in (authorization code + PKCE)** — on-request
  work; the decision criterion is "personal Siebel visibility required". It
  brings redirect/callback handling, per-user session binding, token expiry
  and tests with two users holding different visibility. An access token
  passed as a tool argument is not a foreseen fallback — the OAuth term
  "grant" does not describe handing over an existing token.

## Out of scope (host responsibility)

These belong to the architecture around the server. They are only revisited if
a host project shows it cannot handle them itself.

- **Redis `SessionStore`** — shared session state for multiple replicas.
- **Per-key scopes and rate limits** — better enforced at the gateway or
  reverse proxy.
- **Multi-tenancy** — one process serving several Siebel backends. Run one
  instance per Siebel instead.
