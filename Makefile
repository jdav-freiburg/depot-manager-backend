# Makefile for running the JDAV Backend

.PHONY: run run_auth db test integration integration_up integration_down help
.DEFAULT_GOAL := run

run: ## spawn test mongo db and launch the dev entry point (simulated auth) in hot reload mode
	docker compose -f docker/docker-compose.yaml up -d mongo
	-uv run uvicorn depot_server.devtools.app:app --reload
	docker compose -f docker/docker-compose.yaml down

run_auth: ## spawn test mongo db and launch the production app in hot reload mode; needs API_CONFIG_DIRECTORY_TYPE=authentik plus API_CONFIG_DIRECTORY_AUTHENTIK_BASE_URL and _TOKEN
	docker compose -f docker/docker-compose.yaml up -d mongo
	uv run uvicorn depot_server.api:app --reload
	docker compose -f docker/docker-compose.yaml down

db: ## launch a mongo db in background
	docker compose -f docker/docker-compose.yaml up -d mongo

test: ## run the unittests
	uv run --locked pytest tests/unittest

IT_COMPOSE := docker compose -f tests/integration/docker-compose.yaml -p depot-it
# CI passes IT_UP_FLAGS=--no-build to use an already loaded depot-backend:integration image
IT_UP_FLAGS ?= --build

IT_UP = $(IT_COMPOSE) up -d --wait $(IT_UP_FLAGS)

integration_up: ## start the integration test stack (postgres, mailpit, redis, backend, worker, beat, fake IdP), building the image
	$(IT_UP)

integration_down: ## stop the integration test stack and remove its volumes
	$(IT_COMPOSE) down -v

integration: ## run the integration tests against a fresh stack, then tear it down (always)
	$(IT_UP); status=$$?; \
	if [ $$status -ne 0 ]; then $(IT_COMPOSE) logs; else uv run --locked pytest tests/integration/test; status=$$?; fi; \
	$(IT_COMPOSE) down -v; exit $$status

help: ## list all targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "%-18s %s\n", $$1, $$2}'
