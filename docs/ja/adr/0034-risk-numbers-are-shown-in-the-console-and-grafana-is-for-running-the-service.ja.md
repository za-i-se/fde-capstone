# ADR 0034: リスクの数字は、仕事をする人たちに、コンソールで見せる。Grafana は、サービスを動かす人のためのもの

[English](../../adr/0034-risk-numbers-are-shown-in-the-console-and-grafana-is-for-running-the-service.md)

- 状態: Accepted（2026-12-15）。ADR 0033 の Risk のダッシュボードの置き場所を変えます。数字と、その出どころ（ADR 0032）は、そのままです。
- 要件: OBS-03、DASH-01

## 背景

リスクの数字（alert の件数、false positive の割合、ケースの経過日数、dispute の勝率、期限が近いもの）は、Grafana のダッシュボードにしかありませんでした。それを必要とするのは、アナリスト、承認者、チームの責任者です。この人たちは、コンソールで仕事をしていて、Grafana のアカウントを持っていません。そして、誰が何を見てよいかは、コンソールの役割で決まります。

Grafana は、サービスを動かす人の道具です: API は動いているか、score はどれだけ待っているか、エラーは何件か。

## 検討した選択肢

- **数字を Grafana に置いたまま、チームに Grafana のアカウントを渡す。** ログインする場所が 2 つになり、誰が何を見てよいかの一覧も 2 つになります。
- **コンソールにも見せる。同じ view から数える。** こちらを採用しました。
- **コンソールに移して、Risk のダッシュボードを消す。** 期限切れの dispute と、リリースの健全性についての alert のルールは、同じ view を読みます。当番の人は、コンソールを開かなくても、ルールが何に対して発火したかを見られるべきです。

## 決定

- **コンソールに、Overview の画面があります。** 直近の 7 日、30 日、90 日について見せます: band ごと・理由ごとの 1 日の alert、false positive の割合とその裏の結果、経過日数ごとの open のケース、勝った dispute と負けた dispute、期限、そして今採点しているリリースの健全性。タイルは、ケースと dispute の待ち行列にリンクします。
- **数字は、スキーマ `metrics` の view から数えます。** Grafana のダッシュボードが読むのと、同じ view です。だから、1 つの数字には、定義が 1 つです。テストが、同じ日数について、コンソールの数え方と、ダッシュボード自身のクエリを動かして、比べます。「今」に左右されるものは、アプリの時計で数えます。
- **専用の権限は、ありません。** この画面は、人がすでに読んでよいものに従います: ケースを読める人には、alert とケースについての数字が見えます。Dispute も読める人には、dispute の数字も見えます。サポート担当者は、ケースを読めて、dispute は読めません。だから、dispute の部分のない画面が出ます。加盟店のユーザーは、どちらも読めないので、断られます。最初は、この画面だけのための権限を作りましたが、外しました: 保つべきルールが 1 つ増えるだけで、今あるルールが決めていないことを、何も決めていなかったからです。
- **Grafana の Risk のダッシュボードは、残します。** サービスを動かす人が、alert のルールの隣で見るためのものです。Operations のダッシュボードは、変えていません。
- **アプリの役割が、metrics の view を読めるようにします**（migration 0021）。その後ろの表は、すでに読めていました。
- **グラフのためのライブラリは、使いません。** 棒と列は、属性で描いた SVG です。このページは、インラインのスタイルを許さず、よそからは何も読み込みません。

## 確かめたこと（2026-12-15）

- Overview の数字は、表から直接数えた件数と等しい: 期間内の alert、結果ごとの閉じたケースとその alert、経過日数ごとの open のケース、決着した dispute、作業の待ち行列と同じ数え方での期限。
- コンソールの alert の件数と勝率は、同じ 30 日について、Grafana のパネル自身のクエリの結果と等しい。
- アナリストは、API から、すべての数字を受け取る。サポート担当者は、dispute の部分を除いて受け取る。加盟店のユーザーは 403 を受け取り、その拒否は監査の行になる。用意していない期間には、422 が返る。
- ブラウザーで、デモ用のアナリストとして: 30 日では、alert 12,158 件、false positive 14.5%。90 日では、12,515 件、14.9%。Grafana のダッシュボードの数字と同じです。

![コンソールの Overview](../../images/console-overview.jpg)

## トレードオフ

- **2 つの画面が、一部、同じ数字を見せます。** 両方の裏にある定義は 1 つですが、保つ配置は 2 つです。
- **期間は、固定です**（7 日、30 日、90 日）。自由な範囲は、選べません。
- **数字は、業務の全体のものです。** アナリストごとや、加盟店ごとではありません。
- **Compliance には、この画面が見えません。** その役割が読むのは監査ログで、ケースは読まないからです。

## コードの場所

- [src/riskcopilot/monitoring/overview.py](../../../src/riskcopilot/monitoring/overview.py): `risk_overview`
- [src/riskcopilot/api/routes.py](../../../src/riskcopilot/api/routes.py): `GET /risk-overview`。[roles.py](../../../src/riskcopilot/access/roles.py): `READ_CASES`、`READ_DISPUTES`
- [src/riskcopilot/console/static/js/overview.js](../../../src/riskcopilot/console/static/js/overview.js)。[console.css](../../../src/riskcopilot/console/static/console.css)
- [src/riskcopilot/db/migrations/0021_application_reads_the_metrics_views.sql](../../../src/riskcopilot/db/migrations/0021_application_reads_the_metrics_views.sql)
- [tests/monitoring/test_metrics.py](../../../tests/monitoring/test_metrics.py)、[tests/access/test_access.py](../../../tests/access/test_access.py)、[tests/api/test_api.py](../../../tests/api/test_api.py)
