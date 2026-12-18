# WP9 handoff — Docs and release prep; final report for release 0.3.0

This is the final report of PLAN.md section 17. Nothing was tagged, pushed or published.

## State
- Branch / last commit: feat/0.3.0-harness @ tip = this handoff commit (`main` is at `74a8da3`, `v0.2.3` is the last tag)
- Commits of this WP:
  - `d3a5b25` docs: WP9 — harness docs (architecture, configuration, guardrails, deploy-local, host integration, eval), Traefik edge example, CLAUDE.md separation invariants, ROADMAP 0.3.0 done
  - `6aa8142` chore(release): WP9 — version 0.3.0 and CHANGELOG entry
  - `chore(handoff): WP9 handoff` (this commit)
- Status: done. What is left is the maintainer's release checklist (below).

## Commits per work package (from STATUS.md)
| WP | Commits |
|---|---|
| WP0 | `efb091b` (CI fix, fast-forwarded into `main`), `74a8da3` (Keycloak guide, on `main`), `chore(handoff): WP0 handoff` |
| WP1 | `dd46ad0`, `f186cc2`, `aee6ac7` |
| WP2a | `89adcd3`, `311e9ee`, handoff |
| WP2b | `d7ca133`, handoff |
| WP3 | `2d81bcc`, handoff |
| WP4 | `f54cfdf`, `c78c741`, handoff |
| WP5 | `44c86d9`, handoff |
| WP6 | `82e50d6`, `23c1638`, handoff |
| WP7 | `cb885c9`, `01e7de1`, handoff |
| WP8 | `7af7ace`, `b359843`, handoff |
| WP9 | `d3a5b25`, `6aa8142`, handoff |

## What was built, and where
- **Server (`src/mcp_siebel`)**: unchanged. `git diff main --stat -- src` is empty and `git diff v0.2.3 --stat -- src` is empty. The only server-side changes of the release: `pyproject.toml` version 0.3.0, the CI fix and the Keycloak guide on `main` (WP0), and the new test `tests/test_harness_separation.py` (WP1).
- **`harness/backend`** (Python 3.12, FastAPI BFF): config, OIDC auth + encrypted sessions, MCP client, OpenAI-compatible and Anthropic providers, agent loop, streaming chat API, conversation store, guardrails (role policy, topic filter, rate limit), audit log + admin API.
- **`harness/frontend`** (Next.js static export, EN/DE): chat, tool cards, confirmation dialog, conversation list, admin audit page.
- **`harness/deploy`**: Traefik, example Keycloak + Postgres + realm setup, customer partial import, mcp-siebel image/config template, Siebel mock, llm-mock, `customer-idp` profile.
- **`harness/eval`**: EN/DE suites, runner, ground truth, tool smoke, edge/exchange checks, external client, login/chat/IdP checks.
- **CI**: `.github/workflows/harness.yml` (backend, frontend, UI tests), `harness-e2e.yml` (self-hosted runner; push/dispatch only).
- **Docs (WP9)**: `docs/harness/{architecture,configuration,guardrails,deploy-local,host-integration,eval}.md` new; `deploy-poc.md`, `ci-runner.md` (WP7/WP8) and `docs/keycloak-integration.md` already existed; `docs/deployment-edge.md` (Traefik example, "Local stack"); `CLAUDE.md` (harness separation invariants, docs list, harness conventions); `ROADMAP.md` (0.3.0 done, what shipped and what did not); `CHANGELOG.md` 0.3.0 (incl. `dev/edge-sandbox` removal); `README.md` and `harness/README.md` (status, links).

