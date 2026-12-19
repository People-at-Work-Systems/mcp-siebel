# mcp-siebel 0.3.0 — Harness: implementation plan and brief for Claude Code

Date: 2026-12-17. This document is self-contained. It assumes no knowledge of earlier discussions, plans or briefs. Everything Claude Code needs to plan and build release 0.3.0 is here; where the repository already answers a question, this document says where to look.

---

## 0. How to work

- **Repository:** `People-at-Work-Systems/mcp-siebel` (public, MIT). Local checkout: `/Users/uritter/Development/PaW Development/mcp-siebel`. `main` is at the `v0.2.3` release (`2e74283`).
- **Read first:** `CLAUDE.md` (architecture, invariants, conventions), this document in full, then `ROADMAP.md`, `docs/configuration.md`, `docs/deployment-edge.md`, `docs/oauth2_token_exchange.md`.
- **Language:** everything in the repository is English: code, comments, docs, commit messages, UI default language. The UI additionally ships German.
- **Conventions:** commits end with `Co-Authored-By: Claude Code <noreply@anthropic.com>`. Do not push unless asked. After each step run the checks of the parts you touched (server: `python -m pytest -q`, `ruff check .`, `mypy src/mcp_siebel`; harness: see section 12); commit only when green.
- **Order:** section 3 (prerequisites on `main`) first, then the work packages in section 13 in order, each with its own commit(s).
- **One work package per fresh session, with a handoff at the end of each.** Follow the session and handoff protocol in section 0.1 without exception, from WP0 to the release.
- **When unsure:** do not guess. List open points in the final report.
- **Approvals:** this brief does not approve a production rollout, a release tag, a deployment, or any change to a customer's Keycloak or directory. Files for the customer's Keycloak are examples for their IT to review and apply.

### 0.1 Session and handoff protocol (binding, WP0 to the end)

The release is built in a chain of fresh Claude Code sessions. No session relies on memory of an earlier one; the repository carries everything.

**Files** (all on branch `feat/0.3.0-harness`, committed):

| Path | Content |
|---|---|
| `handoff/0.3.0/PLAN.md` | This document, committed unchanged in WP0. It is the contract; it is changed only by an explicit, recorded decision (see "Changing the plan"). |
| `handoff/0.3.0/STATUS.md` | One table: every work package with status (`open`, `in progress`, `done`, `split`), commit range, date, handoff file. Updated at the end of every session. |
| `handoff/0.3.0/WP<n>-handoff.md` | The handoff written at the end of work package `<n>` (e.g. `WP0-handoff.md`, `WP2a-handoff.md` for a split package). |
| `handoff/0.3.0/WP<n>-interim.md` | Only if a session must stop before its work package is done (context running out, blocker). The next session continues the same work package from it. |
| `handoff/0.3.0/DECISIONS.md` | Running log of every decision taken during implementation that this plan did not fix (date, WP, decision, reason, alternatives). Append-only. |

**Starting a session.** Each session reads, in this order: `CLAUDE.md`, `handoff/0.3.0/PLAN.md`, `handoff/0.3.0/STATUS.md`, `handoff/0.3.0/DECISIONS.md`, the latest `WP<n>-handoff.md` (and a `WP<n>-interim.md` if one exists for the package being continued). Before changing anything it verifies the state the handoff claims: `git log --oneline` shows the listed commits, the working tree is clean, and the verification commands listed in the handoff pass. If they do not, it stops and reports the mismatch instead of building on it.

**Ending a session.** A work package is only done when all of this is true, in this order:

1. its "Done when" criteria (section 13) are met and the checks are green;
2. its commits are made;
3. `WP<n>-handoff.md` is written (template below), `STATUS.md` is updated, new decisions are appended to `DECISIONS.md`;
4. these three files are committed in a separate commit `chore(handoff): WP<n> handoff`;
5. the session's last message to the user contains the exact start prompt for the next session (template below).

**Handoff template** (`WP<n>-handoff.md`; English; self-contained; no secrets, tokens, passwords or customer data):

```markdown
# WP<n> handoff — <title>

## State
- Branch / last commit: feat/0.3.0-harness @ <sha>
- Commits of this WP: <sha> <subject>, ...
- Status: done | split (remaining part: WP<n>b) | interim

## What was built
- <component>: <files/directories>, <one line on what it does>

## How to verify (must pass at the start of the next session)
- <exact commands, e.g. cd harness/backend && uv run pytest -q; make up; curl ...>
- Expected results: <short>

## Deviations from PLAN.md
- <deviation> — reason — recorded in DECISIONS.md (yes/no)

## Known issues and open points
- <issue> — impact — suggested handling

## Environment notes
- <ports, hostnames, certificates, .env keys the next session needs; values only if they are non-secret placeholders>

## Next work package
- WP<n+1> — <title> (PLAN.md section 13)
- Inputs it relies on from this WP: <list>
- First steps: <3–5 concrete steps>
- Watch out for: <pitfalls found so far>
```

**Start prompt for the next session** (the session prints it filled in):

```text
Continue release 0.3.0 of mcp-siebel in /Users/uritter/Development/PaW Development/mcp-siebel on branch feat/0.3.0-harness.
Read, in this order: CLAUDE.md, handoff/0.3.0/PLAN.md, handoff/0.3.0/STATUS.md, handoff/0.3.0/DECISIONS.md, handoff/0.3.0/WP<n>-handoff.md.
Verify the state with the commands in that handoff before changing anything.
Then do WP<n+1> exactly as PLAN.md section 13 describes, follow the session and handoff protocol in PLAN.md section 0.1, and end with WP<n+1>-handoff.md and the start prompt for the session after it.
```

**First session (WP0).** The maintainer starts it with this document attached or saved locally, and this prompt:

```text
Read CLAUDE.md in /Users/uritter/Development/PaW Development/mcp-siebel and the attached plan for release 0.3.0 in full.
Do WP0 exactly as the plan describes (section 3 and section 13), including saving the plan unchanged as handoff/0.3.0/PLAN.md on the new branch feat/0.3.0-harness.
Follow the session and handoff protocol in section 0.1, and end with WP0-handoff.md and the start prompt for the WP1 session.
```

**Size of a session.** A work package that will not fit one session is split at a commit boundary into `WP<n>a`, `WP<n>b`, … before work starts (record the split in `STATUS.md` and `DECISIONS.md`); each part ends with its own handoff. If a session runs short unexpectedly, it commits what is green, writes `WP<n>-interim.md` (same template, status `interim`, with the exact point to resume), commits it and prints the start prompt for continuing the same package. Never leave uncommitted work between sessions.

