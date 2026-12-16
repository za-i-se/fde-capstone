.PHONY: setup lint test inspect receive attack-pack dispute-agent simulate-outcomes drift monitor dashboards demo-up demo-check demo-down prepush test-report charts package load drill-release scan-dependencies scan-secrets seed-scan traces intake drills check-reqs fetch-loghub fetch-cfpb cfpb-sample data data-small up down logs db migrate db-reset ingest stream worker rescore train correlate evaluate-rings vectors index evaluate-search

PAYSIM ?= data/raw/paysim/PS_20174392719_1491204439457_log.csv
LOGHUB ?= data/raw/loghub
LOGHUB_URL = https://raw.githubusercontent.com/logpai/loghub/master
CFPB_ARCHIVE ?= data/raw/cfpb/archive
CFPB ?= data/raw/cfpb/complaints_sample.csv
CFPB_URL = https://files.consumerfinance.gov/f/documents

setup: ## Install dependencies and create (or complete) a local .env with generated secrets / 依存ライブラリを入れ、生成したシークレット入りの .env を作る（足りないものは足す）
	uv sync
	uv run python scripts/make_env.py

lint: ## Static checks (style, likely bugs, security rules) / 静的検査（書式、バグになりやすい書き方、セキュリティ）
	uv run ruff check .
	uv run ruff format --check .

test: lint ## Lint, then run the test suite / lint のあと、テストを実行する
	uv run pytest

test-report: ## Run the tests of each gate and write docs/evidence/test-report.md (about nine minutes) / ゲートごとにテストを実行し、docs/evidence/test-report.md を書く（約9分）
	uv run python -m scripts.test_report

charts: ## Draw the charts of the evidence pack from the measured results (docs/images/chart-*.svg) / 証拠一式のグラフを、測った結果から描く（docs/images/chart-*.svg）
	uv run python -m scripts.evidence_charts

# The submission: every file that git tracks at the checked-out commit, and nothing else. The
# local .env, the downloaded and generated data and the uploads are not tracked, so they stay out.
# 提出物: チェックアウトしている commit で git が追跡しているファイルだけ。手元の .env、ダウンロードした
# データと生成したデータ、アップロードは追跡していないので、入らない。
package: ## Write the submission archive dist/fde-capstone.zip from what is committed / コミット済みのものから、提出用の dist/fde-capstone.zip を作る
	mkdir -p dist
	git archive --format=zip --prefix=fde-capstone/ -o dist/fde-capstone.zip HEAD
	ls -lh dist/fde-capstone.zip

# One command that must pass before a push; the push is chained behind it: `make prepush && git push`.
# It reads the committed history, so commit first. A hosted run costs about 26 minutes; this costs none.
# push の前に通すべきものを1つにまとめたコマンド。push はこの後ろにつなぐ: `make prepush && git push`。
# commit 済みの履歴を読むので、先に commit する。ホストされた実行は約 26 分かかるが、これは分数を使わない。
prepush: lint scan-secrets test ## Before a push: lint, the secret scan, every test (then `&& git push`) / push の前に: lint、シークレットのスキャン、すべてのテスト（そのあと `&& git push`）

scan-dependencies: ## Look up every locked dependency in the vulnerability databases; fails on a known vulnerability / lock した依存をすべて脆弱性のデータベースで調べる。既知の脆弱性があれば失敗する
	mkdir -p .cache
	uv export --frozen --no-hashes --no-emit-project --format requirements-txt -q -o .cache/requirements-audit.txt
	uvx pip-audit@2.9.0 -r .cache/requirements-audit.txt --disable-pip --no-deps

# The history of the commit that is checked out, not of every branch: a gate judges the release in front of it.
# A secret on another branch is stopped by that branch's own run.
# チェックアウトしている commit の履歴を調べる。全ブランチの履歴ではない: ゲートが判断するのは、目の前のリリース。
# 別のブランチにあるシークレットは、そのブランチ自身の実行が止める。
scan-secrets: ## Search the git history of this commit for secrets (Gitleaks in a container); fails when one is found / この commit の git の履歴からシークレットを探す（コンテナの Gitleaks）。見つかれば失敗する
	docker run --rm --user 0 -v "$(CURDIR)":/repo:ro ghcr.io/gitleaks/gitleaks:v8.30.1 git /repo --log-opts=HEAD --config /repo/.gitleaks.toml --redact --verbose --no-banner

