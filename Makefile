# Harness targets (release 0.3.0 — PLAN.md section 8.1). `test` runs the
# harness backend and frontend checks (incl. the UI tests against a fake BFF,
# no Docker needed); `e2e` drives the running stack (`make up`) in a browser.
# The evaluation target ships in WP8.

COMPOSE := docker compose -f harness/deploy/compose.yaml

# The spec the browser tests run against: the bundled one with create_record
# enabled (the bundled spec disables every write tool).
E2E_SPEC := /specs/tool_specs.e2e.json

.PHONY: certs up down up-customer-idp down-customer-idp test e2e e2e-stack eval eval-smoke eval-tools eval-truth eval-edge

certs:
	bash harness/deploy/certs/scripts/certs.sh

up:
	$(COMPOSE) --profile example-idp up -d

down:
	$(COMPOSE) --profile example-idp down

# A customer's IdP instead of the example Keycloak (IDP_* in harness/deploy/.env,
# see docs/harness/deploy-poc.md). Starts nothing of the example IdP; the
# idp-check one-shot must pass first.
up-customer-idp:
	$(COMPOSE) --profile customer-idp up -d

down-customer-idp:
	$(COMPOSE) --profile customer-idp down

test:
	cd harness/backend && uv run python -m pytest -q
	cd harness/backend && uv run ruff check src tests dev
	# The eval scripts live outside the package: same rules, long lines allowed (one check per line).
	cd harness/backend && uv run ruff check --config pyproject.toml --extend-ignore E501 ../eval
	cd harness/backend && uv run mypy src
	cd harness/frontend && npm run lint
	cd harness/frontend && npm run check:i18n
	cd harness/frontend && npm run typecheck
	cd harness/frontend && npm run build
	cd harness/frontend && npm run test:ui

# Rebuild what the E2E run needs (harness image, the mock with its write
# endpoint, mcp-siebel with the write-enabled spec) and start it.
e2e-stack:
	uv run python harness/deploy/mcp-siebel/make_e2e_spec.py
	MCP_TOOLS_SPEC=$(E2E_SPEC) $(COMPOSE) --profile example-idp up -d --build harness siebel-mock mcp-siebel

# `make up` afterwards returns mcp-siebel to the bundled (read-only) spec:
# compose sees the changed environment and recreates it.
e2e: e2e-stack
	cd harness/frontend && npm run test:stack

# --- evaluation (PLAN.md section 11) -----------------------------------------
# The scripts read KC_SAMPLE_PASSWORD / EVAL_DIRECT_SECRET from harness/deploy/.env.
LOAD_ENV := set -a; . harness/deploy/.env; set +a;

# The two stdlib scripts that must reach the Siebel mock run in a throwaway
# container on the stack's network (the mock is not published to the host).
# SSL_CERT_FILE is the mkcert root; the reports land in harness/eval/results/.
EVAL_RUN := docker run --rm --user $$(id -u):$$(id -g) --network mcp-siebel-harness -e KC_SAMPLE_PASSWORD -e EVAL_DIRECT_SECRET \
	-e SSL_CERT_FILE=/certs/rootCA.pem -v "$(CURDIR)/harness/deploy/certs/rootCA.pem:/certs/rootCA.pem:ro" \
	-v "$(CURDIR)/harness/eval:/eval" -w /eval python:3.12-slim

# Every enabled tool over MCP as each user vs the mock read directly.
eval-tools:
	@mkdir -p harness/eval/results
	$(LOAD_ENV) $(EVAL_RUN) python tool_smoke.py $(ARGS)

# The mock refuses token-less and header-only requests (in-network), and
# Siebel only ever sees exchanged tokens (audience siebel-rest).
eval-edge:
	$(LOAD_ENV) $(EVAL_RUN) python edge_checks.py
	$(LOAD_ENV) uv run python harness/eval/exchange_check.py

# Ground truth from the mock, e.g. make eval-truth ARGS='cable Account/Account --count'
eval-truth:
	$(LOAD_ENV) $(EVAL_RUN) python siebel_truth.py $(ARGS)

# The smoke subset of both suites through the chat as every test user — needs
# the stack up with the scripted llm-mock (the default) and the write-enabled
# spec (make e2e-stack), so the confirmation path is exercised too.
eval-smoke:
	$(LOAD_ENV) uv run python harness/eval/run_suite.py --suite en,de --smoke

# The full suites (slow, throttled): a real Siebel and a real model — set the
# model in .env and SIEBEL_BASE_URL, then e.g. make eval SUITE=de
SUITE ?= en
eval:
	$(LOAD_ENV) uv run python harness/eval/run_suite.py --suite $(SUITE) $(ARGS)
