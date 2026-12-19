# WP1 handoff — harness skeleton: layout, backend, frontend, separation, CI

## State

- Branch / last commit: `feat/0.3.0-harness` @ `aee6ac7`
- Commits of this WP:
  - `dd46ad0` feat(harness): backend skeleton — config model, app factory, health endpoint
  - `f186cc2` feat(harness): frontend skeleton — Next.js static export, i18n EN/DE, Tailwind
  - `aee6ac7` feat(harness): WP1 integration — separation tests, Makefile, README, CI workflow
- Status: done

## What was built

- Backend (`harness/backend`, package `mcp-siebel-harness`, import name
  `mcp_siebel_harness`, Python 3.12, FastAPI, pydantic-settings):
  - `config.py`: the whole configuration (PLAN.md section 8.2) as pydantic
    sections — one JSON file (`HARNESS_CONFIG`) plus env overrides
    (`HARNESS_` prefix, `__` into sections, e.g. `HARNESS_LLM__MODEL`).
    Fail-closed like the server: unknown keys, a secret-looking key in the
    file (exact-name/suffix match, so `max_tokens` passes), bad values
    (error names the file and the path). Secrets only as `*_env` names.
  - `app.py`: `create_app()` with `/health` (detail-free).
  - `dev/generate_config_schema.py` + `src/mcp_siebel_harness/config.schema.json`
    (authoring aid, drift-tested) and `harness/deploy/harness.config.example.json`
    (loads against the model — tested).
  - tests (16): config precedence/fail-closed, schema drift, example loads,
    `/health`, separation (AST scan: the harness never imports `mcp_siebel`).
- Frontend (`harness/frontend`, Next.js 16 App Router, static export,
  TypeScript, Tailwind 4, ESLint 10, TypeScript 5):
  - `src/i18n`: `en.json`/`de.json` with `scripts/check-i18n.mjs` parity
    check (12 keys both languages); language from the browser, switcher
    persists in localStorage (the static export has no server round-trip).
  - `src/app`: placeholder page with switcher + chat-area placeholder
    (real chat is WP5); layout uses plain `React.ReactNode` so `tsc` runs
    without a prior build.
  - `react-markdown` + `remark-gfm` declared (used from WP5);
    `@playwright/test` + minimal `playwright.config.ts` (tests WP5/WP8).
- Integration:
  - `tests/test_harness_separation.py` (server suite, 765 tests total now):
    server never imports `mcp_siebel_harness`; wheel packages assertion
    (`packages == ["src/mcp_siebel"]` is the structural guarantee that
    nothing from `harness/` ships with the server).
  - `Makefile` (repo root): `test` runs the full backend+frontend chain;
    `certs`/`up`/`down`/`e2e`/`eval` are honest stubs naming their WP.
  - `harness/README.md` (what it is, separation rules, attribution/O1).
  - `.github/workflows/harness.yml`: path-filtered `backend` (uv: pytest,
    ruff, mypy) and `frontend` (npm: lint, check:i18n, typecheck, build)
    jobs. The e2e job on the self-hosted runner is added in WP8.

## How to verify (must pass at the start of the next session)

- `cd "/Users/uritter/Development/PaW Development/mcp-siebel" && git status --short` → clean, on `feat/0.3.0-harness`
- `git log --oneline -5` → `aee6ac7`, `f186cc2`, `dd46ad0`, `9a6d1a7`, `74a8da3`
- `uv run python -m pytest -q` → 765 passed (server suite, incl. the two new separation tests)
- `make test` → backend 16 passed / ruff / mypy green, frontend lint + i18n parity (12 keys) + typecheck + static build green (exit 0)
- Frontend fresh-checkout order works without a prior build:
  `cd harness/frontend && rm -rf .next next-env.d.ts && npm run lint && npm run typecheck`

## Deviations from PLAN.md

- `harness.yml` was created in WP1 (backend+frontend jobs) rather than WP8 —
  WP1's "done when" is "CI backend and frontend green", which needs the
  workflow to exist. The e2e job stays in WP8 as planned — recorded in
  DECISIONS.md: yes.
