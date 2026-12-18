# Harness targets (release 0.3.0 — PLAN.md section 8.1). `test` runs the
# harness backend and frontend checks (incl. the UI tests against a fake BFF,
# no Docker needed); `e2e` drives the running stack (`make up`) in a browser.
# The evaluation target ships in WP8.

COMPOSE := docker compose -f harness/deploy/compose.yaml

.PHONY: certs up down test e2e eval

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

e2e:
	cd harness/frontend && npm run test:stack

eval:
	@echo "make eval ships in WP8 (evaluation suites against the stack)"
	@exit 1
