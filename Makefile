.PHONY: setup lint test check-reqs up down logs

setup: ## Install dependencies and create a local .env with a generated database password
	uv sync
	uv run python scripts/make_env.py

lint: ## Static checks (style, likely bugs, security rules)
	uv run ruff check .
	uv run ruff format --check .

test: lint ## Lint, then run the test suite
	uv run pytest

check-reqs: ## Check the requirements matrix against the brief
	uv run python scripts/check_requirements.py

up: ## Build and start the local stack, and wait until every service is healthy
	docker compose up -d --build --wait

down: ## Stop the local stack (data is kept in the pgdata volume)
	docker compose down

logs:
	docker compose logs -f --tail=100
