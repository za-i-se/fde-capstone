.PHONY: setup lint test check-reqs data data-small up down logs

PAYSIM ?= data/raw/paysim/PS_20174392719_1491204439457_log.csv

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

data: ## Generate the dataset from the PaySim file (see README for the download)
	uv run python -m datagen.build --paysim $(PAYSIM)

data-small: ## Generate a small dataset from a PaySim-shaped stand-in (no download needed)
	uv run python -m datagen.build --synthetic-base --small

up: ## Build and start the local stack, and wait until every service is healthy
	docker compose up -d --build --wait

down: ## Stop the local stack (data is kept in the pgdata volume)
	docker compose down

logs:
	docker compose logs -f --tail=100
