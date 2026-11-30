# Plague — outbreak simulator. See README.md.
.PHONY: help setup data fetch bundle dev dev-backend dev-frontend build test test-backend test-frontend e2e lint run docker bench clean

PLAGUE_HOST ?= 127.0.0.1
PLAGUE_PORT ?= 8000
NPM ?= npm

help:
	@echo "make setup   - install Python (uv) and frontend (npm) dependencies"
	@echo "make data    - fetch raw data and rebuild data/bundle (network required)"
	@echo "make dev     - backend with reload + Vite dev server (proxying /api, /ws)"
	@echo "make build   - build the frontend into frontend/dist"
	@echo "make test    - run backend and frontend tests"
	@echo "make e2e     - build and run the Playwright smoke test (uses local Chrome)"
	@echo "make run     - production mode: FastAPI serves API + built frontend"
	@echo "make docker  - build the Docker image"

setup:
	uv sync
	cd frontend && $(NPM) install

data: fetch bundle

fetch:
	uv run --group data python tools/data/fetch.py

bundle:
	uv run --group data python tools/data/build_bundle.py

dev:
	@echo "Backend on :$(PLAGUE_PORT), Vite on :5173 (open http://localhost:5173)"
	$(MAKE) -j2 dev-backend dev-frontend

dev-backend:
	PLAGUE_HOST=$(PLAGUE_HOST) PLAGUE_PORT=$(PLAGUE_PORT) uv run uvicorn plague.main:create_app --factory --reload --reload-dir backend --host $(PLAGUE_HOST) --port $(PLAGUE_PORT)

dev-frontend:
	cd frontend && $(NPM) run dev

build:
	cd frontend && $(NPM) install && $(NPM) run build

test: test-backend test-frontend

test-backend:
	uv run pytest

test-frontend:
	@if [ -d frontend/node_modules ]; then cd frontend && $(NPM) run test && $(NPM) run check; else echo "frontend deps not installed; run 'make setup'"; fi

e2e:
	cd frontend && $(NPM) run test:e2e

bench:
	uv run python tools/bench_engine.py

lint:
	uv run ruff check backend tools
	uv run ruff format --check backend tools

run:
	PLAGUE_HOST=$(PLAGUE_HOST) PLAGUE_PORT=$(PLAGUE_PORT) uv run python -m plague.main

docker:
	docker build -f deploy/Dockerfile -t plague:latest .

clean:
	rm -rf frontend/dist .pytest_cache .ruff_cache