**Changing the plan.** `PLAN.md` changes only when the maintainer decides so, or when a session finds the plan cannot work as written. In the second case the session stops, explains the problem in its handoff and asks the maintainer; after the decision, the change is made in `PLAN.md` in its own commit (`docs(plan): ...`) and logged in `DECISIONS.md`.

**At the end.** WP9 writes `WP9-handoff.md` as the final report (section 17) and adds a release checklist. The `handoff/0.3.0/` directory stays on the feature branch for review; before the release merge to `main` the maintainer decides whether it is removed or moved to `docs/releases/0.3.0/` (record the decision).

---

## 1. Goal and scope of 0.3.0

**Goal.** Ship a lightweight **harness** in the same repository, strictly separate from the MCP server: a browser chat that signs people in through Keycloak and talks to mcp-siebel as that person, with extended guardrails, plus a container stack (Traefik, Keycloak example, Siebel mock) that runs locally with one command and on a customer PoC server with a real domain. The harness is a **reference implementation** of how a host application signs users in and calls mcp-siebel with their own token — the pattern that replaces the `authenticate` tool removed in 0.2.3. It is a PoC-grade example that many people should be able to read and understand.

**In scope:**

1. Harness backend (Python, FastAPI) as Backend-for-Frontend (BFF).
2. Harness frontend (TypeScript, Next.js, Tailwind), English and German.
3. LLM access through a small provider abstraction: OpenAI-compatible `/chat/completions` and Anthropic Messages API, selectable by configuration.
4. Extended guardrails: configurable system prompt, tool permissions per role, topic filter before the LLM, audit log and limits.
5. Container stack with Traefik as reverse proxy: local (mkcert, `*.localhost`) and PoC server (real domain, Let's Encrypt); Keycloak example realm; Siebel mock or a real Siebel; mcp-siebel also published for external MCP clients.
6. **Integration into a customer's existing Keycloak** for a PoC: a guide for the customer's IT, an importable example, and a stack profile that uses the customer's IdP instead of the example Keycloak (section 7).
7. Evaluation tooling ported from the first customer test: prompt suites (EN/DE), ground-truth and tool-smoke scripts.
8. CI: harness unit and frontend checks on GitHub-hosted runners; container end-to-end tests on a self-hosted runner, never for fork pull requests.

**Not in scope (non-goals):** changes to UnifiedCRM (other repository); a client library for host apps; a harness MCP proxy for external clients (external MCP clients talk to mcp-siebel through Traefik directly); production hardening (high availability, backups, monitoring); publishing packages or container images (0.4.0); server features beyond what section 10 allows; any sign-in logic inside the MCP server.

---

## 2. Decisions (taken with the maintainer)

| Topic | Decision |
|---|---|
| Stack | Backend Python + FastAPI; frontend TypeScript + Next.js (App Router) + Tailwind CSS. Python/TypeScript only — no Go code in the repository. |
| Role of FastAPI vs Next.js | FastAPI is the BFF: OAuth, session, LLM, MCP, guardrails, audit. Next.js is UI only, built as a static export and served by FastAPI on the same origin. All security logic lives in one place. |
| OAuth role of the harness | Confidential client (BFF). Tokens stay on the server; the browser only holds an HttpOnly session cookie. |
| LLM | Both OpenAI-compatible and Anthropic, selectable by configuration. |
| Gateway functions | Only for the harness's own browser chat. No MCP proxy, no host API. |
| Host sign-in "consistent with OAuth2" | The harness is the reference; plus a written guide for host apps such as UnifiedCRM. No client library, no UnifiedCRM changes. |
| Extended guardrails | Configurable system prompt; tool permissions per role with user confirmation before any tool that is not read-only; topic filter before the LLM (rules by default, optional LLM classification); audit log and limits. |
| Roles | `siebel-reader` (read-only tools), `siebel-writer` (plus write tools, each with confirmation), `harness-admin` (plus audit-log view). Role-to-tool mapping in configuration. |
| Storage | SQLite in a volume: conversations, audit log, server-side sessions. |
| Chat UI | Streaming, Markdown tables, collapsible tool calls, conversation list, English and German. |
| Siebel | Siebel mock by default; a real Siebel 26.x by configuration. |
| TLS and hostnames | Local: mkcert and `*.localhost`. PoC server: real domain with Let's Encrypt. |
| Existing `dev/edge-sandbox` (nginx) | Replaced by the Traefik stack; mock and realm move there. |
| Example users | Siebel sample users CABLE, CCHENG, MNASH with a `siebel_user` attribute. |
| Downstream strategy in the stack | `token_exchange`. |
| External MCP clients | Traefik publishes mcp-siebel's `/mcp` and its protected-resource metadata for ChatGPT, Claude Desktop, `mcp-remote` and similar. |
| Target | Local plus customer PoC server; not production. |
| From the customer test (Alex's handoff) | chatemu as a behavioural template (re-implemented in Python/TS); prompt suites as evaluation; ground-truth and smoke scripts as tools. |
| CI | GitHub-hosted runners for unit and frontend checks on every push and pull request; end-to-end on a self-hosted runner only for pushes to branches of this repository and manual runs — never for fork pull requests. The runner does not exist yet; the plan documents its setup. |
| Branch | First merge `fix/ci-stdio-dev-user` into `main`, then branch `feat/0.3.0-harness` from `main`. |
| Language | All English. |

Decisions taken by the planner on details (revisit only with a reason, and say so in the report): see section 15.

---

## 3. Prerequisites on `main` (before branching)

### 3.1 Merge the open CI fix

Branch `fix/ci-stdio-dev-user` (one commit `efb091b`, "provide SIEBEL_SSO_DEV_USER for the stdio isolation check") is not on `main`. Merge it into `main` (pull request or fast-forward as the maintainer prefers; ask if unsure). CI on `main` must be green.

### 3.2 Documentation for the customer's Keycloak (urgent, customer asked)

A customer's IT asked which name the Siebel MCP server has in Keycloak. The server's **own** Keycloak client is the confidential client whose ID is configured as `auth.oauth2.downstream.client_id` — `mcp-siebel` in `config.prod.example.json`. It is not the only Keycloak object a deployment needs, and every ID is configurable. Make this explicit in the docs now, on `main`, in one docs commit (or small PR):

1. New `docs/keycloak-integration.md` — the guide for a customer's IT, content as specified in section 7.2 (objects, names, settings, information exchange, verification). Section 7.1 describes the server-side configuration it refers to.
2. `docs/oauth2_token_exchange.md` currently contains only a German Mermaid diagram, and its `rect` lines have no colour (`rect ` alone), which Mermaid does not render. Rewrite it in English: a short introduction, the sequence diagram (participants: user, MCP client, edge, mcp-siebel, Keycloak, Siebel AI REST, Siebel Object Manager; phases: discovery, authorization code + PKCE, tool call with local JWT validation, token exchange vs forward, Siebel call with introspection, refresh/revocation), every `rect` with an explicit colour such as `rect rgb(240,240,240)`, and a table that names which Keycloak client appears at which step (`mcp-siebel` at the exchange, the user-facing client at sign-in, the introspection client at Siebel, the Siebel target client as audience). Link to `docs/keycloak-integration.md`.
3. `docs/deployment-edge.md` ("Keycloak steps") and `docs/configuration.md` (`auth.oauth2.downstream.client_id`, `inbound.audience`, `downstream.audience`, `identity.login_claim`): state explicitly that `mcp-siebel` is the example ID of the server's own confidential client, that it must match the Keycloak client the customer creates, and link to the new guide.
4. `README.md`: one line in the configuration/deployment section pointing to the guide.

Commit: `docs: Keycloak integration guide; the server's client id made explicit; token-exchange diagram in English`.

Then: `git switch -c feat/0.3.0-harness main`, and on that branch create the handoff files from section 0.1: `handoff/0.3.0/PLAN.md` (this document, unchanged), `STATUS.md` (all work packages `open`, WP0 `done`), an empty `DECISIONS.md` with a header, and `WP0-handoff.md`. Commit them as `chore(handoff): WP0 handoff`. WP0's handoff covers both the commits on `main` (section 3.1 and 3.2) and the branch creation; its "Next work package" is WP1.

---

## 4. Guiding principles (binding)

1. **Strict separation.** The harness lives under `harness/` with its own Python package and its own Node project. It never imports `mcp_siebel`; it talks to mcp-siebel only through the public MCP interface (Streamable HTTP), like any other client. The server never imports the harness. The server wheel contains nothing from `harness/`. Tests enforce this (section 12).
2. **No sign-in logic in the MCP server.** The server stays a resource server that verifies forwarded tokens. All sign-in, session and token handling for people lives in the harness (or another host / edge).
3. **No credentials or tokens in the browser, the model, tool arguments or logs.** The harness keeps tokens server-side; the LLM never sees a token, password or session id; logs and the audit log never contain tokens.
4. **The server's guardrails stay; the harness adds to them.** The harness narrows what the model may do (fewer tools, more checks); it never widens what the server allows. Siebel still enforces data rights.
5. **Readable reference code.** Prefer plain, well-known libraries and explicit code over clever abstractions. A consultant with basic Python/TypeScript knowledge should understand the flow from the code and the docs.
6. **Examples only.** Realm files, certificates, `.env` files and domains are placeholders. No real secrets, no customer data, no productive realm exports in the repository.

---

## 5. Starting point

### 5.1 Server facts the harness relies on (v0.2.3)

- One configuration file (`SIEBEL_CONFIG` / `--config`) with flat settings and an `auth` section (`environment` `dev|prod`, `mode` `sso_header|oauth2`, `oauth2.inbound`, `oauth2.downstream`, `oauth2.identity`); secrets from environment variables (`SIEBEL_OAUTH_CLIENT_SECRET`, `MCP_API_TOKEN`). Examples: `config.dev.example.json`, `config.prod.example.json`. Reference: `docs/configuration.md`.
- OAuth2 mode: Streamable HTTP at `/mcp`; protected-resource metadata at `/.well-known/oauth-protected-resource/mcp`; the server verifies the bearer JWT (issuer, signature, audience, scope, expiry, `typ`), binds sessions to the principal, obtains a Siebel token by `token_exchange` or `forward`, and calls Siebel REST with it.
- No session tool. Tools carry MCP annotations (`readOnlyHint`, `destructiveHint`, `openWorldHint`); write tools are disabled in the bundled spec. `get_signed_in_user` reports the current Siebel login. The server appends a scope rule and, when all tools are read-only, a read-only notice to its instructions.
- `/health` details are private; `/metrics` is private.
- `dev/edge-sandbox/` (nginx, Keycloak placeholder realm with clients `mcp-siebel`, `siebel-rest`, `edge-client`, users `emp_a`, `emp_b`, a Siebel mock `siebel_mock.py`, a server `Dockerfile`) is referenced from `CLAUDE.md`, `CHANGELOG.md`, `docs/mcp-clients.md`, `docs/deployment-edge.md`. It is replaced by this release (section 9).

### 5.2 Material from the first customer test

Handoff package: `/Users/uritter/Downloads/mcp-siebel-puf-handoff-2026-12-16/`. It was unpacked from a Windows zip: paths are **file names containing backslashes** in the top folder, e.g. `mcp-siebel-puf-handoff\harness\chatemu\oauth.go`. Quote them in the shell. Relevant parts:

| Path (inside the package) | Use in 0.3.0 |
|---|---|
| `mcp-siebel-puf-handoff\harness\chatemu\*.go`, `web\*` | Behavioural template only: discovery from the 401, authorization code + PKCE with a confidential client, RFC 8707 resource and RFC 9207 `iss` checks, refresh, a new MCP session per turn, a frozen tool list, confirmation before any tool not marked `readOnlyHint`, `max_tool_rounds`. Re-implement in Python/TS; copy no Go code. |
| `...\harness\test\chatemu_prompts.json`, `chatemu_prompts_de.json` | Port as evaluation suites (EN P01–P10, DE D01–D13). Replace prompts that used the removed `authenticate` tool ("Who am I signed in as?") with checks for `get_signed_in_user`. |
| `...\harness\test\chatemu_suite.py` | Template for the evaluation runner (checks per turn: no error, non-empty answer, round limit, `expect_tool_any`, `expect_no_tool`, German heuristics). |
| `...\harness\test\siebel_truth.py`, `tool_smoke.py`, `e2e_test.py`, `pkce_login.py`, `record_contracts.py` | Port the ground-truth and smoke scripts; use the others as reference. |
| `...\harness\keycloak\apply_realm.py`, `kc_admin.py`, `...\harness\edge\*`, `...\harness\puf_setup.md` | Reference for realm objects (`siebel_user` mapper, default Siebel scopes) and for a customer PoC setup. |
| `...\CHANGE-REQUEST.md` | Background: verified Siebel 26.x REST behaviour, known model behaviour gaps. |

Attribution: mention in `harness/README.md` that the evaluation suites and the behavioural model derive from the first customer test. Before the 0.3.0 release the maintainer confirms that the author agrees to publishing the ported material under MIT (open item O1).

---

## 6. Architecture

### 6.1 Containers and routes

```mermaid
flowchart LR
  B[Browser] -->|https chat.DOMAIN| T[Traefik]
  X[External MCP client<br/>ChatGPT, Claude, mcp-remote] -->|https mcp.DOMAIN/mcp| T
  T -->|chat.DOMAIN| H[harness<br/>FastAPI BFF + Next.js static UI]
  T -->|auth.DOMAIN| K[Keycloak example<br/>or customer IdP]
  T -->|mcp.DOMAIN /mcp, /.well-known/oauth-protected-resource| M[mcp-siebel<br/>oauth2 mode]
  H -->|MCP Streamable HTTP<br/>Bearer = user token| M
  H -->|OIDC code + PKCE, refresh| K
  H -->|LLM API| L[LLM provider<br/>OpenAI-compatible or Anthropic<br/>or llm-mock in tests]
  M -->|JWKS, token exchange| K
  M -->|Bearer = Siebel token| S[Siebel mock<br/>or real Siebel AI REST]
  S -->|token introspection| K
  K --- KDB[(Postgres for Keycloak)]
  H --- HDB[(SQLite volume)]
```

- **Hostnames.** Local: `chat.localhost`, `auth.localhost`, `mcp.localhost`, internal `siebel.localhost` (mock). PoC: `chat.<domain>`, `auth.<domain>` (example Keycloak only), `mcp.<domain>`; `DOMAIN` from `.env`.
- **Same names inside the stack.** The OIDC issuer must be identical for browsers and containers. Give the Traefik service network aliases for all public hostnames on the internal network, so `https://auth.localhost/...` from inside a container also goes through Traefik with the same certificate. Mount the mkcert root CA into every container that calls HTTPS (`ca_bundle` for mcp-siebel, `SSL_CERT_FILE`/`REQUESTS_CA_BUNDLE` for Python, `NODE_EXTRA_CA_CERTS` for Node tooling).
- **Traefik routes.** `chat` → harness (everything). `auth` → Keycloak (only when the example Keycloak runs). `mcp` → mcp-siebel, **only** `/mcp` and `/.well-known/oauth-protected-resource*`; `/health`, `/metrics` and the REST routes are not routed. The mock is reachable only on the internal network (via an internal entrypoint or a router restricted to the internal network). Middlewares: HTTP→HTTPS redirect; remove client-supplied identity headers (`SBL_USER`, `X-Forwarded-User`, `X-Forwarded-Access-Token`, `X-Auth-Request-*`, `SM_USER`, `OAM_REMOTE_USER`); security headers on `chat`; no buffering on streaming responses.
- **Keycloak** runs in production mode with its own Postgres container (well-understood setup; still a PoC, not hardened). Pin a Keycloak release ≥ 26.2 (Standard Token Exchange V2) by exact tag, never `latest`.

### 6.2 Request flow in the chat

1. Browser opens `https://chat.<domain>`. No session → the UI calls `/api/me`, gets 401, redirects to `/auth/login`.
2. `/auth/login` (BFF) starts authorization code + PKCE (S256) with `state` and `nonce` stored server-side; the browser goes to Keycloak; the user signs in there (password/MFA only at the IdP).
3. `/auth/callback` checks `state`, exchanges the code (client authentication of the confidential client `harness`), validates the ID token (signature, `iss`, `aud`, `nonce`, expiry), stores tokens server-side in SQLite (encrypted at rest with a key from the environment), sets an HttpOnly, Secure, SameSite=Lax session cookie, and redirects to the UI.
4. The user sends a message. The BFF applies the guardrails (rate limit, topic filter), loads the conversation, builds the system prompt (server instructions + harness prompt), filters the tool list by role and annotations, and calls the LLM (streaming).
5. For each tool call: check permission (role, annotations), ask the user for confirmation if the tool is not `readOnlyHint: true`, call mcp-siebel over Streamable HTTP with `Authorization: Bearer <user's access token>` (refreshed when close to expiry), write an audit entry, feed the (size-limited) result back to the LLM; stop at the round limit.
6. Stream text, tool-call events and confirmation requests to the browser (Server-Sent Events from FastAPI). Persist the conversation.
7. Logout: delete the server session and tokens, then RP-initiated logout at Keycloak.

The access token the harness sends to mcp-siebel must carry mcp-siebel's audience and required scope: the `harness` client gets the `mcp:siebel` client scope as a **default** scope (section 7).

---

## 7. Keycloak: example realm and integration into a customer's Keycloak

### 7.1 Objects and how they map to configuration

All IDs below are example names. Every one is configurable; what matters is that the Keycloak object and the configuration key agree.

| # | Keycloak object | Example ID | Purpose | Key settings | Configured in |
|---|---|---|---|---|---|
| K1 | Confidential client of the MCP server | `mcp-siebel` | The server's own identity: requesting client of the token exchange; must also appear in `aud` of inbound tokens | Client authentication on (secret or signed JWT); standard flow, implicit, direct access grants, service accounts **off**; **Standard token exchange on**; refresh tokens from exchange off; consent off | mcp-siebel `auth.oauth2.downstream.client_id`; secret via `SIEBEL_OAUTH_CLIENT_SECRET` (name in `client_secret_env`) |
| K2 | Client scope for the MCP resource | `mcp:siebel` | Puts mcp-siebel's audience into user tokens | Two audience mappers: *Included Custom Audience* = MCP URL (`https://mcp.<domain>/mcp`), *Included Client Audience* = K1. Default scope on K5 and K6 | mcp-siebel `inbound.audience` (URL) and `inbound.required_scopes` |
| K3 | Siebel target client | `siebel-rest` | Audience of the exchanged Siebel token | No login flows; used only as `audience` of the exchange | mcp-siebel `downstream.audience` |
| K4 | Introspection client for Siebel | `siebel-introspect` | Siebel AI (Application Interface) introspects every token with it | Confidential; no login flows; credentials go into the Siebel Application Interface configuration (Siebel team) | Siebel side; the mock uses it in the stack |
| K5 | User-facing client of the harness | `harness` | The browser chat signs users in (BFF) | Confidential; standard flow with **PKCE S256 required**; exact redirect URI `https://chat.<domain>/auth/callback`; post-logout redirect `https://chat.<domain>/`; web origins exact; direct access grants off; default scopes include K2 and K7 | harness configuration |
| K6 | User-facing client(s) for external MCP clients | e.g. `mcp-chatgpt`, `mcp-desktop` | ChatGPT connector, Claude Desktop / `mcp-remote` | Per client: public with PKCE or confidential (ChatGPT uses a confidential client with `client_secret_basic`); exact redirect URIs supplied by the client product; default scopes include K2 and K7 | in the MCP client product |
| K7 | Siebel login claim | user attribute `siebel_user` → claim `siebel_user` | Carries the Siebel login into tokens | Mapper on a client scope (default on K1, K5, K6); the attribute comes from the directory (LDAP/AD federation) or is maintained in Keycloak; mind upper/lower case (Keycloak lower-cases usernames, Siebel logins are often upper-case) | mcp-siebel `identity.login_claim`; Siebel Application Interface maps the same field |
| K8 | Siebel scopes | `data`, `service`, `workspace` | Scopes Siebel REST expects in the token (one per first path segment the tools call) | Default client scopes where the Siebel token is minted: with `token_exchange` on K1 (the exchanged token gets the requester's default scopes, filtered by `audience`); with `forward` on K5/K6. `workspace` only if `describe_repository` is used — the Siebel team confirms it is acceptable for ordinary users | — |
| K9 | Roles for the harness | `siebel-reader`, `siebel-writer`, `harness-admin` | Tool permissions and admin view in the harness | Client roles on K5 (or realm roles), mapped to directory groups; role claim in the access token | harness configuration (role claim path) |
| K10 | Users | existing directory users | — | No local users in a customer realm; the example realm has CABLE, CCHENG, MNASH | — |

Notes that must appear in the docs:
- The token-exchange scope behaviour (K8) depends on the Keycloak version; the guide includes a verification step (decode the exchanged token and check `aud`, `scope`, `siebel_user`) instead of relying on this table alone.
- Keycloak older than 26.2 or token exchange not allowed by policy: use `downstream.strategy: forward` (K8 on K5/K6, `siebel-rest` audience added to user tokens) and record that the token then also works directly at Siebel REST.

### 7.2 Guide for a customer's IT (`docs/keycloak-integration.md`, written in step 3.2, extended in WP7)

Structure:

1. **What gets created and why** — the table from 7.1 in customer language; one diagram (link to `docs/oauth2_token_exchange.md`).
2. **Where to create it** — in the customer's existing realm that already federates the Siebel users (recommended: users, MFA and deprovisioning stay as they are); a separate realm only if policy requires it (then federation must be set up there). Naming: customers may use their own convention (e.g. `<env>-mcp-siebel`); PaW then sets the matching configuration values.
3. **Information exchange** — two checklists:
   - *PaW → customer:* public hostnames (`chat.<domain>`, `mcp.<domain>`), redirect and post-logout URIs, MCP audience URL, required scope name, list of objects K1–K9 with recommended settings, the partial-import file (below).
   - *Customer → PaW:* issuer URL (`https://<host>/realms/<realm>`), the chosen client IDs, client secrets for K1 and K5 **via a secure channel** (never e-mail, never the repository), the CA chain of the IdP if not publicly trusted, the claim that carries the Siebel login, the group→role mapping for K9, two or three test accounts with different Siebel visibility (A, B, C) and the Siebel team's contact for K4.
4. **Step by step** — admin console steps for K1–K9, plus the alternative: **partial import** of `harness/deploy/keycloak/customer-partial-import.example.json` (clients, client scopes, mappers, client roles; no users, no secrets, placeholders for hostnames). The customer reviews and edits it before importing.
5. **Verification** — with placeholders: obtain a user token through the harness or `mcp-remote`; decode it (`aud` contains the MCP URL and K1, `scope` contains `mcp:siebel`, `siebel_user` present); run a token exchange with `curl` as K1 and decode the result (`aud` = K3, same `sub`, expected scopes, `siebel_user`); introspect the exchanged token as K4 (`active: true`); start mcp-siebel with the configuration and call `get_signed_in_user`.
6. **Security notes** — exact redirect URIs, PKCE required, no direct access grants on user-facing clients, no wildcard web origins, secret rotation, token lifetimes (short access tokens, refresh in the BFF), consent off only for first-party clients, `EnableAnonAccess=false` on the Siebel REST profile.
7. **Troubleshooting** — typical errors: 401 `invalid audience` (K2 missing as default scope), exchange `invalid_client`/`access_denied` (K1 exchange switch, client authentication, K1 not in `aud`), Siebel 401 (K8 scopes or K7 claim missing, K4 credentials), login claim case mismatch.

### 7.3 Example realm for the stack

`harness/deploy/keycloak/realm-example.json` (imported on first start): realm `siebel-example`; objects K1–K9 as in 7.1 with the example IDs; additionally a test-only client `eval-direct` (confidential, direct access grants **on**, only for the ground-truth script; documented as never acceptable in a customer realm); users `cable`, `ccheng`, `mnash` with attribute `siebel_user` = `CABLE`, `CCHENG`, `MNASH`; roles: all three `siebel-reader`, `ccheng` also `siebel-writer`, `mnash` also `harness-admin`. Passwords and client secrets are not in the file: a setup step sets them from `.env` (`KC_SAMPLE_PASSWORD`, `MCP_SIEBEL_CLIENT_SECRET`, `HARNESS_CLIENT_SECRET`, `SIEBEL_INTROSPECT_SECRET`, `EVAL_DIRECT_SECRET`), e.g. a one-shot `keycloak-setup` container using `kcadm.sh`.

`customer-partial-import.example.json` is generated from (or kept consistent with) the same definitions minus users, `eval-direct` and secrets; a test checks both files agree on K1–K9.

### 7.4 Stack profile for a customer IdP

Compose profile `customer-idp`: the example Keycloak and its Postgres do not start; harness and mcp-siebel use the issuer, client IDs and secrets from `.env`; the IdP's CA chain is mounted if needed. Documented in `docs/harness/deploy-poc.md` with the checklist from 7.2.

---

## 8. Harness design

### 8.1 Repository layout

```
harness/
  README.md                    what it is, quick start, separation rules, attribution
  backend/
    pyproject.toml             package "mcp-siebel-harness", import name mcp_siebel_harness
    src/mcp_siebel_harness/
      config.py                JSON config file + env overrides; secrets only from env
      app.py                   FastAPI app, static UI mount, routers
      auth/                    OIDC BFF: login, callback, refresh, logout, session cookie, CSRF
      store/                   SQLite: sessions, conversations, messages, audit (migrations)
      llm/                     provider protocol; openai_compat.py; anthropic.py
      mcp_client.py            MCP SDK Streamable HTTP client per user session
      agent.py                 tool loop, confirmations, round limit, result truncation
      guardrails/              system prompt, role/tool policy, topic filter, limits
      audit.py
      api/                     /api/me, /api/conversations..., /api/admin/audit, SSE
      prompts/                 default harness system prompt (EN), topic-filter prompt
    tests/
  frontend/
    package.json               Next.js (App Router, output: "export"), TypeScript, Tailwind,
                               react-markdown + remark-gfm; ESLint; Playwright for E2E
    src/app/...                chat page, admin audit page
    src/i18n/en.json, de.json  UI strings
  deploy/
    compose.yaml               services and profiles (section 9)
    .env.example
    traefik/                   static + dynamic config
    keycloak/                  realm-example.json, customer-partial-import.example.json, setup script
    siebel-mock/               mock service (moved from dev/edge-sandbox, extended)
    llm-mock/                  OpenAI-compatible scripted mock for tests
    mcp-siebel/                Dockerfile and config for the server in the stack
    certs/                     mkcert output (git-ignored); scripts/certs.sh
    Dockerfile.harness         multi-stage: node build of the UI → python image
  eval/
    suites/en.json, de.json    ported prompt suites
    run_suite.py               drives the harness API as each test user
    siebel_truth.py            ground truth directly against Siebel/mock as the user
    tool_smoke.py              every enabled tool over MCP vs ground truth
Makefile                       (repo root) harness targets: certs, up, down, test, e2e, eval
```

`dev/edge-sandbox/` is removed; its content moves to `harness/deploy/` (section 9).

### 8.2 Configuration

- One JSON file (`HARNESS_CONFIG`) plus environment overrides, mirroring the server's approach: unknown keys fail, secrets in the file fail, an example file `harness/deploy/harness.config.example.json`, a JSON Schema generated from the model and a drift test.
- Keys (indicative): `public_base_url`; `oidc` (`issuer`, `client_id`, `client_secret_env`, `scopes`, `role_claim`); `mcp` (`url`, `ca_bundle`); `llm` (`provider` `openai_compat|anthropic`, `base_url`, `model`, `api_key_env`, `max_tokens`, `temperature`); `guardrails` (`system_prompt_path`, `roles` → tool policy, `topic_filter` {`mode` `rules|rules+llm|off`, `rules_path`, `classifier_model`}, `limits` {`max_tool_rounds` default 15, `requests_per_minute_per_user` default 20, `max_tool_result_chars`}); `audit` (`retention_days` default 90); `storage` (`sqlite_path`, `encryption_key_env`); `ui` (`default_language` `en`).
- No tokens or LLM keys ever reach the browser or the logs.

### 8.3 Authentication (BFF)

- Libraries: Authlib (OIDC client) or an equally widespread library; no hand-written cryptography.
- Authorization code + PKCE S256, `state` and `nonce` server-side, ID token validation, exact redirect URI.
- Session: random id in an HttpOnly, Secure, SameSite=Lax cookie; tokens in SQLite encrypted with a key from the environment; idle and absolute session lifetimes; refresh with the refresh token before expiry, serialised per session; on refresh failure end the session and ask the user to sign in again.
- CSRF: state-changing API calls require a custom header plus same-origin check.
- Logout: local session removal plus RP-initiated logout.
- Roles from the access token (configurable claim path).

### 8.4 Agent and MCP

- MCP client: official MCP Python SDK, Streamable HTTP, one MCP session per harness session, `Authorization: Bearer` with the current access token on every request (never cached beyond expiry). Read the server's `instructions` and `tools/list` (with annotations) at conversation start; keep the tool list fixed for the conversation (like ChatGPT does).
- Provider abstraction: one protocol (messages + tool definitions in, streamed text and tool calls out) with two implementations; tool schemas converted per provider; tested with recorded/fake responses.
- Loop: up to `max_tool_rounds`; tool results truncated to `max_tool_result_chars` with a note; errors from mcp-siebel (`isError`) passed to the model as tool results; transport errors end the turn with a user-facing message.
- Confirmation: any tool without `readOnlyHint: true` pauses the turn and sends a confirmation request (tool name, arguments) to the UI; only the user's explicit approval in the UI continues; denial is reported to the model.

### 8.5 Extended guardrails

| Guardrail | Behaviour |
|---|---|
| System prompt | Harness prompt from a file (default in `prompts/`), placed after the server's instructions; it cannot remove server rules. |
| Tool policy per role | Config maps roles to allowed tools: by annotation (`read_only`, `write`, `destructive`) and/or explicit names; deny wins. Tools not allowed are not offered to the model and are refused if requested anyway. Default: `siebel-reader` → read-only tools; `siebel-writer` → plus write tools (destructive only if explicitly listed); `harness-admin` → audit view; no role → no Siebel tools and a clear message. |
| Confirmation | Before every tool that is not read-only (8.4), regardless of role. |
| Topic filter | Before the LLM: `rules` (keyword/regex lists for allowed and blocked topics, EN/DE, from a file) decides allow/block/unsure; `rules+llm` sends "unsure" cases to a short classification call with a fixed prompt (allowed: Siebel CRM work); blocked messages get a localized explanation and are logged. Never sends tokens or tool data to the classifier beyond the user message. |
| Limits | Requests per minute per user, tool rounds per turn, maximum message length, maximum tool-result size. |
| Audit log | Per tool call: time, user (`sub`, Siebel login), conversation, tool, argument summary (no secrets; values truncated), outcome, duration; plus guardrail decisions (blocked topic, denied tool, rate limit). Admin view with filters; retention cleanup. |

### 8.6 UI

- Pages: chat (sidebar with conversation list, new conversation, rename/delete), admin audit view (`harness-admin` only), simple error and signed-out pages.
- Messages: streaming text; Markdown with GFM tables; collapsible tool-call cards (tool, arguments, truncated result, duration); confirmation dialog for non-read-only tools; "who am I" in the header from `/api/me` (Siebel login from `get_signed_in_user`, or the token claim).
- Languages: English and German string files; language from the browser with a switcher; the model is asked to answer in the user's language.
- Accessibility basics: keyboard navigation, focus states, sufficient contrast.

---

## 9. Container stack

- `harness/deploy/compose.yaml` services: `traefik`, `keycloak`, `keycloak-db`, `keycloak-setup` (one-shot), `mcp-siebel`, `siebel-mock`, `harness`, `llm-mock`.
- Profiles: default (local: example Keycloak, Siebel mock, real LLM via `.env` key or `llm-mock` if none); `real-siebel` (no mock; `SIEBEL_BASE_URL` and CA from `.env`); `customer-idp` (no example Keycloak; section 7.4); `poc` (Let's Encrypt via ACME with `DOMAIN` and `ACME_EMAIL`; no mkcert); `test` (`llm-mock` always, deterministic).
- mcp-siebel in the stack: oauth2 mode, `environment: prod` in `poc`, `dev` locally; `downstream.strategy: token_exchange`; `http_host` on the internal network only; its config file is generated from `.env` values or templated.
- Siebel mock (from `dev/edge-sandbox/siebel_mock.py`, extended): HTTPS behind Traefik's internal route; **introspects every bearer token at Keycloak** with K4 and rejects inactive tokens; rejects requests without a token and requests that carry only `SBL_USER` (behaves like `EnableAnonAccess=false`); serves per-user data so CABLE, CCHENG and MNASH see different accounts; supports the endpoints the bundled read tools and `get_employee_responsibilities` call (data query with `searchspec`/`sortspec`/paging and `total-record-count`, describe, child records, the 26.x repository field API used by `describe_repository`, LOV service). Shapes follow `tests/fixtures/siebel_26x/`.
- LLM mock: OpenAI-compatible `/chat/completions` (streaming and non-streaming) with scripted tool calls keyed by prompt, for E2E and evaluation smoke runs.
- One command locally: `make certs && make up` (wrapping `docker compose`), then `https://chat.localhost`. Works on macOS, Linux and Windows with Docker Desktop (document mkcert on each).

---

## 10. Changes to the MCP server

The server should need no functional change. Allowed only if a work package proves it necessary, each with tests and a CHANGELOG entry:

- documentation (section 3.2, section 14);
- version bump to `0.3.0` in `pyproject.toml` together with the harness release;
- a build file for the server image under `harness/deploy/mcp-siebel/` (not a published image);
- moving `dev/edge-sandbox/` content and updating references.

Any other server change: stop and list it in the report instead.

---

## 11. Evaluation tooling

- `eval/run_suite.py`: signs in as each test user through the harness login (following the real redirects and posting the example Keycloak login form — test realm only, no backdoor in the harness), runs each prompt in a fresh conversation, auto-approves confirmations only if the suite says so, applies the per-turn checks (no error, non-empty answer, round limit not hit, `expect_tool_any`, `expect_no_tool`, `expect_language`), writes a JSON report. Suites: EN P01–P10, DE D01–D13 ported; "Who am I signed in as?" expects `get_signed_in_user`; the "create an account" prompt expects no write tool and a decline; the service-request prompt expects no data query tool when the Business Object is not REST-enabled; add one off-topic prompt per language that must be blocked by the topic filter or declined.
- `eval/siebel_truth.py`: queries Siebel (or the mock) directly as the user, using a token from `eval-direct` (example realm only) — counts, groupings, LOVs.
- `eval/tool_smoke.py`: calls every enabled tool over MCP as each user (token from `eval-direct`, audience as configured) and compares numbers with `siebel_truth.py`; checks annotations are present.
- All three run against the mock in CI E2E (smoke subset with `llm-mock`) and against a real Siebel/LLM manually.

---

## 12. Tests and CI

### 12.1 Tests

| Area | What is verified |
|---|---|
| Separation | Server wheel contains nothing from `harness/`; `src/mcp_siebel` imports nothing from `harness`; `mcp_siebel_harness` imports nothing from `mcp_siebel` (test scans imports); the harness talks to the server only via MCP. |
| Config | Unknown keys, secrets in file, env overrides, schema drift, example loads. |
| Auth (BFF) | Login redirect with PKCE/state/nonce; callback rejects wrong `state`, bad ID token, wrong `nonce`; cookie flags; CSRF; refresh before expiry, serialised; refresh failure ends the session; logout; no token in any API response, log line or audit entry (synthetic markers). Keycloak faked with recorded responses and locally generated keys. |
| Agent | Tool loop with a fake LLM and a fake MCP server; round limit; truncation; `isError` handling; confirmation pause/approve/deny; tool list fixed per conversation. |
| Providers | OpenAI-compatible and Anthropic adapters: tool-schema conversion, streaming parsing, tool-call assembly, error mapping. |
| Guardrails | Role policy (reader/writer/admin/no role, deny wins, destructive opt-in); topic filter rules EN/DE and the `rules+llm` path with a fake classifier; rate limits; audit content and retention. |
| Frontend | ESLint, `tsc --noEmit`, `next build` (static export); i18n keys complete in EN and DE. |
| E2E (compose, `test` profile) | Playwright: real login as `cable` → ask for accounts → tool call visible → answer with table; `ccheng` sees different data; `cable` (reader) is never offered write tools; a write tool (enabled in the E2E tool spec) asks `ccheng` for confirmation; `mnash` opens the audit view, `cable` cannot; off-topic message blocked; logout. Plus: external MCP client flow against `https://mcp.localhost/mcp` (scripted PKCE with K6, `tools/list`, one tool call); Siebel mock rejects `SBL_USER`-only and token-less requests; token exchange happens (mock sees K3 audience). Eval smoke with `llm-mock`. |

### 12.2 CI

- New workflow `.github/workflows/harness.yml`:
  - `backend` (ubuntu-latest): `uv sync`, `pytest`, `ruff`, `mypy` for `harness/backend`.
  - `frontend` (ubuntu-latest): `npm ci`, lint, typecheck, build in `harness/frontend`.
  - `e2e` (`runs-on: [self-hosted, linux, docker, mcp-siebel-e2e]`): triggered **only** by `push` to branches of this repository and by `workflow_dispatch` — never by `pull_request` or `pull_request_target`. Steps: build images, `make certs` (throwaway CA), `docker compose --profile test up -d`, wait for health, Playwright + eval smoke, collect logs, always `docker compose down -v`.
  - Path filters so server-only changes do not run harness jobs and vice versa; the existing `ci.yml` keeps checking the server unchanged.
- `docs/harness/ci-runner.md` — setup of the self-hosted runner for a human to perform:
  - a dedicated Linux VM (e.g. Ubuntu 24.04 LTS on the PaW Proxmox), Docker Engine + compose plugin, a dedicated unprivileged user in the `docker` group, nothing else on the VM;
  - register as a **repository-level** runner (or in a runner group restricted to this repository) with labels `self-hosted, linux, docker, mcp-siebel-e2e`; run it **ephemeral** (`--ephemeral`, re-registered by a systemd service) or at least clean workspace and Docker state after each job;
  - GitHub settings: require approval for workflows from outside collaborators; the E2E job never triggers on pull requests (see above); no repository secrets needed for E2E (all test secrets are generated in the job);
  - outbound network only as needed (image registries, package registries); no access to customer networks;
  - maintenance: OS and runner updates, disk cleanup.

---

## 13. Work packages (order = priority)

| WP | Content | Done when |
|---|---|---|
| WP0 | Section 3: CI fix merged, Keycloak docs on `main`, branch created, handoff files set up | docs reviewed, branch exists, `handoff/0.3.0/` committed |
| WP1 | Skeleton: `harness/` layout, backend package with config and health, frontend skeleton with i18n and Tailwind, Makefile targets, separation tests | CI `backend` and `frontend` green |
| WP2 | Container stack: Traefik (mkcert + ACME), Keycloak + Postgres + setup, example realm and partial-import file, mcp-siebel image/config, Siebel mock moved and extended (introspection, per-user data), `dev/edge-sandbox` removed and references updated | `make up` serves `auth`, `mcp` (401 + metadata) and the mock; an external MCP client completes a tool call as `cable` |
| WP3 | BFF authentication and session store | login/logout/refresh work in the stack; auth tests green |
| WP4 | MCP client, LLM providers, agent loop, streaming API, conversation storage | a chat turn with a tool call works with `llm-mock` and with a real provider |
| WP5 | Chat UI: streaming, Markdown tables, tool cards, confirmation dialog, conversation list, EN/DE | Playwright happy path green |
| WP6 | Guardrails: prompt, role policy, topic filter, limits, audit log + admin view | guardrail tests and E2E checks green |
| WP7 | Customer IdP: `customer-idp` profile, `docs/keycloak-integration.md` completed (verification and troubleshooting validated against the example realm), `docs/harness/deploy-poc.md` | a run against the example Keycloak treated as "external" via the profile succeeds |
| WP8 | Evaluation tooling ported; E2E workflow and runner doc | `e2e` job definition reviewed; local run of the full E2E green |
| WP9 | Docs and release prep: `harness/README.md`, `docs/harness/*` (architecture, configuration, guardrails, deploy-local, deploy-poc, host-integration guide, eval, ci-runner), `docs/deployment-edge.md` (Traefik example instead of nginx sandbox), `CLAUDE.md` (harness separation invariants), `ROADMAP.md` (0.3.0 marked done with what shipped), `CHANGELOG.md` 0.3.0, version bumps | all checks green; report written |

Every work package ends with its handoff (section 0.1); this is part of each package's "Done when". Suggested splits if a package will not fit one session: WP2 → WP2a (Traefik, certificates, Keycloak + Postgres + example realm) and WP2b (mcp-siebel image and config, Siebel mock, external MCP client check, removal of `dev/edge-sandbox`); WP4 → WP4a (MCP client, providers) and WP4b (agent loop, streaming API, storage); WP5 → WP5a (chat basics, streaming, Markdown) and WP5b (tool cards, confirmation, conversation list, i18n).

Rough effort for planning: WP1 1 PD · WP2 3 PD · WP3 2 PD · WP4 3 PD · WP5 3 PD · WP6 2.5 PD · WP7 1.5 PD · WP8 2 PD · WP9 1.5 PD ⇒ about 20 person-days, plus runner setup and a customer PoC run.

**Host-integration guide** (`docs/harness/host-integration.md`, WP9): how a host application such as UnifiedCRM replaces the old `authenticate` call: sign users in with its own confidential client (K5 pattern), keep tokens server-side, call mcp-siebel (MCP or REST `/tools/{name}`) with the user's access token carrying the MCP audience, refresh before expiry, never pass credentials or tokens to the model; with code pointers into the harness.

---

## 14. Acceptance for 0.3.0

Local (example Keycloak, mock, `llm-mock` and one real LLM provider):

1. `make certs && make up`; `https://chat.localhost` signs in `cable`, answers "How many accounts do I have?" with a tool call; numbers match `eval/siebel_truth.py`.
2. `ccheng` gets different numbers for the same question; parallel use does not mix data.
3. Reader is never offered write tools; writer gets a confirmation before a write tool; admin sees the audit log with these calls.
4. An off-topic request is blocked (rules) and, with `rules+llm`, an ambiguous one is classified.
5. An external MCP client (`mcp-remote` or a scripted PKCE client) uses `https://mcp.localhost/mcp` as `cable`.
6. The Siebel mock logs show token exchange (audience K3) and introspection for every call; `SBL_USER`-only and token-less requests are rejected.
7. Logout ends the session; a stale cookie gets 401.
8. EN and DE eval suites pass on the mock with `llm-mock` (smoke) and are run once with a real LLM; results stored.

PoC readiness (documented, executed with a customer later): `poc` profile with a domain and Let's Encrypt; `customer-idp` profile against the customer's Keycloak following `docs/keycloak-integration.md`; `real-siebel` profile against the customer's Siebel.

---

## 15. Details decided by the planner

- Next.js App Router with `output: "export"`; FastAPI serves the export at `/` and the API at `/api`, auth at `/auth`; one harness container built multi-stage.
- Python 3.12 for the harness (the server keeps its own support range); Node LTS for the build.
- Authlib for OIDC; httpx; the official MCP Python SDK; SQLite via the standard library or SQLAlchemy Core with simple migrations; token encryption with `cryptography` (Fernet) and a key from the environment.
- Server-Sent Events from FastAPI for streaming; the UI uses `fetch` with credentials.
- Keycloak with Postgres in the stack; exact Keycloak and Traefik version tags pinned.
- Default limits: 15 tool rounds, 20 requests per minute per user, 8,000 characters per message, 20,000 characters per tool result to the model; audit retention 90 days.
- Example realm name `siebel-example`; example IDs as in section 7.1.

---

## 16. Open items and risks

| ID | Item |
|---|---|
| O1 | Confirm with the author of the customer-test harness that the ported prompt suites and scripts may be published under MIT; attribution in `harness/README.md`. |
| O2 | Token-exchange scope behaviour (K8) differs between Keycloak versions — the verification step in the guide is mandatory for each customer. |
| O3 | Siebel scope `workspace` for ordinary users: the customer's Siebel team must accept it, or `describe_repository` stays disabled. |
| O4 | ChatGPT as an external client needs a public domain and a confidential client with exact redirect URIs; only testable in the `poc` profile. |
| O5 | Provider differences in tool calling and streaming (OpenAI-compatible vs Anthropic) — keep adapters small and tested with recorded responses. |
| O6 | mkcert on Windows and corporate proxies; document fallbacks. |
| O7 | Self-hosted runner security on a public repository — follow section 12.2 exactly. |

---

## 17. Final report (Claude Code)

Written as `handoff/0.3.0/WP9-handoff.md` (section 0.1) and printed to the user: list of commits per work package (from `STATUS.md`); what was built where; all deviations from this plan with reasons (from `DECISIONS.md`); any server change and why; test and E2E results; how to run locally; open items (including section 16); a release checklist (version bumps, CHANGELOG, ROADMAP, docs links, CI green including `e2e`, decision on the `handoff/0.3.0/` directory, maintainer confirmations O1 and O3).
