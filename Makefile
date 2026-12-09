# Makefile for myetl.
#
# Every Python tool runs through `uv run --locked`: the environment is synced
# from uv.lock first, and the run fails if uv.lock is out of date with
# pyproject.toml (run `make lock` after changing dependencies).
#
# Deploy recipes are added in a later step.

SHELL       := /usr/bin/env bash
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help

UV_RUN := uv run --locked

API_HOST := 127.0.0.1
API_PORT := 8000

# Environment the docker-* recipes act on, e.g. `make docker-run ENV=prod`.
# Only dev image is built. Test and prod receive the dev image re-tagged by
# docker-promote, so each environment runs the image tested before it.
ENVIRONMENTS := dev test prod
ENV := $(word 1, $(ENVIRONMENTS))
ifeq ($(filter $(ENV),$(ENVIRONMENTS)),)
$(error ENV must be one of: $(ENVIRONMENTS); got '$(ENV)')
endif

APP_NAME := myetl
IMAGE_NAME := $(APP_NAME):$(ENV)

# Each environment has its own container, volume and host port, so all
# three can run side by side. The port listens on loopback only.
CONTAINER := $(APP_NAME)-$(ENV)
DATA_VOLUME := $(APP_NAME)-$(ENV)-data
HOST_PORT_dev := 8000
HOST_PORT_test := 8001
HOST_PORT_prod := 8002
HOST_PORT := $(HOST_PORT_$(ENV))
# Port and data directory inside the container (Dockerfile: EXPOSE,
# VOLUME).
CONTAINER_PORT := 8000
CONTAINER_DATA_DIRECTORY := /app/data

# pycodestyle (the PEP 8 reference checker) does not read pyproject.toml,
# so its options live here.
PYCODESTYLE_ARGS := --max-line-length=79 --max-doc-length=72 \
	--ignore=E121,E123,E126,E203,E226,E24,E704,W503
PY_SOURCES := src tests scripts

.PHONY: help sync lock format format-check lint typecheck test coverage check \
	run serve fixtures clean docker-build docker-promote docker-run \
	docker-stop test-integration audit start-release

help: ## List available recipes
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "} {printf "  %-16s %s\n", $$1, $$2}'

sync: ## Create/update .venv exactly from uv.lock (incl. dev group)
	uv sync --locked

lock: ## Re-resolve uv.lock after editing dependencies in pyproject.toml
	uv lock

format: ## Format code in place (ruff format + import sorting)
	$(UV_RUN) ruff check --select I --fix .
	$(UV_RUN) ruff format .

format-check: ## Fail if any file would be reformatted (CI)
	$(UV_RUN) ruff format --check .

lint: ## Run the linters: ruff, pycodestyle, hadolint, zizmor, shellcheck
	$(UV_RUN) ruff check .
	$(UV_RUN) pycodestyle $(PYCODESTYLE_ARGS) $(PY_SOURCES)
	$(UV_RUN) hadolint Dockerfile
	$(UV_RUN) zizmor --offline --quiet .github/workflows
	$(UV_RUN) shellcheck scripts/*.sh

typecheck: ## Run mypy in strict mode
	$(UV_RUN) mypy

test: ## Run the unit tests only
	$(UV_RUN) pytest

coverage: ## Run the test suite with branch coverage
	$(UV_RUN) pytest --cov --cov-report=term-missing

check: format-check lint typecheck test ## Run all quality gates (same set as CI)

run: ## Run the ETL once and write data/output/myetl.csv (needs network)
	$(UV_RUN) python -m myetl

serve: ## Start the API on API_HOST:API_PORT (default 127.0.0.1:8000)
	$(UV_RUN) uvicorn --factory myetl.api.app:create_app \
		--host "$(API_HOST)" --port "$(API_PORT)" --workers 1

fixtures: ## Re-record test fixtures from the live sources (needs network)
	$(UV_RUN) python scripts/record_fixtures.py

clean: ## Remove caches and build output (keeps .venv)
	rm -rf .mypy_cache .pytest_cache .ruff_cache .coverage htmlcov build dist
	find . -type d -name __pycache__ -prune -exec rm -rf {} +

docker-build: ## Build myetl:dev images only (test and prod: see docker-promote)
	@test "$(ENV)" = dev || { \
		echo "docker-build needs ENV=dev - got ENV=$(ENV)" >&2; \
		exit 1; \
	}
	docker build --tag "$(APP_NAME):$(ENV)" .

docker-promote: ## Re-tag the previous environment's image as ENV (test, prod)
	@case "$(ENV)" in \
		test) docker tag "$(APP_NAME):dev" "$(IMAGE_NAME)" ;; \
		prod) docker tag "$(APP_NAME):test" "$(IMAGE_NAME)" ;; \
		*) echo "docker-promote needs ENV=test or ENV=prod - got ENV=$(ENV)" >&2; \
		   exit 1 ;; \
	esac

docker-run: ## Start the ENV container from IMAGE_NAME on 127.0.0.1:HOST_PORT
	docker run --detach --name "$(CONTAINER)" \
		--publish "127.0.0.1:$(HOST_PORT):$(CONTAINER_PORT)" \
		--volume "$(DATA_VOLUME):$(CONTAINER_DATA_DIRECTORY)" "$(IMAGE_NAME)"

# `docker stop` sends SIGTERM and waits, so uvicorn finishes open requests
# before the container is removed. A run in progress stops; the last CSV
# stays as it was, because it is replaced only by a complete new file.
docker-stop: ## Stop and remove the ENV container; its data volume stays
	docker stop "$(CONTAINER)"
	docker rm "$(CONTAINER)"

test-integration: ## Test IMAGE_NAME in Docker containers (build or promote it first)
	INTEGRATION_IMAGE="$(IMAGE_NAME)" $(UV_RUN) pytest -m integration

# pip-audit checks the exact versions pinned in uv.lock, exported with
# their hashes, against the PyPI vulnerability data. --disable-pip: no
# temporary venv; the pinned versions are taken as they are.
audit: ## Check locked dependencies for known vulnerabilities (needs network)
	requirements_file="$$(mktemp)"; \
	trap 'rm -f "$$requirements_file"' EXIT; \
	uv export --locked --all-groups --no-emit-project --quiet \
		--format requirements.txt --output-file "$$requirements_file"; \
	$(UV_RUN) pip-audit --disable-pip --require-hashes \
		--requirement "$$requirements_file" --progress-spinner off

start-release: ## Start a release: make start-release VERSION=x.x.x
	scripts/start_release.sh "$(VERSION)"
