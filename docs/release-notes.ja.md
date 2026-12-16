# リリースノート

[English](release-notes.md) の日本語版です。用語は課題文の英語のまま書きます。

この release に入っているもの、その 1 つ 1 つの確かめ方、分かっている不具合と足りないもの、テストの証拠のまとめを書きます。セットアップと動かし方は [README](../README.md) にあります。

## この release

Release は、commit だけでは決まりません。システムの振る舞いを決めるものすべての一覧（manifest）で、どのプロセスも、起動のときに自分をその一覧と照らし合わせます（[ADR 0021](adr/0021-release-manifest-three-gates-scanners-chosen-by-measurement.md)）。`uv run python -m riskcopilot.release show` で表示できます。この release では、次のとおりです。

| 部品 | 版 |
|---|---|
| アプリケーション | 0.1.0 |
| Fraud のモデル | `lr-20261126-40f5eb37`。alert のしきい値は 0.15（review）と 0.90（high） |
| ルール | `rules-064a0cdd`（4 つのルール） |
| データベース | migration は `0022_model_quality_views.sql` まで |
| プロンプト | dispute の反論文 `representment-claims-1`、copilot `copilot-3` |
| 承認の上限 | `approval-limits-1` |
| 言語モデル | `gpt-6-luna`。gateway 経由 |
| Embedding のモデル | `BAAI/bge-small-en-v1.5`。手元で動かす |

Pipeline は、functional・security・quality の 3 つの gate がすべて通ったあとにだけ、commit の manifest を作り、イメージと一緒に、その実行の成果物として保存します。

## 入っているもの

- 6 種類のデータの **ingestion**。機密の値は、入口ですべて保護する。
- ルールとモデルによる **fraud の scoring**、**case**（顧客ごとに 1 つ）、**fraud ring**。
- **Dispute**: 期限、evidence がそろっているかの判定、主張ごとに出典を挙げた反論文の下書き。
- **加盟店ユーザーが、自分の加盟店の dispute に evidence をアップロードする。**
- ポリシー、evidence、苦情に対する **hybrid search**。
- 読み取り専用の tool を通して記録から答える **copilot**。下書きを用意できる。それ以上はできない。
- **7 つの役割**、1 つの権限の検査、気づかれずには書き換えられない audit log、記録が残る関門を通した値 1 つの unmask。
- **Privileged action**（payout hold、返金、加盟店の停止）。提案し、1 人か 2 人が承認し、1 回だけ実行し、取り消せる。すべて、データベースが強制する。
- **アナリストの console。**
- 3 つの gate を持つ **pipeline** と、release の manifest。
- ingestion から copilot までの **trace**。
- **何度でも流せる訓練とテスト**: 障害の訓練、load test、悪い release の訓練。

それぞれが本番で何を必要とするかは [scope.md](scope.ja.md) にあります。

## 機能ごとの確かめ方

コマンドはすべて、README のセットアップのあと、リポジトリのフォルダで実行します。「証拠」は、最後に実行したときの結果で、リポジトリに入っています。