check-reqs: ## Check the requirements matrix against the brief / 要件の対応表を課題文と突き合わせる
	uv run python scripts/check_requirements.py

fetch-loghub: ## Download the three Loghub sample logs, about 0.6 MB / Loghub のサンプルログ3つ（約 0.6 MB）をダウンロードする
	mkdir -p $(LOGHUB)
	curl -fsSL -o $(LOGHUB)/Apache_2k.log $(LOGHUB_URL)/Apache/Apache_2k.log
	curl -fsSL -o $(LOGHUB)/OpenSSH_2k.log $(LOGHUB_URL)/OpenSSH/OpenSSH_2k.log
	curl -fsSL -o $(LOGHUB)/Linux_2k.log $(LOGHUB_URL)/Linux/Linux_2k.log

fetch-cfpb: ## Download five monthly files of the CFPB narratives archive, about 90 MB / CFPB の本文アーカイブを5か月分（約 90 MB）ダウンロードする
	mkdir -p $(CFPB_ARCHIVE)
	curl -fsSL -o $(CFPB_ARCHIVE)/CCDB_Export_17_April_2026.zip $(CFPB_URL)/CCDB_Export_17_April_2026.zip
	curl -fsSL -o $(CFPB_ARCHIVE)/CCDB_Export_18_May_2026.zip $(CFPB_URL)/CCDB_Export_18_May_2026.zip
	curl -fsSL -o $(CFPB_ARCHIVE)/CCDB_Export_19_June_2026.zip $(CFPB_URL)/CCDB_Export_19_June_2026.zip
	curl -fsSL -o $(CFPB_ARCHIVE)/CCDB_Export_20_July_2026.zip $(CFPB_URL)/CCDB_Export_20_July_2026.zip
	curl -fsSL -o $(CFPB_ARCHIVE)/CCDB_Export_21_August_2026.zip $(CFPB_URL)/CCDB_Export_21_August_2026.zip

cfpb-sample: ## Take the card and money transfer complaints with a narrative out of the archive / アーカイブから、本文つきのカードと送金の苦情を取り出す
	uv run python -m datagen.cfpb --archive $(CFPB_ARCHIVE) --out $(CFPB)

data: ## Generate the dataset from PaySim, Loghub and CFPB (see README for the downloads) / PaySim、Loghub、CFPB からデータセットを生成する（ダウンロードは README を参照）
	uv run python -m datagen.build --paysim $(PAYSIM) --loghub $(LOGHUB) --cfpb $(CFPB)

data-small: ## Generate a small dataset from a PaySim-shaped stand-in (no download needed) / PaySim の代用データから小さいデータセットを生成する（ダウンロード不要）
	uv run python -m datagen.build --synthetic-base --small

db: ## Start only PostgreSQL and wait until it is healthy / PostgreSQL だけを起動し、正常になるまで待つ
	docker compose up -d postgres --wait

migrate: db ## Apply the SQL migrations (creates tables, the vault schema and the application role) / SQL の変更を適用する（表、保管庫のスキーマ、アプリ用の役割を作る）
	uv run python -m riskcopilot.db.migrate

db-reset: db ## Drop all tables and ingested data, then migrate again (local and CI only) / すべての表と取り込んだデータを消し、変更を適用し直す（ローカルと CI だけ）
	uv run python -m riskcopilot.db.migrate --reset

stream: ## Start only Redpanda (the event stream) and wait until it is healthy / Redpanda（イベントストリーム）だけを起動し、正常になるまで待つ
	docker compose up -d redpanda --wait

ingest: migrate stream ## Ingest the generated dataset; transactions are published to the stream (about four minutes) / 生成したデータセットを取り込む。取引はストリームに出す（約4分）
	uv run python -m riskcopilot.ingestion

worker: migrate stream ## Score and store the transactions waiting on the stream, then stop after 5 idle seconds / ストリームで待っている取引を採点して保存し、5秒何も来なければ止まる
	METRICS_PORT=$(or $(METRICS_PORT),9102) uv run python -m riskcopilot.worker --until-idle 5

console: migrate ## Start the API and the analyst console at http://127.0.0.1:8000 / API と、アナリスト用のコンソールを http://127.0.0.1:8000 で起動する
	METRICS_PORT=$(or $(METRICS_PORT),9101) uv run uvicorn riskcopilot.api.main:app --port 8000

