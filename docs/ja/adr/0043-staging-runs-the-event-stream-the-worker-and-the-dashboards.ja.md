# ADR 0043: Staging で、イベントストリーム、worker、ダッシュボードを動かす。そこでは、渡されたファイルがストリームを通る

[English](../../adr/0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.md)

- 状態: Accepted（2026-12-16）。ADR 0036 の 2 つのトレードオフ（staging にストリームがない、ダッシュボードがない）と、ADR 0040 が挙げた「intake の中で採点する理由」を変えます。
- 要件: DEP-02、DEP-04、OBS-03、OBS-04

## 背景

Staging にあったのは、コンソールとデータの置き場所でした。アーキテクチャの中心にある道（ファイル → イベントストリーム → scoring worker → alert）と、2 枚のダッシュボードは、1 台の機械の上でしか動いていませんでした。だから、ほかの人は、それが動くところを見られませんでした。渡されたファイルは、intake の中で採点していました。staging にブローカーがなかったからです。

## 検討した選択肢

| 選択肢 | 判定 |
|---|---|
| Staging は今のままにして、ストリームとダッシュボードはノート PC で見せる | ほかの人が開けるものが、システムの半分のままになる |
| 管理されたストリームと、管理されたダッシュボード（Azure Event Hubs、Azure Managed Grafana） | ここで作ってテストしたものとは、別の製品になる。無料の契約は、管理されたサービスのいくつかを断る |
| **ノート PC と同じ 3 つのイメージを、コンテナアプリとして動かす** | **採用**: Redpanda、Prometheus、Grafana の版が同じで、ダッシュボードのファイルも同じ |

Intake については、「いつもストリームを通す」か、「設定で切り替える」かを比べました。設定にしました。ストリームのないノート PC と、テストが、動き続ける必要があるからです。設定は、元に戻す手段でもあります。

## 決定

- **Redpanda を、コンテナアプリとして動かします。** ブローカーは 1 台で、環境の中からしか届きません。
- **Worker を、コンテナアプリとして動かします。** 使うのは、リリースのイメージです。渡すのは、アプリ用の役割のパスワードだけです。保護の鍵も、モデルの鍵も渡しません。Pipeline は、API と同じく、リリースのたびに新しいイメージを worker に渡します。
- **Grafana と、その隣の Prometheus を、1 つのコンテナアプリで動かします。** 新しく足すもののうち、外から届くアドレスを持つのは Grafana だけです: HTTPS で、ログインが要り、管理者のパスワードは Key Vault にあります。Prometheus は、アプリ自身のアドレスでだけ待ち受けます。Grafana は、metrics の view だけが見える役割で、データベースを読みます。
- **ダッシュボードは、ノート PC と同じファイルです。** 読み取り専用のファイル共有に置きます。違うのは 1 行だけです（Prometheus の場所）。Grafana の画面で、手で設定するものはありません。
- **API、worker、ブローカーは、自分の数字を、環境の中にだけ開けます。**
- **Staging では、intake が、渡された取引をストリームに出します**（`SOURCE_FILES_TO_STREAM`）。採点するのは worker です。ファイルの行には、ブローカーが確認したイベントの数を書きます。この設定がなければ、intake は、前と同じく、その場で採点します。
- **ブローカーが答えないときに失敗するのは、そのファイルで、intake ではありません。** 確認されなかったものを、「出した」と報告することはありません。そのファイルは、もう一度渡せます。
- **何も来ないあいだ、worker は 30 秒ごとに、データベースにひとこと尋ねます**（最初の実行で見つけたもの。下を参照）。

## 確かめたこと（2026-12-16）

- Redpanda、worker、Grafana と Prometheus が動いています。Worker は、リリース `acb6b81` として起動し、保存済みの 60,000 件の取引から履歴を作り直しました。
- Prometheus は、3 つの収集先（API、worker、ブローカー）を、すべてエラーなしで読みます。
- Grafana は、2 つのデータソースと 2 枚のダッシュボードを、ファイルから読み込みました。Alert のルールは、データベースへの問い合わせに成功しています。
- 外からは: Grafana のヘルスチェックは答えます。Grafana の API は、ログインなしでは 401 を返します。平文の HTTP は、HTTPS に転送されます。API の metrics のポートは、答えません。
- API は、今も、pipeline が配備したリリースを名乗ります。
- コンソールから、6 件の支払い（card testing）のファイルを渡しました: 6 つのイベントが出され、worker が 6 件の取引を採点し、alert が 5 件出ました。Operations のダッシュボードには、6 つのイベントが待っている様子と、保存された様子が出ました。