| 機能 | 確かめ方 | 見えるはずのもの | 証拠 |
|---|---|---|---|
| 全部を手早く | `make test` | lint が通り、738 件のテストが通る（約 9 分） | 最新の pipeline の実行の 3 つの gate |
| テストを、gate ごとの報告として | `make test-report` | gate ごと・テストのファイルごとの件数。失敗なし、飛ばしたものなし | [test-report.md](evidence/test-report.md) |
| 要件の対応表が、課題文と一致する | `make check-reqs` | `RESULT: PASS` | [requirements.md](requirements.ja.md) |
| Ingestion。2 回めは何も増えない | `make data-small`、`make ingest` を 2 回 | manifest の件数。2 回めの実行では、何も増えない | [evidence-ingestion-check.json](evidence/evidence-ingestion-check.json) |
| Ingestion より先に、平文の値がない | `uv run pytest -m security` | 261 件のテストが通る。すべての出口の leak test を含む | [search-index-leak-check.json](evidence/search-index-leak-check.json)、[text-protection-leak-rate.json](evidence/text-protection-leak-rate.json) |
| Scoring と alert | `make worker`、次に `make train` | 決めた alert の件数での recall と precision。0.80 を下回ると失敗する | [scoring-evaluation.json](evidence/scoring-evaluation.json) |
| Fraud ring | `make correlate`、`make evaluate-rings` | 仕込んだ 5 つのうち 3 つ以上。作り話は 0 | [ring-detection.json](evidence/ring-detection.json) |
| 検索 | `make index`、`make evaluate-search` | 正しいポリシーが上位 3 件に入る | [retrieval-quality.json](evidence/retrieval-quality.json) |
| Dispute の反論文 | console で、evidence がそろった dispute を開き、下書きを頼む | どの文も出典を挙げている反論文。evidence が足りない dispute には反論文を作らず、足りないものを言う | [draft-evaluation.json](evidence/draft-evaluation.json)、[draft-example-CB-77812.txt](evidence/draft-example-CB-77812.txt) |
| Copilot の質問例 | console のチャットで、アナリストとして尋ねる。または `uv run python -m training.copilot_evaluation`（モデルを呼ぶ） | 課題文の 6 つの答え。カード番号の質問は拒否し、下 4 桁を返す | [copilot-sample-questions.json](evidence/copilot-sample-questions.json) |
| 権限の制御 | 見本の利用者それぞれでログインする（`make console`）。または `uv run python -m scripts.access_negative_tests` | どの役割も、自分のキューだけが見える。してはならないことは拒否され、audit の画面に出る | [access-control-negative-tests.json](evidence/access-control-negative-tests.json)、[console-browser-check.md](evidence/console-browser-check.md) |
| Privileged action | アナリストとして payout hold を提案し、承認者として承認し、実行する | 提案した本人は承認できない。金額が大きいと 2 人が要る。2 回めの「実行」は何もしない | [privileged-actions.json](evidence/privileged-actions.json) |
| Evidence のアップロード | 加盟店ユーザーとして、自分の dispute を開き、PDF を提出する。`make intake` | ファイルが「受け取った」と表示され、次に「追加した」になる。ほかの加盟店の dispute は「見つからない」と答える | [console-browser-check.md](evidence/console-browser-check.md) |
| Pipeline の gate | 証拠に挙げた実行 | gate ごとに、止められた実行が 1 回。そのあと修正と、通った実行 | [pipeline-runs.md](evidence/pipeline-runs.md) |
| プロセスが、名乗っている release そのものである | `uv run python -m riskcopilot.release verify <manifest>` | `MATCH`。違っていれば、その違い | [ADR 0021](adr/0021-release-manifest-three-gates-scanners-chosen-by-measurement.md) |
| Trace | `make traces`。そのあと、`TRACE_ENDPOINT` を付けて ingestion と worker を動かす | ファイルから score までの 1 本の trace。どの span にも、機密の値はない | [tracing.json](evidence/tracing.json) |
| 障害と回復 | `make drills` | ブローカーを kill、provider を切断、ベクトルの置き場所を停止。それぞれで何が起き、どう回復したか | [failure-drills.json](evidence/failure-drills.json) |
| 負荷 | `make load`（約 17 分。本物のモデルに 20 問尋ねる） | 処理量、P50、P95、P99、エラー。2 つの詰まりの、直す前と後 | [load-test.md](load-test.md)、[load-test.json](evidence/load-test.json) |
| 悪い release | `make drill-release GOOD=a8fc0b0 BAD=786dc6f` | 検知、rollback、修復。データベースが対照と等しい | [bad-release-drill.json](evidence/bad-release-drill.json)、[postmortem](postmortems/2026-12-15-rule-change-alerts-on-good-customers-on-a-sale-day.md) |

## 代役にしたもの、模擬にしたもの、減らしたもの（宣言）

| 何を | ここではどうしているか |
|---|---|
| カードネットワークと銀行 | チャージバックのファイルをフォルダから読む。回答は送らない |
| Payout、返金、加盟店のシステム | simulator が、行われたはずのことを、action をキーにして記録する。お金は動かない |
| 通知 | 送らない |
| 仕込まれた脆弱性 | 審査側の seed pack を待っている。scan、手順書、報告のひな形は用意してある |
| Reason code と、それぞれに要る evidence | 小さな、模した一式。ネットワークの表ではない |
| Alert の件数 | 私たちが 1 日 400 件と決めた（要件の対応表の仮定 A-01） |
| Evidence のファイルとポリシーの文面 | データセットを作る仕組みを開発するときに、言語モデルで書いた。データセットを作るときには、モデルを呼ばない |
| データセット | 93,220 件。課題文の求めどおり。カード番号は合成のテスト用の番号。PaySim にはカード・端末・加盟店の項目がないので、それらは合成 |
| Load test の 50 人 | 同じ試験で本物のモデルがかかった時間だけ待つ、代役のモデル |

## 分かっている問題

顧客が困る順に並べています。理由と計画つきの全体の一覧は [exceptions.md](exceptions.ja.md)、リスクは [risks.md](risks.ja.md) にあります。