receive: migrate stream ## Take in the files waiting in data/inbox: inspect each, hand what passed to ingestion, move it to done/, refused/ or held/ with a report; status 1 when something was stopped: make receive [INBOX=folder] [WATCH=2] / data/inbox で待っているファイルを取り込む: 1つずつ確認し、通ったものを取り込みに渡し、報告を付けて done/・refused/・held/ に移す。何かを止めたら状態 1: make receive [INBOX=フォルダー] [WATCH=2]
	uv run python -m riskcopilot.receiving $(if $(INBOX),--inbox $(INBOX),) $(if $(WATCH),--watch $(WATCH),)

dispute-agent: migrate ## Start the dispute agent at http://127.0.0.1:8010 (A2A: signed Agent Card and message/send; ADR 0039) / dispute のエージェントを http://127.0.0.1:8010 で起動する（A2A: 署名付きの Agent Card と message/send。ADR 0039）
	uv run uvicorn riskcopilot.agents.dispute_agent:create_app --factory --port 8010

inspect: ## Inspect a file, a folder or a zip somebody hands over, without running or storing anything; status 1 when something is stopped: make inspect F=path [OUT=report.json] / 渡されたファイル・フォルダー・zip を、何も実行せず保存もせずに調べる。何かを止めたら状態 1: make inspect F=path [OUT=report.json]
	uv run python -m riskcopilot.inspection $(F) $(if $(OUT),--out $(OUT),)

attack-pack: ## Hand a pack of hostile files (made at run time) to the system as an administrator, on a throwaway database, and write what happened to docs/evidence/attack-pack.json; status 1 when an attack got through: make attack-pack [SHOT=picture.jpg] / 敵意のあるファイル一式（実行時に作る）を、使い捨てのデータベースの上で、管理者としてシステムに渡し、起きたことを docs/evidence/attack-pack.json に書く。攻撃が通り抜けたら状態 1: make attack-pack [SHOT=picture.jpg]
	uv run python -m scripts.attack_pack_evidence $(if $(SHOT),--shot $(SHOT),)

seed-scan: ## Look through a folder of somebody else's code for security problems without running it: make seed-scan F=path [OUT=report.json] / 他人のコードのフォルダを、実行せずに調べる: make seed-scan F=パス [OUT=レポート.json]
	uv run python -m scripts.seed_scan $(F) $(if $(OUT),--out $(OUT),)

intake: migrate ## Read the evidence that merchant users submitted from the console, every 2 seconds (the API only stores the files) / 加盟店ユーザーがコンソールから出した証拠を、2秒ごとに読む（API は、ファイルを置くだけ）
	uv run python -m riskcopilot.ingestion.intake --watch 2

drills: migrate ## Inject three failures into the running local stack (broker killed, model provider cut off, vector database stopped) and record what happened / 動いているローカルの環境に3つの障害を起こし、結果を記録する
	uv run python -m scripts.failure_drills

load: migrate ## Load tests on this machine (about 17 minutes): the scoring path steady and in a burst, the copilot with 50 people; asks the real model 20 questions / この機械での負荷テスト（約 17 分）: 採点の経路（一定と急増）、コパイロット 50 人。本物のモデルに 20 問尋ねる
	uv run python -m scripts.load_test

drill-release: migrate ## The bad-release drill with two releases the pipeline built: make drill-release GOOD=<commit> BAD=<commit> / 悪いリリースの訓練。パイプラインが作った2つのリリースで行う: make drill-release GOOD=<commit> BAD=<commit>
	uv run python -m scripts.release_drill --good $(GOOD) --bad $(BAD)

traces: ## Start the trace viewer at http://127.0.0.1:6006; processes started with TRACE_ENDPOINT=http://127.0.0.1:6006/v1/traces send their spans there / トレースの画面を http://127.0.0.1:6006 で起動する。TRACE_ENDPOINT=http://127.0.0.1:6006/v1/traces を付けて起動したプロセスが、そこへスパンを送る
	docker compose --profile observability up -d phoenix --wait

demo-up: ## Start everything a demonstration needs (five containers, the API with the console, a worker, the intake, the dispute agent), check it and print the addresses to open / デモに要るものを全部起動する（コンテナ5つ、コンソールつきの API、worker、intake、dispute のエージェント）。確認して、開くアドレスを表示する
	uv run python -m scripts.demo up