## 最初の実行で見つけて、直したこと

6 つのイベントが保存されたのは、出してから 35〜60 秒後でした。1 秒以内ではありませんでした。

- **起きたこと。** Worker は、最初のイベントを 14 分待っていました。そのあいだに、環境のネットワークが、worker のデータベースの接続を切りました。その接続の上を、何も流れていなかったからです。最初のイベントは、切れた接続に当たり（`server closed the connection unexpectedly`）、worker は終了しました。10 秒後に起動し直されましたが、ブローカーは、いなくなった worker のために、パーティションをさらに 45 秒取っておきました（悪いリリースの訓練で測った待ち時間と同じ）。
- **何も失っていません。** Offset を確定するのは、その取引を保存したあとだけです。だから、新しい worker が 6 つのイベントを読み直して、採点しました。
- **2 回見ました。** 2 回目は、ログを開いたまま見ました: 同じエラーで、やはり 14 分の無通信のあとでした。API、intake、dispute の agent には、このエラーは出ていません。どれも、黙った接続の上で待つことがないからです。
- **直し。** 何も届かないあいだ、worker は 30 秒ごとに、データベースに `SELECT 1` を尋ねます。接続の上を何かが流れます。そして、切れている接続は、イベントが待っていないうちに見つかります。これは、1 台の機械の上では起きません。だから、どのテストも見つけていませんでした。
- **直したあと（2026-12-17）。** ファイルを 2 つ渡しました。1 つ目は worker が 6 分半待ったあと、2 つ目は 21 分待ったあとです（失敗した 2 回の 14 分より長い）。どちらも、6 つのイベントが、出してから平均 2 秒以内に保存されました（1.5 秒と 1.9 秒）。Worker は、一度も再起動していません。

## トレードオフ

- **ブローカーのディスクの寿命は、コンテナと同じです。** 一緒に失うのは、まだ誰も読んでいないイベントです。保存済みの取引は、決して失いません。イベントを失ったファイルは、もう一度渡せます。
- **Prometheus が集めたものは、アプリの再起動で失います**（ふだんは 2 日ぶんを持つ）。Risk のダッシュボードはデータベースを読むので、何も失いません。
- **Grafana の管理者のアカウントは 1 つです。** 持ち主が渡します。見る人ごとのアカウントには、identity provider が要ります。
- **Staging では、ファイルの行に出るのは、出したイベントの数で、出た alert の数ではありません。** Alert は、数秒後に、worker から出ます。
- **無料のクレジットで、1 日あたり約 6 ドル増えます**（アプリが 3 つ増える: 2.25 コア、4.5 GB）。
- **ブローカーは、既定で、作った会社に利用状況を報告します。** これは、ノート PC と同じく、止めていません。

## コードの場所

- [ops/azure/stream.py](../../../ops/azure/stream.py): `broker`、`worker`、`intake`、`worker_settings`、`with_port`
- [ops/azure/monitoring.py](../../../ops/azure/monitoring.py): `setup`、`files`、`with_prometheus`、`with_numbers`、`staging_datasources`
- [ops/prometheus/prometheus.staging.yml](../../../ops/prometheus/prometheus.staging.yml)。ダッシュボードと、その provisioning は [ops/grafana](../../../ops/grafana)
- [src/riskcopilot/receiving/console.py](../../../src/riskcopilot/receiving/console.py): `take_in_source_files`（`stream`）、`Counted`。[src/riskcopilot/ingestion/intake.py](../../../src/riskcopilot/ingestion/intake.py): `main`。[src/riskcopilot/config.py](../../../src/riskcopilot/config.py): `source_files_to_stream`
- [src/riskcopilot/console/static/js/sources.js](../../../src/riskcopilot/console/static/js/sources.js): `afterOf`
- [src/riskcopilot/worker.py](../../../src/riskcopilot/worker.py): `run`（`ping_every`）、`PING_EVERY`。[tests/scoring/test_worker_idle.py](../../../tests/scoring/test_worker_idle.py)
- [tests/test_azure_scripts.py](../../../tests/test_azure_scripts.py)、[tests/access/test_source_files.py](../../../tests/access/test_source_files.py)