1. **Copilot の 8 秒は、小さい標本で確かめただけ。** 本物のモデルの 20 回答の 1 回で P95 5.3 秒（明らかな道具をモデルより先に実行する前は 9.6 秒と 11.5 秒）。先に実行する仕組みが見分けられない質問は、今も 2〜3 往復かかる。
2. **Scoring の worker 1 つが限界になる**: 1 秒 約 1,000 件。データベースの返事を 1 文ずつ待つため。
3. **Alert rule は、メッセージを送らない。** 4 つの rule を 1 分ごとに評価し、Grafana に出す。通知先は設定していない。
4. **Staging にあるのは console で、pipeline の全体ではない。** Console つきの API、データベース、検索の置き場所は配備してある。Scoring の worker とイベントストリーム、dashboard は、1 台の機械で動く。Staging のデータベースはコンテナで動く。再起動のあとは、最後のバックアップを自分で読み込む（計測で約 10 秒）。そのバックアップよりあとに書かれたものは失われる。
5. **鍵が手元のファイルにある。** トークンの鍵があれば、カードのトークンを開けられる。本番には、鍵のサービスが要る。
6. **苦情は、日でしか絞り込めない。** 検索は、加盟店・reason code・支払い方法・日で絞り込めるが、4 つすべてを持つのは加盟店の evidence だけ。
7. **加盟店の監視は、返金だけ。** 拒否とチャージバックは見ていない。
8. **Release の健康の検査は、尋ねられたときに動く。** 見つけるのは、alert を増やす release だけ。
9. **長い会話は、要約なしで、直近の 4 往復に切られる。**
10. **氏名の検出は英語向け。** データセットでは、仕込んだ氏名は1つも残らない（苦情 10,000 のうち 0、加盟店の evidence 188 のうち 0）。case が知らない氏名が英語以外で書かれた場合は、検出器だけが頼り。
11. **50 人のとき、一覧のリクエストの一部が、copilot の答えの後ろで待つ**: case のキューは P95 で 730 ms。
12. **障害の訓練と、trace の証拠のスクリプトは、使ったトピックを手元のブローカーに残す。** テストと load test は、自分のトピックを消す。
13. **1 台の機械の中の接続は、暗号化していない。** 保存時に暗号化しているのは、vault の値だけ。
14. **Compose のファイルの API のコンテナが、データベースにつながっていない。** `make up` で起動はするが、答えるのはヘルスチェックだけ。API と console は、`make console` で動かす。配備の作業で直す。

## テストの証拠のまとめ

| 種類 | 実行したもの | 結果 | 場所 |
|---|---|---|---|
| Functional（機能） | ingestion、scoring、correlation、期限、承認、API、copilot、渡されたファイルの確認のテスト 424 件。要件の対応表と課題文の突き合わせ | functional gate ですべて通る | [ci.yml](../.github/workflows/ci.yml)、[pipeline-runs.md](evidence/pipeline-runs.md) |
| Security | テスト 261 件: 保護、権限の制御、すべての出口の leak test、prompt injection、渡されたファイルを断る・止める理由。静的解析、依存の scan、履歴全体の secret scan。すべての役割の negative test | security gate ですべて通る。仕込んだ 410 の値は、どの出口でも 0。禁じられた試みは、すべて拒否され、記録された | [access-control-negative-tests.json](evidence/access-control-negative-tests.json)、[search-index-leak-check.json](evidence/search-index-leak-check.json)、[scanner-comparison.json](evidence/scanner-comparison.json) |
| AI の品質 | しきい値つきのテスト 14 件: recall と precision、fraud ring、evidence の完全性、出典に支えられた主張、正常な購入だけのセール日。copilot の質問例を、本物のモデルで 3 回 | gate のデータセットで recall 0.82、precision 0.45（全量のデータの、学習に使っていない部分で 0.916）。fraud ring 5 つのうち 5 つ。完全性 1.00。主張 325 のうち 325。セールの購入 800 件で alert は 0。どの回も、検査 12 のうち 12 | [scoring-evaluation.json](evidence/scoring-evaluation.json)、[ring-detection.json](evidence/ring-detection.json)、[evidence-completeness.json](evidence/evidence-completeness.json)、[draft-evaluation.json](evidence/draft-evaluation.json)、[copilot-sample-questions.json](evidence/copilot-sample-questions.json) |
| 負荷 | 1 秒 289 件を 3 分間。worker 1 つの限界を超える急増。copilot に 50 人。本物のモデルの答え 20 回 | P99 49 ms。163,100 件で、失ったものも二重になったものもなし。2,204 リクエストで失敗なし。モデルの P95 は 9.6 秒（目標に届かず）。詰まりを 2 つ直し、1 つを名指しした | [load-test.md](load-test.md)、[load-test.json](evidence/load-test.json) |
| 障害と回復 | 実行の途中でブローカーを kill。モデルの provider を切断。ベクトルの置き場所を停止 | 失ったものも二重になったものもなし。scoring に影響なし。copilot は、劣化していることを平易に言う。検索はキーワードに切り替わる。どれも回復する | [failure-drills.json](evidence/failure-drills.json) |
| 悪い release | すべての gate を通ったルールの変更を、配備し、見つけ、戻し、直し、対照と突き合わせて確かめた | 検知まで 6.2 秒、検知から確認まで 16.6 秒。score、alert、case のすべてが、対照と等しい | [bad-release-drill.json](evidence/bad-release-drill.json)、[postmortem](postmortems/2026-12-15-rule-change-alerts-on-good-customers-on-a-sale-day.md) |
| 止められた release | gate ごとに、わざと入れた誤りを 1 つ。gate を直したあとの、悪いルールの変更 | どれも止められ、release は作られなかった。そのあと修正と、通った実行 | [pipeline-runs.md](evidence/pipeline-runs.md)、[ADR 0029](adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md) |
