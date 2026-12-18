# Harness targets (release 0.3.0 — PLAN.md section 8.1). `test` runs the
# harness backend and frontend checks (incl. the UI tests against a fake BFF,
# no Docker needed); `e2e` drives the running stack (`make up`) in a browser.
# The evaluation target ships in WP8.

COMPOSE := docker compose -f harness/deploy/compose.yaml

# The spec the browser tests run against: the bundled one with create_record
# enabled (the bundled spec disables every write tool).
E2E_SPEC := /specs/tool_specs.e2e.json

.PHONY: certs up down test e2e e2e-stack eval

certs:
	bash harness/deploy/certs/scripts/certs.sh

up:
	$(COMPOSE) --profile example-idp up -d

down:
	$(COMPOSE) --profile example-idp down

test:
	cd harness/backend && uv run python -m pytest -q
	cd harness/backend && uv run ruff check src tests dev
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

eval:
	@echo "make eval ships in WP8 (evaluation suites against the stack)"
	@exit 1
