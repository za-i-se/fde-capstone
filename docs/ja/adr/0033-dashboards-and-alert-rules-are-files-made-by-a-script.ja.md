# ADR 0033: ダッシュボードと alert のルールは、ファイル。ダッシュボードは、スクリプトが作る。クエリは、すべてテストする

[English](../../adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)

- 状態: Accepted（2026-12-15）。ADR 0032（数字がどこから来るか）と ADR 0031（ケースの結果）の上に作ります。
- 要件: OBS-03、OBS-04、DASH-01

## 背景

課題文は、リスクの指標と、運用のダッシュボードを求めています。数字は、あります（ADR 0032）。残っていたのは、それをどう見せるか、そして、システムが変わっていくあいだ、見せているものをどうやって正しく保つかです。

クリックして作ったダッシュボードは、その道具自身のデータベースの中にあります。レビューされず、説明する対象のコードと一緒に版を持たず、列の名前が変わると、知らないうちに壊れます。

## 検討した選択肢

- **ブラウザーで作って、JSON を書き出す。** 1 回なら速いです。ファイルは長く、ほとんどが配置です。レビューで、意図した変更と、うっかりした変更を、誰も見分けられません。
- **JSON を手で書く。** 同じファイルを、もっと遅く作ることになります。
- **パネルごとに数行で説明を書き、JSON を生成する。** こちらを採用しました: パネルで大事なのは、その問いと、クエリです。
- **アナリストのコンソールの中に、自前のページを作る。** 新しい道具は要りません。ただし、Grafana が持っているものを作り直すことになります: 期間、更新、alert のルール。

## 決定

- **アプリの横に、Grafana 13.4 を置きます**（`make monitor`）。届くのは、この機械からだけです。Grafana が持つものは、すべて [ops/grafana](../../../ops/grafana) のファイルから来ます: 2 つのデータソース、ダッシュボード、alert のルール。ブラウザーでした変更は、残りません。
- **ダッシュボードは 2 枚で、[build_dashboards.py](../../../scripts/build_dashboards.py) が作ります。** パネルごとに、短い説明が 1 つあります。
  - **Risk**（17 パネル）: 日ごと・band ごと・理由ごとの alert。False positive の割合。リリースを並べた比較。経過日数ごとの open のケース。結果ごとの閉じたケース。Dispute の勝率。期限。Ring。すべて、スキーマ `metrics` の view から取ります。
  - **Operations**（21 パネル）: API は動いているか、worker は動いているか、待っているイベント、イベントから score の保存までの待ち時間、route ごとの API のリクエストとエラー（Prometheus）。モデルの呼び出し、トークンと費用、拒否、セキュリティのイベント、ingestion の実行（同じ view）。
- **色には、意味があります。** ただの件数は、落ち着いた 1 色です。赤と黄は、上限のある数字（期限切れの dispute、false positive の割合、score の待ち時間）と、どこでも同じ意味のもの（fraud、high の band、dead letter）に使います。
- **Alert のルールは 3 つ。** どれも、1 つの数字を上限と比べ、1 分ごとに評価します。
  1. 返答を送らないまま、返答の期限を過ぎた dispute がある。
  2. イベントから score の保存までの待ち時間の P95 が、2 分間、2 秒を超えている。
  3. いちばん新しいリリースが、前のリリースの 2 倍の割合で alert を出している。ADR 0029 のルールは、view にもなっています（`metrics.release_health`、migration 0020）。Grafana がデータベースに尋ねるだけで、計算を写さなくて済むようにするためです。
- **Grafana は、この機械の外を、何も呼びません**: 利用統計も、更新の確認も、プラグインのダウンロードも、gravatar も、公開のダッシュボードも、ありません。ログインしないと、誰も入れません。管理者のパスワードは、`.env` に生成されます。
- **テストが、正しさを保ちます。**
  - ダッシュボードのファイルは、スクリプトが書くものと、ちょうど同じでなければならない。
  - すべてのパネルのすべての SQL のクエリを、Grafana が読むときの役割で動かす。
  - すべての alert のルールのクエリが、その役割に対して数字を 1 つ返すか、存在する系列を名指ししている。
  - リリースの検査の view が、同じデータについて、Python の検査と同じ判定を出す。

## 確かめたこと（2026-12-15）

- Grafana は、2 つのデータソース、2 枚のダッシュボード、3 つのルールを、ファイルから読み込みました。
- 38 個のパネルすべてを、Grafana そのものを通して問い合わせました: エラーはありません。
- ブラウザーで、この確認のために作って、あとで消した閲覧者として: 2 枚のダッシュボードが描かれ、worker が 60,000 個のイベントを処理した様子が見えました（いちばん多いときで、1 秒に約 1,000 件を保存。60,000 件が待っていて、約 1 分でなくなった）。
- ルールは、評価されます: 期限のルールは発火します（アプリの時計で、40 件の dispute が期限切れ）。ほかの 2 つは、静かです。
- リリースの view のテストが、最初の版の誤りを見つけました（リリースが 1 つだけのときに、不健全と呼んでいた）。View を使う前に、直しました。

![Risk のダッシュボード](../../images/dashboard-risk.jpg)

![Operations のダッシュボード](../../images/dashboard-operations.jpg)

## トレードオフ

- **動かす道具が、1 つ増えます。** ライセンスは AGPL です。変更せずに、別のサービスとして使います。
- **ルールは、メッセージを送りません。** 連絡先を設定していません。ルールの状態は、Grafana の Alerting にあります。
- **Risk のダッシュボードは、60 日さかのぼります。** 11 月のデモのデータに届かせるためです。動いているデータなら、1 日か 1 週間が、自然な期間です。
- **スクリプトは、Grafana のファイルの形式に従います。** この形式は、メジャーバージョンのあいだで変わります。イメージは、版を固定してあります。

## コードの場所

- [scripts/build_dashboards.py](../../../scripts/build_dashboards.py)。[ops/grafana/dashboards](../../../ops/grafana/dashboards)（`risk.json`、`operations.json`）
- [ops/grafana/provisioning](../../../ops/grafana/provisioning): `datasources/datasources.yml`、`dashboards/dashboards.yml`、`alerting/rules.yml`
- [compose.yaml](../../../compose.yaml)（`grafana`、`prometheus`）、[Makefile](../../../Makefile)（`monitor`、`dashboards`）
- [src/riskcopilot/db/migrations/0020_release_health_view.sql](../../../src/riskcopilot/db/migrations/0020_release_health_view.sql)
- [tests/monitoring/test_metrics.py](../../../tests/monitoring/test_metrics.py)
