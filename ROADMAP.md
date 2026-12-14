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
| Employee responsibility names in the caller's Siebel visibility | | ● | | | | | |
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
| Personal Siebel sign-in via Keycloak (authorization code + PKCE) | | ● | | | | | |
| Per-user Siebel execution, token lifecycle and session isolation | | ● | | | | | |
| Service-account access for approved machine workloads | | | | | | | |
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

## 0.2.3 — Personal Siebel sign-in and employee responsibilities

**Required outcome.** Every eligible Siebel user can sign in through the
configured Keycloak identity provider and use the MCP server with their own
Siebel identity. Siebel enforces the user's existing record visibility and
permissions on every downstream call. User onboarding uses the organization's
identity mapping and supports additional users without code changes or a
per-user client registration.

- **Personal authentication.** Use browser-based authorization code with
  PKCE (S256). [Validate the caller for the MCP
  resource](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)
  and obtain a separate Siebel access token for the same person. Pick and
  verify the [delegated
  flow](https://www.keycloak.org/securing-apps/token-exchange) supported by
  the target Keycloak and Siebel installation. Siebel introspects the token
  at the Application Interface on every downstream call. Credentials, codes
  and tokens stay outside tool arguments and model-visible responses.
- **Per-user sessions.** Bind the verified caller, transport and application
  session to the same person. Isolate downstream tokens, refresh state,
  Siebel clients and visibility-dependent caches. Reject identity
  mismatches, expired access and unprovisioned mappings. Reauthentication
  and logout must preserve isolation. An authenticated technical OAuth
  client may support delegation; the Siebel data request must still run as
  the person.
- **Responsibility lookup.** Provide an operator-enabled, read-only tool for
  the signed-in user's visible responsibility assignments. Derive self from
  the verified Siebel login. Any separately enabled lookup of another
  employee runs with the caller's permissions. Verify the Employee and
  Responsibility mapping, view mode and pagination against the target
  installation. Responsibility names describe assignments and are unsuitable
  as a substitute for Siebel authorization.
- **Machine access.** Keep service-account operation available as a separate
  deployment profile for explicitly approved machine workloads. Personal
  sessions cannot fall back to a shared account. Machine access does not
  satisfy the release acceptance.
- **Release acceptance.** Run the same read operation concurrently as two
  ordinary users with different visibility. Compare results with their
  individual Siebel reference sessions and confirm both effective logins on
  the Siebel side. Verify denied access, cross-session isolation, token
  expiry or renewal, logout and the onboarding of another eligible account
  without a server code change. Report target-system acceptance separately
  from automated tests.
- **Dependencies.** Eligible users are the Siebel users the organization
  approves for this deployment, including regular users with restricted
  rights. Every existing Siebel account needs a reachable Keycloak sign-in
  (for example via directory integration or identity brokering) and a unique
  mapping to its existing Siebel login; an unmapped or locked account gets no
  substitute user. For classic Siebel REST Inbound, Oracle documents
  [introspection at the Application Interface and SSO on the Object Manager
  and security
  adapter](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.10/szsec/c-Using-OAuth-with-REST-Inbound-Web-Services.html);
  the target installation's version, mapping and effective visibility must
  be confirmed on the deployed path.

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
  API keys and tenants are deliberately left to the host. The personal
  Siebel sign-in planned for 0.2.3 is a separate, Siebel-facing mechanism.
- **Gateway / trusted upstream identity** — accept an identity that a trusted
  host has already resolved and verified upstream (for example a username set
  by an SSO gateway) instead of requiring username and password through
  `authenticate`. It is the first implementation built on the auth hook. The
  server itself does no caller-facing IdP or token handling; the personal
  Siebel sign-in planned for 0.2.3 is a different system boundary. A
  shared `MCP_API_TOKEN` does not identify an individual Siebel user.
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
