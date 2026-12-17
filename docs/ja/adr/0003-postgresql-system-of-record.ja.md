# ADR 0003: PostgreSQL を正本のデータベースにする。手元と staging ではコンテナ、本番では管理されたサービス

[English](../../adr/0003-postgresql-system-of-record.md)

- 状態: Accepted（2026-12-12）。Azure での動かし方は、2026-12-15 に変えました。最初にここで決めた管理されたサービスは、契約の都合で作れなかったので、staging では PostgreSQL をコンテナで動かしています（[ADR 0036](0036-staging-on-azure-container-apps-deployed-by-the-pipeline.ja.md)）。
- 要件: NFR-16、NFR-17、NFR-18、API-02、RES-04、NEG-02、NFR-11、NFR-15

## 背景

2 つのプロセスが、同時に書き込みます。同じイベントが 2 回届いても、ケースが 2 つできたり、返金が 2 回出たりしてはいけません。監査ログは、記録する対象の操作と食い違ってはいけません。ベクトル DB が止まっても、キーワード検索は動き続ける必要があります。

## 検討した選択肢

1. **PostgreSQL。** 同時の書き込み、一意制約とトランザクション（冪等性）、組み込みの全文検索（キーワード検索への切り替え）、行レベルのセキュリティ（加盟店をまたぐアクセスに対する 2 つ目の壁）。
2. **SQLite。** サーバーが要りません。ただし、書き込めるのは同時に 1 つだけです。負荷テストと、2 つのプロセスでの利用に弱いです。
3. **MongoDB。** 文書の形は柔軟です。ただし、複数の文書にまたがるトランザクションや、コレクションをまたぐ冪等性の一意制約は、監査の記録として考えるのが難しくなります。

## 決定

PostgreSQL にします。スキーマの変更は、リポジトリの中の migration のファイルで行います。動かす場所は、次のとおりです。

| 場所 | 動かし方 | 理由 |
|---|---|---|
| 1 台の機械と、pipeline | 公式のイメージ。Docker Compose と、サービスコンテナで動かす | 費用がかからず、どこでも同じ版になる |
| Azure の staging | 同じイメージを、ほかのコンテナからしか届かないコンテナアプリとして動かす | 最初の選択は管理されたサービス（Azure Database for PostgreSQL）だったが、無料の試用の契約では、試したリージョンで断られた（ADR 0036） |
| 本番（設計） | 管理された PostgreSQL。別のゾーンに待機系、2 つのリージョンにバックアップ | [production-design.md](../../more/production-design.md) |

アプリは、3 つの場所で同じです。変わるのは、データベースの場所を表す設定（`POSTGRES_HOST`、`POSTGRES_PORT`、`POSTGRES_DB`）と、パスワードだけです。

## トレードオフ

- 手元ではコンテナが 1 つ増え、SQLite より起動が重くなります。
- **staging のデータベースはコンテナで、ディスクの寿命はコンテナと同じです。** 再起動すると、最後のバックアップの時点に、自分で約 10 秒で戻ります（計測済み）。そのバックアップよりあとに書かれたものは失われます。誰も操作していないのに、これが 1 回起きました（2026-12-16。プラットフォームがコンテナを入れ替えた）。契約が許すなら、管理されたデータベースが答えです。
- **プラットフォームの機能としてのバックアップと、保存時の暗号化（NFR-11）は、本番向けに設計しただけで、作ってはいません。** staging には、専用のバックアップのジョブと、人手の要らない復元があります（ADR 0036）。

## コードの場所

- [compose.yaml](../../../compose.yaml): `postgres` のサービス
- [src/riskcopilot/db/connection.py](../../../src/riskcopilot/db/connection.py): 2 つの役割の接続の文字列
- [src/riskcopilot/db/migrations](../../../src/riskcopilot/db/migrations): 番号つきの SQL ファイルとしてのスキーマ
- [.github/workflows/ci.yml](../../../.github/workflows/ci.yml): CI では、PostgreSQL をサービスコンテナとして動かす
- [ops/azure/provision.sh](../../../ops/azure/provision.sh): `stores`。staging で、PostgreSQL をコンテナアプリとして動かす。[ops/azure/backup.py](../../../ops/azure/backup.py): そのバックアップと復元
- [tests/db/test_database.py](../../../tests/db/test_database.py): 本物の PostgreSQL に対するテスト
