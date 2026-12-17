# ADR 0009: psycopg 3 と、素の SQL の migration。データベースの役割は 2 つ。ingestion は冪等で、clear zone を通す

[English](../../adr/0009-psycopg-sql-migrations-two-roles.md)

- 状態: Accepted（2026-12-13）
- 要件: ING-03 〜 ING-11、SCH-01 〜 SCH-15、SEC-03、SEC-11、LEAK-03 〜 LEAK-05、NFR-16、NFR-17、NEG-06

## 背景

PostgreSQL が、正本のデータベースです（ADR 0003）。ステップ 3 には、次のものが要ります。

- Python から PostgreSQL と話す方法
- 表を作って、変える方法
- vault の置き場所（ADR 0007）
- 2 回動かしても重複せず、エラーやログの行を通して平文の値を漏らさない、ingestion の経路

値が 1 つ漏れると、セキュリティの項目は最大 2 点になります。

## 検討した選択肢

**アクセスと migration**

1. **SQLAlchemy と Alembic。** よくある選択です。モデルは Python で書き、migration は自動で作られ、downgrade もできます。ただし、1 週間のうちに覚える層が 1 つ増えます。しかも、ここで大事な部分（一意制約、`ON CONFLICT`、権限、別のスキーマ、あとで使う行レベルのセキュリティと全文検索）は、どのみち SQL で書きます。
2. **psycopg 3 と、番号つきの SQL ファイル、小さな実行のスクリプト。** ルールを強制する SQL が、そのままリポジトリの中の SQL になります。

**データベースの役割**

1. すべてを 1 つの役割で行う。単純です。ただし、どのプロセスも、また攻撃者がプロセスを通して動かせたどのクエリも、vault を読めます。
2. 役割を 2 つにする: migration と ingestion のための持ち主の役割と、worker と API のためのアプリ用の役割。アプリ用の役割には、vault のスキーマへの権限がありません。

## 決定

- **psycopg 3 と、素の SQL。** Migration は `db/migrations/` のファイルで、順番に当てます。1 つの migration は、`schema_migrations` への記録と一緒に、1 つのトランザクションで当てます。当てたあとは、決して書き換えません。Downgrade はありません。データベースを空にして（`make db-reset`。ローカルと CI 以外では断る）、生成したデータセットを取り込み直します。
- **役割は 2 つ。** 持ち主の役割は、表を作り、ingestion を動かします。Ingestion は、平文のデータを見る、ただ 1 つのプロセスです。アプリ用の役割は、保護された表を読むことと、取引を挿入することができます。`vault` のスキーマには、何の権限もありません。だから、アプリのコードが何をしても、データベースが `SELECT * FROM vault.entries` を断ります。テストが、この役割で接続して、断られることを確かめます。
- **スキーマには、平文のカード番号、CVV、有効期限のための列がありません。** 共通のモデルも同じです。機密の項目の型は `Token` で、トークンの形をしていないものを断ります。
- **主キーによる冪等性。** どの表の主キーも、ソース自身の識別子です。書き込みは、すべて `INSERT ... ON CONFLICT DO NOTHING` です。同じファイルをもう一度流しても、行は増えません。ネットワークが新しい状態で送り直した dispute は、その行を更新します（ポリシー POL-002）。
- **ファイル 1 つにつき、トランザクション 1 つ。** 失敗したレコードは、`rejected_records` に書き留めます（位置と、エラーの種類。中身は決して書かない）。ファイルの処理は続きます。保護の決まりがない項目や、パースできないファイルは、そのファイルを止めます。そのファイルのものは、何も残しません。ファイルごとに、ハッシュと件数を持つ 1 行を `ingestion_runs` に残します。
- **Clear zone（平文を扱う区画）。** レコードのパース、保護、変換は、`in_clear_zone` の中で動きます。そこで出た例外は、すべて `IngestionError` に置き換えます。`IngestionError` が持つのは、エラーの種類、ソース、位置です。元の例外は捨てます。つなげて残すこともしません。レコードを扱っているあいだ、その機密の値を、ログの安全装置に登録します。安全装置は、どのログの行でも、その値を消します。だから、名前は、言語モデルなしで隠れます。
- **`src/` では、`print` を禁じています**（linter の ruff T20）。アプリのコードは、`logging` を通して報告します。`logging` は、安全装置を通ります。
- Vault の項目とマスクは、それが属するレコードと同じトランザクションで書きます。

## トレードオフ

- **ORM はありません。** クエリは手で書きます。モデルと表の対応は、項目の名前と列の名前を合わせることで決まります。列の名前を変えたら、両方で変える必要があります。すべてのモデルを保存するテストが、食い違いを見つけます。
- **Migration を実行するのは、自前のコードです**（約 40 行）。Downgrade も、書き換えられたファイルの検査もありません。本番では、Alembic か Flyway を使います。このことは、リリースノートに書いてあります。
- **管理するパスワードが 1 つ増えます**（アプリ用の役割）。ローカルでは、`make setup` が作ります。
- **持ち主の役割が、ingestion の役割も兼ねています。** 本番では、ingestion に専用の役割を持たせます。挿入はできても、表は変えられない役割です。
- **断ったレコードは、設計として、保存しません。** 元のファイルはそのまま残り、それがただ 1 つの控えです。直したあとの取り込み直しは、ファイルをもう一度流すことです。書き込みが冪等なので、安全です。
- **CVV を取り除いたイベントは、1 件ずつではなく、ファイルごとに数えます**（取引のファイルで 16,279 件）。文章の中で見つけたシークレットとカード番号は、1 件ずつ、セキュリティのイベントとして残します。イベントが名指しするのはレコードで、値ではありません。
- レコードの値をログで隠す処理は、大文字と小文字を区別せず、単語の全体で一致させます。とても短い値（3 文字未満）は隠しません。ライブラリが形を変えて（符号化して、途中で切って）ログに出した値には、一致しません。

## コードの場所

- [src/riskcopilot/db/migrate.py](../../../src/riskcopilot/db/migrate.py): migration の実行と、アプリ用の役割
- [src/riskcopilot/db/migrations/0001_core_tables.sql](../../../src/riskcopilot/db/migrations/0001_core_tables.sql): 平文のカード番号の列がない表
- [src/riskcopilot/db/migrations/0003_application_role.sql](../../../src/riskcopilot/db/migrations/0003_application_role.sql): アプリ用の役割にできること（vault には何もできない）
- [src/riskcopilot/db/repository.py](../../../src/riskcopilot/db/repository.py): `store`: 主キーによる、冪等な書き込み
- [src/riskcopilot/ingestion/clear_zone.py](../../../src/riskcopilot/ingestion/clear_zone.py): `in_clear_zone`: 例外を置き換え、値をログから隠す
- [src/riskcopilot/ingestion/runner.py](../../../src/riskcopilot/ingestion/runner.py): `ingest_source`: ファイルごとに、トランザクション 1 つと、監査の行 1 つ
- [src/riskcopilot/log_safety.py](../../../src/riskcopilot/log_safety.py): ログの伏せ字と、扱っているレコードの値を隠す処理
- [tests/db/test_database.py](../../../tests/db/test_database.py): アプリ用の役割は、vault に触れない。重複しても、行は 1 つ
- [tests/ingestion/test_ingestion.py](../../../tests/ingestion/test_ingestion.py): 件数、取り込み直し、断ったレコード、わざと起こした漏えい
