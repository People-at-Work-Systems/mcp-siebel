# Release 0.3.0 — status

One row per work package (PLAN.md section 13), updated at the end of every
session. Statuses: `open`, `in progress`, `done`, `split` (with a row per
part).

| WP | Title | Status | Commits | Date | Handoff |
|---|---|---|---|---|---|
| WP0 | Prerequisites on main, branch, handoff files | done | `efb091b` (fast-forwarded into `main`), `74a8da3` (`main`), `chore(handoff): WP0 handoff` (this commit, on the branch) | 2026-12-17 | `WP0-handoff.md` |
| WP1 | Skeleton: `harness/` layout, backend package with config and health, frontend skeleton with i18n and Tailwind, Makefile targets, separation tests | done | `dd46ad0`, `f186cc2`, `aee6ac7` | 2026-12-17 | `WP1-handoff.md` |
| WP2 | Container stack: Traefik (mkcert + ACME), Keycloak + Postgres + setup, example realm and partial-import file, mcp-siebel image/config, Siebel mock moved and extended, `dev/edge-sandbox` removed | done (as WP2a + WP2b) | | | |
| WP2a | Traefik (mkcert + ACME), certificates, Keycloak + Postgres + setup, example realm, partial-import file + consistency test, `make certs/up/down` | done | `89adcd3`, `311e9ee`, `chore(handoff): WP2a handoff` | 2026-12-17 | `WP2a-handoff.md` |
| WP2b | mcp-siebel image and config in the stack, Siebel mock moved and extended (introspection, per-user data), external MCP client tool call as `cable`, removal of `dev/edge-sandbox` and reference updates | done | `d7ca133`, `chore(handoff): WP2b handoff` | 2026-12-18 | `WP2b-handoff.md` |
| WP3 | BFF authentication and session store | done | `2d81bcc`, `chore(handoff): WP3 handoff` | 2026-12-18 | `WP3-handoff.md` |
| WP4 | MCP client, LLM providers, agent loop, streaming API, conversation storage | done (real-provider run pending maintainer OK — see handoff) | `f54cfdf`, `c78c741`, `chore(handoff): WP4 handoff` | 2026-12-18 | `WP4-handoff.md` |
| WP5 | Chat UI: streaming, Markdown tables, tool cards, confirmation dialog, conversation list, EN/DE | done | `44c86d9`, `chore(handoff): WP5 handoff` | 2026-12-18 | `WP5-handoff.md` |
| WP6 | Guardrails: prompt, role policy, topic filter, limits, audit log + admin view | done | `82e50d6`, `23c1638`, `chore(handoff): WP6 handoff` | 2026-12-18 | `WP6-handoff.md` |
| WP7 | Customer IdP: `customer-idp` profile, `docs/keycloak-integration.md` completed, `docs/harness/deploy-poc.md` | done | `cb885c9`, `01e7de1`, `chore(handoff): WP7 handoff` | 2026-12-18 | `WP7-handoff.md` |
| WP8 | Evaluation tooling ported; E2E workflow and runner doc | done (full-suite runs with a real model/Siebel pending — see handoff) | `7af7ace`, `b359843`, `chore(handoff): WP8 handoff` | 2026-12-18 | `WP8-handoff.md` |
| WP9 | Docs and release prep; final report | done (release checklist open — see handoff) | `d3a5b25`, `6aa8142`, `chore(handoff): WP9 handoff` | 2026-12-18 | `WP9-handoff.md` |
