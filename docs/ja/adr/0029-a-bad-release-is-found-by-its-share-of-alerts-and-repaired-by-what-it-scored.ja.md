# ADR 0029: 悪いリリースは、alert の割合で見つけ、前の manifest を起動してロールバックし、そのリリースが採点したものを計算し直して直す。どの score も、使ったルールの版を持つ

[English](../../adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md)

- 状態: Accepted（2026-12-15）。ADR 0012、ADR 0013、ADR 0021 を広げます。
- 要件: DRILL-01 〜 DRILL-06、NFR-21、CICD-08

## 背景

課題文は、訓練を 1 つ求めています: 悪いリリースが本番に届く（「false positive を 2 倍にする、不正のモデルかルールの更新」）。それを検知する。コード、モデル、ルールを、最後の良い版にロールバックする。影響を受けた取引とケースを特定して、処理し直す。復旧を検証する。短い postmortem を書く。ロールバックは、検証を含めて 15 分以内。

ADR 0021 で、リリースを、部品の manifest にしました。プロセスは、起動のときに、それと照らし合わせます。訓練を行うには、3 つのものが足りませんでした。

- **Score は、モデルの版を持っていましたが、ルールの版を持っていませんでした。** ルールだけを変えたリリースは、score に跡を残しません。だから、そのリリースの取引を見つけられませんでした。Manifest 自身の説明では、見つけられることになっていました。
- **動いているリリースを、その前のリリースと比べるものが、ありませんでした。**
- **採点し直すとは、最初の取引から、すべてを採点し直すことでした。**

そして、正直に答えるべき問いが 1 つありました: 誤った alert を 2 倍にするリリースが、precision を測る quality gate を、どうやって通り抜けるのか。

## 検討した選択肢

**悪いリリース。**
- ルールの数字の打ち間違い。試しました: その数字を固定している単体テストが失敗するので、functional gate が止めます。本番に届くリリースには、なりません。
- Alert のしきい値を下げる。ラベルつきのデータセットでの precision が動くので、quality gate が止めます（ADR 0021 の、gate のデモで示した）。
- 意図して行い、レビューも通ったルールの変更で、害が出るのは、ラベルつきのデータセットにない通信に対してだけ、というもの。これを選びました: 「同じ顧客が、同じ金額をもう一度」のルールを、10 分から 60 分に広げ、単体テストも合わせて変えます。ラベルつきのデータセットでは、recall と precision は、0.82 と 0.45 のままです。セールの日（良い顧客が、同じ値段の商品を、1 時間のうちに 2 回買う）では、2 回に 1 回の購入に alert が出ます: 800 件中 400 件。変える前は、0 件でした。

**検知。** 1 日あたりの固定の alert の予算。前のリリースとの比較。通信の一部だけを流す canary。比較に要るのは、リリースの名前を持った score だけです。また、これは、課題文自身の物差しです（「2 倍にする」）。

**直し方。** すべてを採点し直す（今ある `rescore`）。または、悪いリリースが採点したものだけを採点し直す。

**検証。** 件数が、また正しく見えること。または、対照（control）と等しいこと。

## 決定

- **どの score も、モデルの版の隣に、ルールの版を持って保存します**（migration 0016）。ルールの版は、manifest が持つのと同じ名前です。
- **健全性の検査が、最後に採点したリリースを、その前のリリースと比べます**（[releases.py](../../../src/riskcopilot/monitoring/releases.py)）: それぞれの、新しいほうから 2,000 個の score の中の、alert の割合。いちばん新しいリリースが 200 件以上を採点していて、その割合がもう一方の 2 倍以上なら、不健全とします。
- **ロールバックは、前のリリースを起動することです**: 前の commit のコードを、pipeline がその commit のために作った manifest と一緒に起動します。それが本当にそのリリースかどうかは、worker 自身の起動時の照らし合わせが答えます。訓練が本物の入口を動かせるように、worker のトピックを設定にしました。
- **直しは、悪いリリースが採点したものだけを、計算し直します**（`rescore --scored-by`、[rescore.py](../../../src/riskcopilot/scoring/rescore.py)）。その score と alert を取り除きます。保存されているすべての取引を、時刻の順に scorer に通し、score のないものにだけ、score を付けます。Alert が増えたり減ったりしたケースは、持っている alert から数え直します。Alert が 1 つも残らないケースは、人が作業していなければ、取り除きます。
- **復旧は、対照と照らし合わせて検証します**: 同じ通信を、良いリリースだけが採点した、2 つ目のデータベース。Score、alert、ケース、ring が、1 行ずつ等しくなければなりません。
- **訓練は、コマンドです**（[release_drill.py](../../../scripts/release_drill.py)）。2 つの commit を受け取り、pipeline がそれぞれのために作った manifest を取ってきて、すべてのステップを、時刻と一緒に記録します。
- **訓練が見つけた 2 つのことを、直しました**: Quality gate は、今は、良い購入だけのセールの日も採点します（alert が出てよいのは 5% まで）。そして、終了させられた worker は、consumer group を抜けます。

## 確かめたこと（2026-12-15）

