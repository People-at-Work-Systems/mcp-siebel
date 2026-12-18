# mcp-siebel harness

A lightweight **reference implementation** of how a host application signs
people in and talks to [mcp-siebel](../README.md) as that person: a browser
chat behind an OIDC provider (Keycloak by default), a FastAPI
backend-for-frontend that holds the tokens, and extended guardrails on top of
the server's own. It is PoC-grade example code — meant to be read and
understood, not a product.

The harness replaces the pattern of the `authenticate` tool removed in
mcp-siebel 0.2.3: signing in is the host's job, never a tool call.

Status: **release 0.3.0** — complete as a reference implementation, verified on
the local stack with the mocks. Not run: full evaluation suites with a real model
and a real Siebel, the end-to-end workflow on a runner, and the public-domain and
real-Siebel variants (checklists). See the CHANGELOG.

What is in it: OIDC authorization code + PKCE sign-in through Keycloak (or a
customer's IdP) with server-side, encrypted sessions; an MCP client that calls
mcp-siebel with the signed-in person's own token; OpenAI-compatible and Anthropic
providers; an agent loop with confirmation for non-read-only tools; streamed
turns and stored conversations; a chat UI in English and German; guardrails
(role tool policy, topic filter, limits, audit log and admin view); the container
stack; the evaluation tooling.

Documentation: [`docs/harness/`](../docs/harness/architecture.md) —
[architecture](../docs/harness/architecture.md),
[configuration](../docs/harness/configuration.md),
[guardrails](../docs/harness/guardrails.md),
[deploy locally](../docs/harness/deploy-local.md),
[deploy for a PoC](../docs/harness/deploy-poc.md),
[host integration](../docs/harness/host-integration.md),
[evaluation](../docs/harness/eval.md),
[CI runner](../docs/harness/ci-runner.md).

## Layout

```
backend/    Python 3.12 / FastAPI — the BFF (package "mcp-siebel-harness")
frontend/   TypeScript / Next.js (static export) + Tailwind — the chat UI
deploy/     container stack: compose.yaml, Traefik, Keycloak example
            realm, Siebel mock, certificates
eval/       evaluation: prompt suites (suites/en.json, de.json), run_suite.py, siebel_truth.py,
            tool_smoke.py, edge checks, and the login/chat/IdP check scripts
```

## Quick start

The local stack: Traefik, the example Keycloak with its Postgres and
one-shot realm setup, mcp-siebel (oauth2 mode) and the Siebel mock (behind
Traefik's internal entrypoint only), the harness and a scripted LLM mock (no
API key needed; a real provider is set in `.env`). For a customer's own
Keycloak instead of the example one, a real Siebel, or a PoC server with a
domain, see [`docs/harness/deploy-poc.md`](../docs/harness/deploy-poc.md)
(`make up-customer-idp`; the guide for the customer's IT is
[`docs/keycloak-integration.md`](../docs/keycloak-integration.md)).

```bash
brew install mkcert                       # once; on Linux see the mkcert README
mkcert -install                           # once, in a real terminal (trusts *.localhost in browsers)
cp harness/deploy/.env.example harness/deploy/.env   # fill in every change-me
#   (HARNESS_ENCRYPTION_KEY must be a Fernet key — the .env.example shows the one-liner)
make certs && make up
curl --cacert harness/deploy/certs/rootCA.pem https://auth.localhost/realms/siebel-example
KC_SAMPLE_PASSWORD=... uv run python harness/eval/external_mcp_client.py --user cable
#   → the full external-client flow: discovery, PKCE sign-in, token, tool calls
# the sign-in as a browser does it (login, session cookie, /api/me, logout):
KC_SAMPLE_PASSWORD=... uv run python harness/eval/bff_login_check.py --user cable
# a chat turn with a tool call, streamed, as two users (different Siebel data):
KC_SAMPLE_PASSWORD=... uv run python harness/eval/chat_turn_check.py --user cable --other-user ccheng
make down
```

Open `https://chat.localhost` in a browser: it sends you to Keycloak, and back
signed in (users `cable`, `ccheng`, `mnash`; password `KC_SAMPLE_PASSWORD`).

```bash
make test                 # harness backend + frontend checks
# backend alone:
cd backend && uv sync --extra dev && uv run python -m pytest -q
# frontend alone:
cd frontend && npm install && npm run build
```

## Evaluation

```bash
make eval-smoke     # EN + DE smoke subset through the chat, all three test users (llm-mock)
make eval-tools     # every enabled tool over MCP vs the Siebel mock read directly
make eval-edge      # the mock refuses token-less / SBL_USER-only requests; only exchanged tokens reach Siebel
make eval-truth ARGS='cable Account/Account --count --group Country'
make eval SUITE=de  # the full suite: a real model (set it in .env) and, ideally, a real Siebel
```

`make eval-smoke` and the browser tests need the write-enabled tool spec
(`make e2e-stack`, which `make e2e` runs first) so the confirmation path is
exercised; the harness limits requests to 20 per minute per user, and the
runner paces itself below that — do not start two runs for the same user
within a minute. The checks, the suites and the one-minute rule are described
in the docstrings of `eval/run_suite.py` and `eval/suite_checks.py`; CI runs
all of this on a self-hosted runner ([`docs/harness/ci-runner.md`](../docs/harness/ci-runner.md)).

## Separation rules (binding)

- The harness **never imports** `mcp_siebel`; it talks to the server only
  through the public MCP interface (Streamable HTTP), like any other client.
- The server **never imports** the harness, and nothing under `harness/`
  ships with the server wheel. Both directions are pinned by tests
  (`tests/test_harness_separation.py` in the server suite,
  `backend/tests/test_separation.py` here).
- No credentials or tokens reach the browser, the model, tool arguments or
  the logs. Tokens stay server-side, encrypted at rest; the browser holds an
  HttpOnly session cookie only.
- The harness guardrails **narrow** what the model may do; they never widen
  what the server allows. Siebel still enforces data rights.

## Attribution

The evaluation suites and the behavioural model of the chat (confirmation
before non-read-only tools, round limits, frozen tool lists) derive from the
harness of the first customer test, which its author kindly shared with us.

The ported material is in `eval/`: the prompt suites `suites/en.json` (P01–P10,
plus P11–P13)
and `suites/de.json` (D01–D13, plus D14–D16) are derived from the customer test's
`chatemu_prompts*.json`; `run_suite.py` follows its `chatemu_suite.py` (checks
per turn: no error, a non-empty answer, round limit not hit, expected and
forbidden tools, German answers); `siebel_truth.py` and `tool_smoke.py` are
re-written from its scripts of the same names. All of it is re-implemented
here — no code was copied from the Go program. Changes against the original:
"Who am I signed in as?" now expects `get_signed_in_user` (the `authenticate`
tool is gone), and each suite gained off-topic and ambiguous prompts for the
topic filter. **Open item O1:** publishing this derived material under the MIT
licence needs the author's confirmation, which has not been given yet — the
maintainer confirms it before the 0.3.0 release; until then treat the files in
`eval/suites/` and the three ported scripts as pending that confirmation.
