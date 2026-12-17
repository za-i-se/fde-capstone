# ADR 0035: モデルの drift は、3 つの信号から読む: ケースの結果、確定したチャージバック、score の広がり

[English](../../adr/0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md)

- 状態: Accepted（2026-12-15）。ADR 0031（ケースの結果）、ADR 0032（metrics の view）、ADR 0029（リリースの健全性）の上に作ります。
- 要件: DRF-01

## 背景

課題文は、「不正のモデルの drift の監視。Precision か recall が悪くなったら、alert を出す」を求めています。

Quality gate は、リリースの前に、ラベルつきのデータでモデルを判定します。運用の中には、ラベルがありません。リリースの健全性の検査（ADR 0029）は、2 つのリリースの alert の割合を比べます。捕まえるのは、すぐにおかしくなるリリースで、しかも、alert が増える方向だけです。何もリリースしていないのに、少しずつ悪くなっていくモデルは、見えません。見落とした不正も、見えません。

ケースを、結果を付けて閉じるようになる（ADR 0031）まで、precision を数える元が、ありませんでした。

## 検討した選択肢

- **Alert の割合を、前の期間と比べる。** リリースについては、すでにあります。モデルが誤っていてもいなくても、通信が動けば、動きます。
- **そのあとに起きたことから、precision と recall を数える。** こちらを採用しました: 課題文が名指ししているものです。そして、今は、両方を数えられます。
- **入力の分布だけを見る**（特徴量ごとの population stability index）。結果が要らず、いちばん早く知らせます。ただし、分かるのは「何かが変わった」ことで、「モデルが悪くなった」ことではありません。3 つ目の信号として、score について採り入れました。
- **毎週、サンプルに手でラベルを付ける。** いちばん正確で、いちばん高くつく物差しです。アナリストがケースを閉じることが、すでに行われている、その仕事です。

## 決定

- **結果から数える precision。** ある週に出た alert のうち、人がケースを閉じたものについて、fraud として閉じられた割合。判定済みの alert が 100 件以上ある週を数えます。次のどちらかのとき、「悪くなった」とします: そうした週の新しいほうから 2 つが、どちらも gate の下限（0.40）を下回る。または、どちらも、それより前の週の平均を 15 ポイント以上下回る。
- **確定したチャージバックから数える recall。** `fraud_unauthorised` の種類の dispute に負けたとき、不正が確定します: ネットワークが、カードの持ち主に同意したということです。Recall は、そうした取引のうち、alert が出ていたものの割合です。確定したものがある週の、新しいほうから 4 つについて、確定が 100 件以上あるときに数えます。Gate の下限（0.80）を下回ると、「悪くなった」とします。勝った dispute は除きます: 不正の主張が、通らなかったからです。
- **Score の広がり。** 各週の score を、等しい幅の 10 段階に分け、最初の 2 週間と、population stability index で比べます。0.25 を超えたら、入力が動いています。これは、結果を待たない信号です。
- **2 週続けて、かつ、最小の件数。** 件数の少ない週や、変わった週が 1 つあっても、警報が出ないようにするためです。
- **定義は 1 つ。** 週ごとの数字と、2 つの下限は、スキーマ `metrics` の view です（migration 0022）。コンソールの Overview、Grafana のダッシュボードとその alert のルール、検査 `make drift` が、それを読みます。テストが、view に書いた数字を、quality gate の数字と一致させています。
- **失敗する検査。** `python -m riskcopilot.monitoring.drift` は、モデルが悪くなっていると、1 で終わり、理由を 1 文で伝えます。定期的な実行が、再訓練のタスクを開けるようにするためです。

## 確かめたこと（2026-12-15）

- 開発用のデータで: 週ごとの precision は 74.8%、78.7%、92.3%、94.8%、94.9%、90.3%。Recall は、確定した不正 314 件について 81.5%。Stability index は、最大で 0.15。「悪くなっていない」です。
- 不正を主張したチャージバック 873 件のうち、負けたのは 346 件。そのうち 283 件で、alert が出ていました。すべての主張を数えると、67% になります。通らなかった主張は、モデルが見落とした不正ではないからです。
- 手で作った週での判定: 安定していれば、健全。0.90 のあとの 0.72 と 0.70 は、どちらも下限より上でも、「悪くなった」。低い週が 1 つだけなら、そうではない。判定済みの alert が 99 件の週は、数えない。3 つの信号は、どれか 1 つだけでもモデルを「悪くなった」とし、理由の中で名指しされる。
- テストのデータで: すべてのケースを閉じ、不正のチャージバックにすべて負けた状態では、view が、表にあるものを数える。すべてのケースを false alarm として閉じると、検査は、precision が下限を下回ったと報告する。
- Stability index は、同じ広がりなら 0、小さな変化なら 0.1 未満、大きな変化や、空になった段階があるときは 0.25 を超える。
- Grafana で: 新しい 2 つのパネルは、読み取りの役割を通して答える。4 つ目の alert のルールは評価され、静か。コンソールで: この部分は、週ごとの表と一緒に、"Holding" と表示する。

![コンソールでのモデルの品質](../../images/console-model-quality.jpg)

## トレードオフ

- **Precision の良さは、結果の良さで決まります。** デモのデータでは、結果は模擬のものです。アナリストが付けるなら、アナリストの誤りも入ります。
- **Precision は、閉じられたケースについて測ります。** ここでは、古いものから閉じています。Alert からの無作為の抽出ではありません。
- **Recall は、dispute の決着を待ちます。** 取引の数週間あとです。見えるのは、誰かが異議を申し立てた不正だけです。
- **Score の広がりは、すべての入力について、数字が 1 つです。** どの特徴量が動いたかは、示しません。
- **Grafana のルールが見るのは、2 つの下限です。** 前の週と比べた低下と、score の広がりは、検査とコンソールにあります。
- **この検査を、定期的に動かすものは、まだありません。**

## コードの場所

- [src/riskcopilot/monitoring/drift.py](../../../src/riskcopilot/monitoring/drift.py): `weekly_quality`、`score_shift`、`stability_index`、`judge`、`check`
- [src/riskcopilot/db/migrations/0022_model_quality_views.sql](../../../src/riskcopilot/db/migrations/0022_model_quality_views.sql): `metrics.model_quality_by_week`、`metrics.model_quality_floor`、`metrics.scores_by_week_and_step`
- [src/riskcopilot/monitoring/overview.py](../../../src/riskcopilot/monitoring/overview.py) と [overview.js](../../../src/riskcopilot/console/static/js/overview.js): コンソールの中の、この部分
- [scripts/build_dashboards.py](../../../scripts/build_dashboards.py) と [rules.yml](../../../ops/grafana/provisioning/alerting/rules.yml): パネルと、4 つ目のルール
- [tests/monitoring/test_drift.py](../../../tests/monitoring/test_drift.py)。[docs/evidence/model-drift.json](../../evidence/model-drift.json)