demo-check: ## Ask every part whether it is ready for a demonstration; changes nothing / デモの準備ができているかを、すべての部品に尋ねる。何も変えない
	uv run python -m scripts.demo check

demo-down: ## Stop the API and the worker that demo-up started (the containers keep running; `make down` stops them) / demo-up が起動した API と worker を止める（コンテナは動いたまま。止めるのは `make down`）
	uv run python -m scripts.demo down

drift: migrate ## Check whether the fraud model is getting worse while it runs (precision from outcomes, recall from confirmed chargebacks, the spread of scores); fails when it is / 不正モデルが、動いているあいだに悪くなっていないかを調べる（outcome からの precision、確定したチャージバックからの recall、スコアの散らばり方）。悪化していれば失敗する
	uv run python -m riskcopilot.monitoring.drift --report-out docs/evidence/model-drift.json

monitor: migrate stream ## Start Prometheus (http://127.0.0.1:9090) and Grafana (http://127.0.0.1:3000, user admin, password GRAFANA_ADMIN_PASSWORD in .env) with the Risk and Operations dashboards / Prometheus（http://127.0.0.1:9090）と Grafana（http://127.0.0.1:3000。ユーザーは admin、パスワードは .env の GRAFANA_ADMIN_PASSWORD）を起動する。Risk と Operations のダッシュボードが入っている
	docker compose --profile monitoring up -d prometheus grafana --wait

dashboards: ## Write the Grafana dashboards (ops/grafana/dashboards) from scripts/build_dashboards.py; Grafana picks them up within 30 seconds / Grafana のダッシュボード（ops/grafana/dashboards）を scripts/build_dashboards.py から書き出す。Grafana は 30 秒以内に読み直す
	uv run python scripts/build_dashboards.py

up: ## Build and start the local stack, and wait until every service is healthy / ローカルの環境をビルドして起動し、全サービスが正常になるまで待つ
	docker compose up -d --build --wait

down: ## Stop the local stack (data is kept in the pgdata volume) / ローカルの環境を止める（データは pgdata ボリュームに残る）
	docker compose down

logs:
	docker compose logs -f --tail=100

rescore: migrate ## Score every stored transaction again (after the model or the rules changed) / 保存されている取引をすべて採点し直す（モデルやルールを変えたあと）
	uv run python -m riskcopilot.scoring.rescore

simulate-outcomes: migrate ## Close the oldest open cases as simulated analysts (decided from the synthetic labels), so that the dashboards have outcomes: make simulate-outcomes [TARGET=1500] / 開いているケースを古いものから、模擬のアナリストとして閉じる（合成データの正解ラベルで判断）。ダッシュボードが数える outcome を作る
	uv run python -m training.simulated_outcomes --target $(or $(TARGET),1500) --report-out docs/evidence/simulated-outcomes.json

train: migrate ## Train and evaluate the fraud model on the stored transactions; fails if recall is below the target / 保存されている取引で不正モデルを訓練して評価する。recall が目標を下回ると失敗する
	uv run python -m training.fraud_model

correlate: migrate ## Detect the fraud rings in the stored data / 保存されているデータから不正グループを検出する
	uv run python -m riskcopilot.correlation

evaluate-rings: migrate ## Compare the detected rings with the planted ones; fails if fewer than three are found / 検出したグループを仕込んだグループと比べる。3 つ未満なら失敗する
	uv run python -m training.ring_detection

vectors: ## Start only Qdrant (the vector database) and wait until it is healthy / Qdrant（ベクトル DB）だけを起動し、正常になるまで待つ
	docker compose up -d qdrant --wait

index: migrate vectors ## Bring the search indexes up to date; also the repair after a vector database outage (first full run: about 16 minutes) / 検索の索引を最新にする。ベクトル DB の障害のあとの修復も、これ（最初の全量は約 16 分）
	uv run python -m riskcopilot.retrieval index

evaluate-search: ## Ask the questions with known answers three ways (keyword, vector, hybrid); fails below the target / 答えの分かっている質問を3通り（キーワード、ベクトル、ハイブリッド）で尋ねる。目標を下回ると失敗する
	uv run python -m training.retrieval_quality
