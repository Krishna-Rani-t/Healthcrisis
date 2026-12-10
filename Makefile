# Developer shortcuts. Run `make help` for the list.
.PHONY: help install lint typecheck test check build run-backend run-frontend deploy

help:  ## Show available targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

install:  ## Install backend and frontend dependencies
	cd backend && pip install -r requirements-dev.txt
	cd frontend && npm ci

lint:  ## Lint and format-check both apps
	cd backend && ruff check . && ruff format --check .
	cd frontend && npm run lint && npm run format:check

typecheck:  ## Static type checks (mypy --strict, tsc)
	cd backend && mypy app tests
	cd frontend && npm run typecheck

test:  ## Run all tests with coverage gates
	cd backend && pytest --cov=app
	cd frontend && npm run coverage

check: lint typecheck test  ## Everything CI runs

build:  ## Production build of the UI
	cd frontend && npm run build

run-backend:  ## API on http://localhost:8000
	cd backend && uvicorn app.main:app --reload --port 8000

run-frontend:  ## UI on http://localhost:5173
	cd frontend && npm run dev

deploy:  ## Deploy to Google Cloud Run (from Cloud Shell)
	bash deploy.sh
