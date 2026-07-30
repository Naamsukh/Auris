.DEFAULT_GOAL := help
COMPOSE := docker compose -f docker/docker-compose.yml

.PHONY: help install sync backend fmt lint check test \
        migrate migration \
        up up-build down restart logs ps shell-backend \
        ngrok db-reset clean

help:  ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "Targets:\n"} /^[a-zA-Z_-]+:.*##/ {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ----- Local (uv) -----
sync:  ## uv sync — install all dependencies
	uv sync

install: sync  ## Alias for sync

backend:  ## Run FastAPI locally with --reload
	uv run uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000

fmt:  ## ruff format
	uv run ruff format backend

lint:  ## ruff check (with --fix)
	uv run ruff check --fix backend

check:  ## ruff check + import smoke-test
	uv run ruff check backend
	uv run python -c "from backend.app.main import app; import backend.app.pipeline.voice_pipeline; print('imports ok')"

test:  ## pytest (needs Postgres: docker compose up -d db)
	uv run pytest

# ----- Migrations -----
migrate:  ## alembic upgrade head
	uv run alembic upgrade head

migration:  ## Autogenerate a revision: make migration m="add widgets"
	uv run alembic revision --autogenerate -m "$(m)"

# ----- Docker -----
up:  ## docker compose up (detached)
	$(COMPOSE) up -d

up-build:  ## docker compose up --build (foreground)
	$(COMPOSE) up --build

down:  ## docker compose down
	$(COMPOSE) down

restart:  ## Restart all docker services
	$(COMPOSE) restart

logs:  ## Tail docker logs (Ctrl-C exits)
	$(COMPOSE) logs -f

ps:  ## Show docker service status
	$(COMPOSE) ps

shell-backend:  ## Exec into the backend container
	$(COMPOSE) exec backend bash

# ----- Utility -----
ngrok:  ## Start ngrok tunnel to localhost:8000 (set TWILIO_WEBSOCKET_URL from the wss URL)
	ngrok http 8000

db-reset:  ## Destroy the Postgres volume (next `up` re-runs initdb + migrations)
	$(COMPOSE) rm -sfv db
	docker volume rm -f auris_auris-pgdata

clean:  ## Remove .venv and tool caches
	rm -rf .venv .ruff_cache .pytest_cache __pycache__
	find . -type d -name __pycache__ -exec rm -rf {} +
