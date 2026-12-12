.PHONY: setup lint test check-reqs data data-small up down logs

PAYSIM ?= data/raw/paysim/PS_20174392719_1491204439457_log.csv

setup: ## Install dependencies and create a local .env with a generated database password / 依存ライブラリを入れ、生成した DB パスワード入りの .env を作る
	uv sync
	uv run python scripts/make_env.py

lint: ## Static checks (style, likely bugs, security rules) / 静的検査（書式、バグになりやすい書き方、セキュリティ）
	uv run ruff check .
	uv run ruff format --check .

test: lint ## Lint, then run the test suite / lint のあと、テストを実行する
	uv run pytest

check-reqs: ## Check the requirements matrix against the brief / 要件の対応表を課題文と突き合わせる
	uv run python scripts/check_requirements.py

data: ## Generate the dataset from the PaySim file (see README for the download) / PaySim のファイルからデータセットを生成する（ダウンロードは README を参照）
	uv run python -m datagen.build --paysim $(PAYSIM)

data-small: ## Generate a small dataset from a PaySim-shaped stand-in (no download needed) / PaySim の代用データから小さいデータセットを生成する（ダウンロード不要）
	uv run python -m datagen.build --synthetic-base --small

up: ## Build and start the local stack, and wait until every service is healthy / ローカルの環境をビルドして起動し、全サービスが正常になるまで待つ
	docker compose up -d --build --wait

down: ## Stop the local stack (data is kept in the pgdata volume) / ローカルの環境を止める（データは pgdata ボリュームに残る）
	docker compose down

logs:
	docker compose logs -f --tail=100
