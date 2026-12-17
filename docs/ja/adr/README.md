# ADR（設計の決定の記録）の日本語版

[English](../../adr/README.md)

正本は英語版です。日本語版は、提出物には入れません。

残りの 32 本は、まだ英語版だけです。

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
| [0005](0005-single-llm-gateway-module.ja.md) | LLM と embedding の呼び出しは、すべて 1 つの gateway のモジュールを通す |
| [0036](0036-staging-on-azure-container-apps-deployed-by-the-pipeline.ja.md) | Staging は Azure Container Apps の上で動く。そこにリリースを置くのは、pipeline だけ |
| [0043](0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.ja.md) | Staging で、イベントストリーム、worker、ダッシュボードを動かす。そこでは、渡されたファイルがストリームを通る |
