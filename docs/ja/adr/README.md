# ADR（設計の決定の記録）の日本語版

[English](../../adr/README.md)

正本は英語版です。日本語版は、提出物には入れません。

残りの 15 本は、まだ英語版だけです。

## まず読む 8 本

アーキテクチャと技術の選定を決めている 8 本です。

| ADR | 決定 |
|---|---|
| [0002](0002-modular-monolith-two-processes.ja.md) | コードベースは 1 つ、プロセスは 2 つ（scoring worker と API） |
| [0003](0003-postgresql-system-of-record.ja.md) | PostgreSQL を正本のデータベースにする。手元と staging ではコンテナ、本番では管理されたサービス |
| [0004](0004-redpanda-event-stream.ja.md) | イベントストリームは Redpanda（Kafka の API） |
| [0007](0007-keyed-hash-tokens-and-vault.ja.md) | トークンは鍵つきのハッシュ。vault（保管庫）に置くのは、マスクを解除する必要があるものだけ。カード番号は保存しない |
| [0012](0012-logistic-regression-with-rules-and-alert-threshold.ja.md) | risk score = ルール + JSON で持つ logistic regression。しきい値は、合意した alert の予算から決める |
| [0014](0014-hybrid-search-local-embeddings-vectors-without-text.ja.md) | ローカルの embedding のモデルを使う hybrid search。ベクトル DB には文章を置かない |
| [0015](0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.ja.md) | LLM の gateway は 1 つ。プロバイダーの SDK の上に作る。モデルは主張（claim）を書き、コードがそれを確かめて、手紙を書く |
| [0021](0021-release-manifest-three-gates-scanners-chosen-by-measurement.ja.md) | リリースは部品の一覧（manifest）。3 つの gate が並んで動き、すべて通ったときだけリリースを作る。スキャナーは、候補を実際に動かして選んだ |

## そのほか

| ADR | 決定 |
|---|---|
| [0001](0001-python-fastapi.ja.md) | 試作の全体を、Python 3.12、FastAPI、Pydantic で作る |
| [0005](0005-single-llm-gateway-module.ja.md) | LLM と embedding の呼び出しは、すべて 1 つの gateway のモジュールを通す |
| [0006](0006-docker-compose-local-stack.ja.md) | Docker Compose を、ローカルの環境と、障害のテストの単位にする |
| [0008](0008-presidio-for-names-rules-for-the-rest.ja.md) | 自由記述は、まずルールで保護する。名前は Microsoft Presidio が見つける。置き換えは自前で行う |
| [0009](0009-psycopg-sql-migrations-two-roles.ja.md) | psycopg 3 と、素の SQL の migration。データベースの役割は 2 つ。ingestion は冪等で、clear zone を通す |
| [0010](0010-stream-first-transactions-idempotent-worker.ja.md) | 取引は、先にストリームを通す。worker が、冪等に保存する |
| [0011](0011-reading-documents-pdf-tables-and-strict-ocr.ja.md) | 文書は、表を意識して読む。OCR の文章は、厳しく保護する。名前は、案件から取る |
| [0013](0013-cases-and-rings-through-conspicuous-links.ja.md) | 顧客 1 人につき、open のケースは 1 つ。不正グループ（ring）は、目立つつながりから見つける。family token が、よく似た値のつながりを残す |
| [0016](0016-access-checked-in-one-place-append-only-audit-log-gated-unmask.ja.md) | アクセスは 1 か所で検査し、役割は呼び出しのたびに読む。監査ログは、追記だけで、ハッシュの鎖つき。マスクの解除は、データベースの関門を通す |
| [0017](0017-privileged-actions-as-state-transitions-enforced-in-the-database.ja.md) | 特権のある操作は、状態の移り変わりで、そのルールはデータベースが強制する。実行は、冪等なシミュレーターを通す。取り消しは、それ自体が 1 つの操作 |
| [0018](0018-server-side-sessions-one-json-api-refund-analysis-by-code.ja.md) | セッションはサーバー側で持つ。JSON の API を 1 つ、「本人として」動く関数の前に置く。返金の急増の原因は、推測せずに、数える |
| [0019](0019-copilot-tools-inside-the-gateway-statements-checked-drafts-only.ja.md) | コパイロットは、LLM の gateway の中で、読み取り専用の tool を呼ぶ。その発言は、tool の結果と照らし合わせて確かめる。作れるのは下書きまでで、それ以上はできない |
| [0020](0020-console-as-a-static-page-built-from-text-only.ja.md) | コンソールは、ビルドの手順のない 1 つの静的なページで、文字だけから組み立てる。平文の値は、自分で画面から消える |
| [0022](0022-traces-through-one-module-with-an-allowlist-viewer-chosen-by-running-two.ja.md) | Trace は 1 つのモジュールで作り、一覧にある属性だけを外に出す。ビューアは、2 つの候補を同じ span で動かして選んだ |
| [0023](0023-failures-injected-into-the-real-services-a-breaker-in-front-of-the-model.ja.md) | 障害は、アプリの外で、本物のサービスに起こす。Gateway は、失敗し続けるモデルのプロバイダーを呼ぶのをやめる |
| [0024](0024-roles-follow-the-brief-one-analyst-role-compliance-apart-from-administration.ja.md) | 役割は、課題文が名指しする人に合わせる: アナリストの役割は 1 つ。Compliance は、管理者と分けておく |
| [0025](0025-the-full-card-number-is-refused-the-last-four-digits-are-given.ja.md) | カード番号の全桁を求められたら、コパイロットは断り、その要求を記録し、本人が見てよいカードの下 4 桁を伝える |
| [0026](0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.ja.md) | 加盟店のユーザーは、コンソールから証拠を出す。API は、ファイルを開かずに受け取り、別の intake がそれを読む |
| [0036](0036-staging-on-azure-container-apps-deployed-by-the-pipeline.ja.md) | Staging は Azure Container Apps の上で動く。そこにリリースを置くのは、pipeline だけ |
| [0043](0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.ja.md) | Staging で、イベントストリーム、worker、ダッシュボードを動かす。そこでは、渡されたファイルがストリームを通る |
