.PHONY: setup lint test check-reqs fetch-loghub data data-small up down logs

PAYSIM ?= data/raw/paysim/PS_20174392719_1491204439457_log.csv
LOGHUB ?= data/raw/loghub
LOGHUB_URL = https://raw.githubusercontent.com/logpai/loghub/master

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

fetch-loghub: ## Download the three Loghub sample logs, about 0.6 MB / Loghub のサンプルログ3つ（約 0.6 MB）をダウンロードする
	mkdir -p $(LOGHUB)
	curl -fsSL -o $(LOGHUB)/Apache_2k.log $(LOGHUB_URL)/Apache/Apache_2k.log
	curl -fsSL -o $(LOGHUB)/OpenSSH_2k.log $(LOGHUB_URL)/OpenSSH/OpenSSH_2k.log
	curl -fsSL -o $(LOGHUB)/Linux_2k.log $(LOGHUB_URL)/Linux/Linux_2k.log

data: ## Generate the dataset from PaySim and Loghub (see README for the downloads) / PaySim と Loghub からデータセットを生成する（ダウンロードは README を参照）
	uv run python -m datagen.build --paysim $(PAYSIM) --loghub $(LOGHUB)

data-small: ## Generate a small dataset from a PaySim-shaped stand-in (no download needed) / PaySim の代用データから小さいデータセットを生成する（ダウンロード不要）
	uv run python -m datagen.build --synthetic-base --small

up: ## Build and start the local stack, and wait until every service is healthy / ローカルの環境をビルドして起動し、全サービスが正常になるまで待つ
	docker compose up -d --build --wait

down: ## Stop the local stack (data is kept in the pgdata volume) / ローカルの環境を止める（データは pgdata ボリュームに残る）
	docker compose down

logs:
	docker compose logs -f --tail=100
