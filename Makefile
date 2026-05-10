.DEFAULT_GOAL := help
COMPOSE := docker compose -f docker/docker-compose.yml

.PHONY: help install sync backend streamlit dev fmt lint check \
        up up-build down restart logs ps shell-backend shell-streamlit \
        ngrok db-reset clean

help:  ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "Targets:\n"} /^[a-zA-Z_-]+:.*##/ {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ----- Local (uv) -----
sync:  ## uv sync — install all dependencies
	uv sync

install: sync  ## Alias for sync

backend:  ## Run FastAPI locally with --reload
	uv run uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000

streamlit:  ## Run Streamlit admin app locally
	uv run streamlit run streamlit_app/app.py

dev:  ## Run backend + streamlit in parallel (uses & ; Ctrl-C kills both)
	@trap 'kill 0' INT; \
	uv run uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000 & \
	uv run streamlit run streamlit_app/app.py & \
	wait

fmt:  ## ruff format
	uv run ruff format backend streamlit_app

lint:  ## ruff check (with --fix)
	uv run ruff check --fix backend streamlit_app

check:  ## ruff check + import smoke-test
	uv run ruff check backend streamlit_app
	uv run python -c "from backend.app.main import app; import backend.app.pipeline.voice_pipeline; print('imports ok')"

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

shell-streamlit:  ## Exec into the streamlit container
	$(COMPOSE) exec streamlit bash

# ----- Utility -----
ngrok:  ## Start ngrok tunnel to localhost:8000 (set TWILIO_WEBSOCKET_URL from the wss URL)
	ngrok http 8000

db-reset:  ## Delete the local SQLite file (next start recreates schema)
	rm -f data/auris.db data/auris.db-journal

clean:  ## Remove .venv and tool caches
	rm -rf .venv .ruff_cache .pytest_cache __pycache__
	find . -type d -name __pycache__ -exec rm -rf {} +