- 悪いリリースは、3 つの gate をすべて通り、リリースとして作られました: [run 49445496469](https://github.com/za-i-se/fde-capstone/actions/runs/49445496469)（commit `786dc6f`、ブランチ `gate-demo/bad-release`）。良いリリース: [run 49445042817](https://github.com/za-i-se/fde-capstone/actions/runs/49445042817)（commit `a8fc0b0`）。
- その 2 つの manifest を使った訓練（[bad-release-drill.json](../../evidence/bad-release-drill.json)、[postmortem](../../postmortems/2026-12-15-rule-change-alerts-on-good-customers-on-a-sale-day.md)）:
  - 配備の 6.2 秒後に検知
  - その 0.4 秒後に、良いリリースがまた採点を始めた
  - 312 件の取引を、0.5 秒で計算し直した（alert を 112 件取り除き、34 件をもう一度出し、ケースを 39 個取り除いた）
  - Score 8,000 個、alert 1,380 件、ケース 700 個、ring 5 つが、対照と等しい
  - 不正に対する alert は、前も後も 587 件
  - 検知から検証まで 16.6 秒（上限は 900 秒）
- 悪いコードを、良い manifest で起動すると、起動を拒み、違いとしてルールを挙げました。
- テスト: どの score も、ルールの版を持つ。健全性の検査を、次の場合で試す: リリースが 1 つ、alert を 2 倍出すリリース、同じだけ出すリリース、score が少なすぎる場合。直しは、模擬の悪いリリースの前の score、alert、ケースを、ちょうどそのまま戻し、そのリリースだけが作ったケースを取り除く。ただし、担当者のいるケースは残す。SIGTERM で終わった worker は、きれいに終了し、次の worker が、本物のブローカーの上で、すぐに読み始める（[test_releases.py](../../../tests/monitoring/test_releases.py)、[test_cases.py](../../../tests/correlation/test_cases.py)、[test_transactions.py](../../../tests/ingestion/test_transactions.py)）。
- セールの日を quality gate に足したあとは、同じルールの変更が、そこで止まります: 広げたルールでは、セールの 800 件の購入のうち 400 件に alert が出ます（上限 5%）。Pipeline が止めました: [run 49449578168](https://github.com/za-i-se/fde-capstone/actions/runs/49449578168)（commit `7994f09`、ブランチ `gate-demo/bad-release-stopped`）。Quality gate は、セールの日で "400 of 800 alerted" として失敗しました。Quality gate のほかの 13 個のテストと、functional gate、security gate は通り、リリースは作られませんでした。この検査を足した commit は、通ってリリースされました: [run 49449405347](https://github.com/za-i-se/fde-capstone/actions/runs/49449405347)（`cd3ce72`）。

## トレードオフ

- **訓練が動かすのは、コンテナではなく、プロセスです。** 各リリースのコードは、フォルダーに置いた、その commit のファイルです。Pipeline の manifest と一緒に起動します。起動時の照らし合わせは、コンテナがするのと同じものです。イメージそのものは、pipeline が、作るときに確かめます。
- **16 秒は、取引 8,000 件での時間です。** 直しは、scorer が知っていたことを作り直すために、履歴の全体を流し直します。ここでは数秒ですが、1 日 2,500 万件では、長すぎます。その規模では、影響を受けた最初の取引の近くで保存した状態から、始める必要があります。これは作っていません。
- **健全性の検査に見えるのは、alert を多く出すリリースです。少なく出すリリースは、見えません。** 不正を見落とすリリースは、割合を下げます。この検査は、そのとき黙ったままです。
- **検査は、尋ねられたときに答えるもので、見張ってはいません。** 訓練は、1 秒ごとに尋ねます。定期的な実行と、通知は、postmortem の残りの課題です。
- **リリースを判定するのは、200 件の取引を採点したあとです。** セールの日なら数秒、静かな時間帯なら数分です。
- **Alert を取り除いても、そのせいで人がしたことは、元に戻りません。** そういうケースは残します。その上の操作は、人が取り消すために残ります。
- **シナリオは 1 つです。** マスクの後戻り（課題文のもう 1 つの例）は、訓練ではなく、security gate のデモ（ADR 0021）で扱っています。

## コードの場所

- [src/riskcopilot/db/migrations/0016_scores_say_which_rules.sql](../../../src/riskcopilot/db/migrations/0016_scores_say_which_rules.sql)。[src/riskcopilot/scoring/history.py](../../../src/riskcopilot/scoring/history.py): `save_score`、`running_rules`
- [src/riskcopilot/monitoring/releases.py](../../../src/riskcopilot/monitoring/releases.py): `alert_shares`、`health`
- [src/riskcopilot/scoring/rescore.py](../../../src/riskcopilot/scoring/rescore.py): `rescore_release`
- [src/riskcopilot/worker.py](../../../src/riskcopilot/worker.py): `stop_cleanly`、設定から取るトピック
- [scripts/release_drill.py](../../../scripts/release_drill.py)。[datagen/sale_day.py](../../../datagen/sale_day.py)
- [src/riskcopilot/release/gates.py](../../../src/riskcopilot/release/gates.py): `SALE_DAY_ALERTS_MAX`。[tests/quality/test_quality_gate.py](../../../tests/quality/test_quality_gate.py)
- [Makefile](../../../Makefile): `drill-release`