## Deviations from PLAN.md (all in DECISIONS.md)
- WP2 split into WP2a/WP2b as the plan suggests; WP3–WP9 each one package (no WP4/WP5 split).
- `harness.yml` created in WP1 (backend + frontend jobs) so WP1's done-when is checkable; the `e2e` job is its own workflow file `harness-e2e.yml` (structural guarantee against pull-request triggers) instead of a job in `harness.yml`.
- No `test` compose profile (llm-mock runs in every stack; CI generates its own `.env`).
- `poc` (public domain, Let's Encrypt) and `real-siebel` are checklists in `docs/harness/deploy-poc.md`, not compose profiles, and are labelled "not executed".
- One MCP session **per chat turn** (not per harness session); the server's instructions and tool list are frozen per conversation; the role policy is applied per turn to the frozen list.
- Certificates with explicit SANs per hostname instead of a wildcard (OpenSSL 3 refuses wildcards against `*.localhost`).
- K9 roles are realm roles; Keycloak pinned to 26.8.3, Traefik v3.8.3, Postgres 18.7; further realm findings on Keycloak 26.8.3 (`basic` scope for `sub`, etc.).
- The harness's own HTTP code uses `httpx2` (the MCP SDK 2.x depends on it).
- Siebel mock reachable only on Traefik's internal entrypoint; the mock decodes introspected claims unverified after Keycloak confirmed `active`.
- Acceptance 8 ("run once with a real LLM; results stored") and WP4's "works with a real provider": **not run** (see open items).
- The mcp-siebel config in the stack is a template rendered from environment values (WP7).
- The 0.2.3 CHANGELOG entry is untouched (it still mentions `dev/edge-sandbox`).

## Any server change and why
None in `src/`. The version number only (`pyproject.toml`). PLAN.md section 10 allowed server changes only when the harness needed them; it needed none.

## Test and E2E results (this session, 2026-12-18, local stack, mocks)
- Server: `uv run python -m pytest -q` → **765 passed**; `ruff check src tests` clean; `mypy src` clean (36 files). `tests/test_harness_separation.py` + `tests/test_packaging.py` → 6 passed.
- Harness: `make test` → backend **209 passed**, ruff (src/tests/dev/eval) and mypy clean, i18n ok (85 keys), `next build` ok, UI tests **15 passed**.
- Stack (with `HARNESS_TOPIC_FILTER_MODE=rules+llm`): `make e2e` → **8 passed**; `make eval-tools` → **234 passed, 0 failed** (3 users); `make eval-edge` → `EDGE CHECKS OK` and `EXCHANGE CHECK OK`; `make eval-smoke` → **0 failing of 54 turns**; `external_mcp_client.py --user cable` → `EXTERNAL MCP CLIENT FLOW OK`; `bff_login_check.py --user cable --expect-roles siebel-reader` → `BFF LOGIN FLOW OK`; `chat_turn_check.py --user cable --other-user ccheng` → `CHAT TURN OK`.
- Afterwards the variable was unset and `make up` returned the stack to the bundled read-only spec and `rules` mode.
- Link check over the new/changed docs: no broken relative links.
- **Not verified:** CI on GitHub (nothing pushed); `harness-e2e.yml` on a runner; full suites with a real model; `tool_smoke --target siebel`; `poc`/`real-siebel`; mkcert on Windows/Linux and the O6 fallbacks.

## How to run locally
See `docs/harness/deploy-local.md`. In short: `brew install mkcert; mkcert -install; cp harness/deploy/.env.example harness/deploy/.env` (fill in every `change-me`), `make certs && make up`, open `https://chat.localhost` (users `cable`, `ccheng`, `mnash`; password `KC_SAMPLE_PASSWORD`). Checks: `make test`, `make e2e`, `make eval-*` (docs/harness/eval.md; wait 60 s between runs that sign the same users in).

## How to verify (must pass at the start of the next session, if there is one)
- `git status --short` clean (ignore `harness/backend/.pyproject.toml.swp`); `git log --oneline -4` → this commit, `6aa8142`, `d3a5b25`, `00baca7`.
- `git diff main --stat -- src` → empty.
- `uv run python -m pytest -q` → 765 passed; `uv run ruff check src tests`; `uv run mypy src`; `make test` → 209 / 15 passed.

## Open items (PLAN.md section 16 and the rest)
- **O1** — the author of the customer-test harness has not confirmed that the ported suites/scripts may be published under MIT. `harness/README.md` says so. **Maintainer must confirm before release** (or drop `eval/suites/` and the three ported scripts).
- **O2** — token-exchange scope behaviour differs between Keycloak versions; the guide's verification step (`idp_verify.py`) is mandatory per customer. Validated on 26.8.3 only.
- **O3** — Siebel scope `workspace` for ordinary users: the customer's Siebel team must accept it, or `describe_repository` stays disabled. **Maintainer/customer confirmation pending.**
- **O4** — ChatGPT as external client needs a public domain; only testable in a `poc` setup (not executed).
- **O5** — provider differences: adapters are small and tested with recorded/synthetic responses only; no real provider was called.
- **O6** — mkcert on Windows and behind proxies: fallbacks documented, untested.
- **O7** — self-hosted runner security: workflow and `ci-runner.md` follow section 12.2; no runner exists, so the `e2e` job has never run on GitHub.
- Real-model run (WP4 and WP8): needs a decision and a key; `make eval SUITE=en` / `SUITE=de`, store the reports. Data-heavy prompts need a real Siebel to be meaningful.
- Privacy notes (in `docs/harness/guardrails.md`): the blocked-message text (≤160 characters) is stored in the audit log; one uvicorn worker; httpx2 logs URLs at INFO; session expiry mid-stream ends the turn with an error.
- The harness is PoC-grade: no HA, backups or hardening.

## Release checklist (for the maintainer)
- [ ] **O1**: author's confirmation that the ported eval material may be published under MIT (or remove it); then update the "pending confirmation" sentence in `harness/README.md`.
- [ ] **O3**: customer Siebel team's decision on scope `workspace` (or keep `describe_repository` disabled in that deployment); no code change needed.
- [ ] Decide on `handoff/0.3.0/`: remove before merging to `main`, or move to `docs/releases/0.3.0/`; record the decision (DECISIONS.md or the merge commit).
- [ ] Review the branch (153+ files; `git diff main --stat`); the plan's rule that nothing is pushed without approval still holds.
- [ ] Optionally run the real-model suites and store the reports; run `tool_smoke --target siebel` against a real Siebel when available.
- [ ] Set up the runner per `docs/harness/ci-runner.md`, push the branch, confirm GitHub CI is green: `ci.yml`, `harness.yml` (backend, frontend, UI tests) **and `harness-e2e.yml`** (first run likely needs fixes on the VM — see ci-runner.md).
- [ ] Confirm the version: `pyproject.toml` is 0.3.0 (the harness backend and frontend are 0.3.0); set the CHANGELOG date to the actual release date.
- [ ] Re-read `CHANGELOG.md` 0.3.0 "Known limits" — it must still be true at release time.
- [ ] Docs links: `README.md`, `ROADMAP.md`, `docs/harness/*`, `docs/deployment-edge.md`, `docs/keycloak-integration.md` (a link check was clean in this session).
- [ ] Merge to `main`, tag `v0.3.0`, push — maintainer's action only. The release workflow cuts a GitHub Release on a `v*` tag; PyPI publishing is deferred to 0.4.0 per the roadmap.

## Environment notes
- The stack was left running in the default configuration (`make up`, bundled read-only spec, topic filter `rules`).
- `harness/eval/results/` holds reports of this session (git-ignored).

## Next work package
- None. This was the last work package. Next: the maintainer's release checklist above.
