# shopstack-web developer commands. Run `make help` for the list.
# This repo ships its own release artifacts: the image (Dockerfile), the Helm chart
# (chart/) and a local stack (compose.yaml). Environments live in the platform repos.

PYTHON ?= python3.13
VENV   := .venv
BIN    := $(VENV)/bin
WEB_URL ?= http://localhost:8080
COMPOSE ?= docker compose
# Which shopstack-api contract to pin: a release tag (or a path to a local checkout)
API_CONTRACT ?= v1.1.0

# Container image (make image / image-scan / image-run)
IMAGE      ?= shopstack-web
IMAGE_TAG  ?= dev
VERSION    := $(shell sed -n 's/^__version__ = "\(.*\)"/\1/p' shopstack_web/__init__.py)
GIT_SHA    := $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)
BUILD_TIME := $(shell date -u +%Y-%m-%dT%H:%M:%SZ)

.DEFAULT_GOAL := help
.PHONY: help setup lock lint format test test-contract update-contract run smoke image image-scan image-run compose-network compose-up compose-test compose-ps compose-logs compose-down clean

help: ## Show this help
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-16s %s\n", $$1, $$2}'

setup: ## Create .venv and install the service plus test tools
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --upgrade pip
	$(BIN)/pip install -r requirements.txt -r requirements-dev.txt
	$(BIN)/pip install --no-deps -e .
	@test -f .env || (cp .env.example .env && echo "Created .env from .env.example")

lock: ## Re-pin dependency versions (after changing pyproject.toml)
	./scripts/lock_requirements.sh

lint: ## Lint and check formatting
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

format: ## Fix lint issues and format the code
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .

test: ## Run all tests (no API or database needed)
	$(BIN)/pytest

test-contract: ## Run only the API contract tests
	$(BIN)/pytest -q tests/test_web_contract.py

update-contract: ## Pin the API contract: make update-contract API_CONTRACT=v1.1.0 (or a local path)
	./scripts/update_api_contract.sh $(API_CONTRACT)

run: ## Run the web UI on :8080 (needs an API at API_BASE_URL)
	./scripts/run_local.sh

smoke: ## Read-only smoke test against WEB_URL
	$(BIN)/python scripts/smoke_test.py --url $(WEB_URL)

image: ## Build the container image (default IMAGE:IMAGE_TAG = <service>:dev)
	docker build -t $(IMAGE):$(IMAGE_TAG) \
	  --build-arg APP_VERSION=$(VERSION) --build-arg GIT_SHA=$(GIT_SHA) --build-arg BUILD_TIME=$(BUILD_TIME) .

image-scan: ## Scan the image with Trivy (fails on fixable HIGH/CRITICAL)
	trivy image --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 $(IMAGE):$(IMAGE_TAG)

image-run: ## Run the image on :8080 (API_BASE_URL defaults to an API on this machine's :8000)
	docker run --rm -p 8080:8080 -e LOG_FORMAT=text \
	  -e API_BASE_URL=$${API_BASE_URL:-http://host.docker.internal:8000} $(IMAGE):$(IMAGE_TAG)

# --- Local stack: Docker Compose (compose.yaml) -----------------------------

compose-network: ## Create the shared `shopstack` network the API also joins
	@docker network inspect shopstack >/dev/null 2>&1 || docker network create shopstack

compose-up: compose-network ## Build the image, start the web tier, wait until healthy
	APP_VERSION=$(VERSION) GIT_SHA=$(GIT_SHA) BUILD_TIME=$(BUILD_TIME) $(COMPOSE) up --build --detach --wait
	@echo "Store: $(WEB_URL)"

compose-test: compose-up ## Start the web tier and run the smoke test (needs the API running)
	python3 scripts/smoke_test.py --url $(WEB_URL)

compose-ps: ## Show service status and health
	$(COMPOSE) ps --all

compose-logs: ## Follow logs
	$(COMPOSE) logs --follow

compose-down: ## Stop the web tier
	$(COMPOSE) down

clean: ## Remove caches
	rm -rf .pytest_cache .ruff_cache build *.egg-info
	find . -name __pycache__ -type d -prune -not -path "./$(VENV)/*" -exec rm -rf {} +