- Config defaults for keys the plan left open (llm.max_tokens 4096,
  llm.temperature 0.2, mcp.url, storage.sqlite_path, oidc.scopes,
  oidc.role_claim) — planner-level details, all overridable — recorded in
  DECISIONS.md: yes.
- No other deviations.

## Known issues and open points

- The WP1 commits are **not pushed yet** — `harness.yml` has therefore not
  run on GitHub. Local equivalents of both jobs are green (`make test`).
  Push to trigger CI; the next session should not treat a red harness CI as
  its own failure but fix it if it appears.
- The plugin's automated security review of the backend commit did not
  complete (API refused; log: `/Users/uritter/.claude/security/log.txt`).
- `tests/test_harness_separation.py` pins the wheel via the pyproject
  `packages` config instead of building a wheel per test run (a full `uv
  build` per test would double the suite's runtime); the structural
  guarantee is equivalent — recorded in DECISIONS.md.
- Open items O1–O7 (PLAN.md section 16) unchanged.

## Environment notes

- Repo: `/Users/uritter/Development/PaW Development/mcp-siebel`.
- Harness backend venv: `harness/backend/.venv` (uv; `uv.lock` gitignored,
  consistent with the server). Node locally: 20.17 (CI uses 22 — both
  work with the pinned Next 16.5.3). npm 10.
- No ports, hostnames, certificates or secret `.env` values in use yet
  (the stack is WP2).

## Next work package

- WP2 — Container stack (PLAN.md section 13, suggested split WP2a/WP2b):
  Traefik (mkcert + ACME), Keycloak + Postgres + setup, example realm and
  partial-import file, mcp-siebel image/config, Siebel mock moved and
  extended (introspection, per-user data), `dev/edge-sandbox` removed and
  references updated.
- Inputs it relies on from this WP: `harness/deploy/harness.config.example.json`
  (the config file names and example values the stack must match), the
  Makefile stubs to replace (`certs`, `up`, `down`), `harness/README.md`
  quick-start to fill in, `.github/workflows/harness.yml` (add nothing yet —
  e2e job is WP8).
- First steps:
  1. Decide the split (WP2a: Traefik, certificates, Keycloak + Postgres +
     setup, example realm + partial-import file; WP2b: mcp-siebel image and
     config, Siebel mock, external MCP client check, removal of
     `dev/edge-sandbox` and reference updates) and record it before starting.
  2. Read PLAN.md sections 6 (containers/routes), 7 (Keycloak objects) and
     9 (compose profiles) closely; also `dev/edge-sandbox/` (what moves)
     and `tests/fixtures/siebel_26x/` (mock response shapes).
  3. Compose file with services and profiles (`default`, `real-siebel`,
     `customer-idp`, `poc`, `test`); Traefik with network aliases for all
     public hostnames so the issuer URL is identical inside and outside;
     mount the mkcert root CA into every container that calls HTTPS.
  4. Keycloak pinned by exact tag (≥ 26.2) with its own Postgres; realm
     `siebel-example` (objects K1–K9, `eval-direct`, users cable/ccheng/
     mnash with `siebel_user` attributes and roles); secrets set from
     `.env` by a one-shot setup container (`kcadm.sh`).
  5. Replace the Makefile `certs`/`up`/`down` stubs; done-when: `make up`
     serves `auth`, `mcp` (401 + metadata) and the mock; an external MCP
     client completes a tool call as `cable`.
- Watch out for:
  - Docker Desktop must be running locally; stop the stack (`make down`)
    at the end and never leave it running between sessions.
  - The Siebel mock must introspect every bearer token at Keycloak (K4),
    reject token-less and `SBL_USER`-only requests, and serve per-user data
    (shapes from `tests/fixtures/siebel_26x/`).
  - Traefik middlewares: strip client-supplied identity headers; do not
    route `/health`, `/metrics` or the REST routes of mcp-siebel.
  - The example realm carries no secrets — passwords are set at setup time
    from `.env`; a test keeps `realm-example.json` and
    `customer-partial-import.example.json` consistent on K1–K9.
