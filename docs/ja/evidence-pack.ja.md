# 証拠一式: どの主張を、どの測定が支えているか

[English](../evidence-pack.md) の日本語版です。用語は課題文の英語のまま書きます。

これらの文書の主張は、どれも [docs/evidence/](../evidence/) の中の、コマンドが書いたファイルに支えられています。このページは、その索引です: 主張、数字、ファイル、同じものをもう一度作るコマンド。ファイルの中身に、手で打ち込んだものはありません（そう明記してある 2 つの手順書を除く）。

課題文が求める 6 つの部分が、1〜6 章です。pipeline の実行へのリンクは、Private のリポジトリを指しています。それぞれの実行が何を示したかは、権限がなくても読めるように、[pipeline-runs.md](../evidence/pipeline-runs.md) に文章で書いてあります。

## 1. テストの報告

| 主張 | 数字 | ファイル | 作るコマンド |
|---|---|---|---|
| すべてのテストが、gate ごとに通る | gate ごと・テストのファイルごとの件数。実行した commit つき | [test-report.md](../evidence/test-report.md) | `make test-report` |
| Fraud のモデルは、決めた alert の件数で、課題文の recall に届く | 時刻順で最後の 20%（学習に使っていない）で recall 0.916、precision 0.705 | [scoring-evaluation.json](../evidence/scoring-evaluation.json) | `make train` |
| Score 1 つは、マイクロ秒の単位で計算できる | P50 0.019 ms、P99 0.034 ms | [scoring-latency.json](../evidence/scoring-latency.json) | `uv run python -m riskcopilot.scoring.rescore --report ...` |
| 仕込んだ fraud ring を見つけ、作り話をしない | 5 つのうち 5 つ。網羅 1.00。誤りは 0 | [ring-detection.json](../evidence/ring-detection.json) | `make evaluate-rings` |
| Evidence がそろっているかの判定が、ラベルと合う | 3,000 件の dispute のうち 3,000 件 | [evidence-completeness.json](../evidence/evidence-completeness.json) | `uv run python -m training.evidence_completeness` |
| 反論文の主張は、すべて、挙げた出典の中にある | 67 通の 325 の主張のうち 325。evidence が足りない 27 件の dispute には、反論文を作らない | [draft-evaluation.json](../evidence/draft-evaluation.json)。反論文の例 2 通: [CB-77812](../evidence/draft-example-CB-77812.txt)、[CB-13783](../evidence/draft-example-CB-13783.txt) | `uv run python -m training.draft_evaluation` |
| Copilot が、課題文の質問例に答える | 本物のモデルでの 3 回の実行のそれぞれで、検査 12 のうち 12 | [copilot-sample-questions.json](../evidence/copilot-sample-questions.json) | `uv run python -m training.copilot_evaluation` |
| 反論文の判定モデル（2 つ目のモデル）は、信じる前に試す | わざと悪くした写しより元の反論文に高い点を付けた割合は、4 種類の組で 100%、97%、90%、89%。決まりは「どの種類でも 90%」: まだ使えない | [draft-judge.json](../evidence/draft-judge.json) | `uv run python -m training.draft_judge` |
| 検索が、正しいポリシーを見つける | 41 の質問のうち 0.98 で、上位 3 件に入る | [retrieval-quality.json](../evidence/retrieval-quality.json)。順位づけの選び方: [retrieval-comparison.json](../evidence/retrieval-comparison.json) | `make evaluate-search` |
| 返金の質問には、数えて答える | 仕込んだ 2 つの加盟店を、正しい原因つきで見つけた。ふつうの 498 の加盟店には、印を付けなかった | [merchant-monitoring.json](../evidence/merchant-monitoring.json) | `uv run python -m training.merchant_monitoring` |
| Evidence のファイルを読み、保護する | 仕込んだ 970 の値のうち、PDF の文字でも OCR の文字でも、残ったものは 0 | [evidence-ingestion-check.json](../evidence/evidence-ingestion-check.json) | `uv run python scripts/check_evidence_ingestion.py` |
| Trace に、機密の値が載らない | 4,307 個の span で 0。tracing が worker にかける負担 | [tracing.json](../evidence/tracing.json) | `uv run python -m scripts.tracing_evidence` |

## 2. Pipeline の実行（止められた実行を含む）

| 主張 | 起きたこと | ファイル |
|---|---|---|
| どの gate も、release を止める | gate ごとに、わざと入れた誤りを 1 つ: 止められ、release は作られず、そのあと修正と、通った実行 | [pipeline-runs.md](../evidence/pipeline-runs.md) |
| Scanner は、実際に動かして選んだ | 9 つの候補を、仕込んだ例とリポジトリに当てた | [scanner-comparison.json](../evidence/scanner-comparison.json) |
| あるルールの変更が、すべての gate を通って release になった。gate を直したあとは、同じ変更が止まる | 実行 49445496469 は通った。実行 49449578168 は、quality gate で「400 of 800 alerted」と止まった | [ADR 0029](../adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md) |
| 文書だけの変更では、文書の検査だけが動く | 28 分に対して 12 秒 | [ADR 0027](../adr/0027-the-pipeline-runs-what-a-change-needs-measured-from-the-last-release.md) |

## 3. 脆弱性の修正の報告

課題文の seed pack は配られません。そこで、一式をここで、実行のたびに新しく作り、管理者としてシステムに渡します。最初の実行で、自分たちのシステムの弱点が 3 つ見つかりました。記録は [report.ja.md](vuln/report.ja.md)（[English](../vuln/report.md)）です。

| 主張 | 数字 | ファイル | 作り方 |
|---|---|---|---|
| 敵意のあるファイルは、断るか、止めるか、保護する。仕込んだものは、あとでどこにも読める形で残らない | 14 個: 丸ごと断ったもの 8、止めた行 10、card testing に alert 5 件。仕込んだ 13 個の値は、データベースの文章・受け取り箱・ログのどこでも 0 | [attack-pack.json](../evidence/attack-pack.json) | `make attack-pack` |
| 直す前の、同じ一式 | カード番号の 11 通りの書き方のうち 6 通りが読めた。セキュリティコードが保存された。ファイル 1 つで intake が止まり、2 個が平文のまま受け取り箱に残った。日本語の指示が通った | [attack-pack-before-the-fixes.json](../evidence/attack-pack-before-the-fixes.json) | 直す前のコードで、同じコマンド |
| 修正は、テストが守る | 37 件。直す前のコードでは 11 件が失敗 | [report.ja.md](vuln/report.ja.md#5-再発防止のテスト) | `uv run pytest -m security` |

![一式を渡したあとの「ソースのファイル」の画面](../images/console-source-files.jpg)

| 他人のコード用に用意してあるもの | ファイル |
|---|---|
| 当日の手順（分刻み）。深刻度の基準と、カードデータについての言い回しつき | [vuln/playbook.ja.md](vuln/playbook.ja.md) |
| 書き込む報告: 発見、深刻度、影響を受けるカード会員データ、根本原因、修正、回帰テスト、独立した確認 | [vuln/report-template.md](../vuln/report-template.md) |
| 他人のコードを、実行せずに読む scan | `make seed-scan F=<フォルダ>`（[seed_scan.py](../../scripts/seed_scan.py)） |

## 4. Negative test の結果

| 主張 | 数字 | ファイル | 作るコマンド |
|---|---|---|---|
| 役割がしてはならないことは、拒否され、記録される | カード番号の全桁、ほかの加盟店の記録、制限されたメモ、取り消された役割、権限のない unmask: どれも拒否され、audit の行が残る | [access-control-negative-tests.json](../evidence/access-control-negative-tests.json) | `uv run python scripts/access_negative_tests.py` |
| 承認の workflow は、迂回できない | 失敗しなければならない 14 の試み。どれも拒否され、記録された。2 回実行されたものはない | [privileged-actions.json](../evidence/privileged-actions.json) | `uv run python scripts/privileged_actions_evidence.py` |
| 仕込んだ値は、検索の索引にも、ベクトルにも、プロンプトにも届かない | 410 のうち 0。28,554 個の chunk、embedding のモデルに渡したすべての文、ベクトルの置き場所のすべての点、67 のプロンプトと答えで | [search-index-leak-check.json](../evidence/search-index-leak-check.json)、[draft-evaluation.json](../evidence/draft-evaluation.json) | `uv run python scripts/check_search_index_leaks.py` |
| 自由記述は、保護される | 値の種類ごと、保護の段階ごとの件数。仕込んだ氏名は1つも残らない（苦情 10,000 のうち 0、evidence 188 のうち 0） | [text-protection-leak-rate.json](../evidence/text-protection-leak-rate.json) | `uv run python scripts/measure_text_protection.py` |
| Console は、役割ごとに、その役割の画面だけを見せる | ブラウザでの確認の手順。手で書いたもの | [console-browser-check.md](../evidence/console-browser-check.md) | 手作業 |

## 5. Load test と障害のテストの結果

全体は [evidence-pack.md](../evidence-pack.md) にあります。

| 主張 | 数字 | ファイル | 作るコマンド |
|---|---|---|---|
| 課題文の平均の速さを保ち、score の遅延は 100 ms を下回る | 1 秒 289 件を 3 分間: P50 35、P95 45、P99 49 ms。52,200 件を送り、保存し、scoring した | [load-test.json](../evidence/load-test.json) | `make load` |
| Worker 1 つの限界を超える負荷でも、何も失わない | 1 秒 1,580 件を 30 秒: 終わりに 17,448 件が待ち、24 秒で解消。73,500 件のうち、失ったものも二重に保存したものも 0 | 同じ | |
| 同時 50 人 | 2,204 リクエスト、失敗なし。答えは、中央値で 6.3 秒 | 同じ | |
| 同時 300 人、API のプロセス 1 つ | 代役のモデルで 17,085 リクエスト、失敗なし。キューの P95 は 80 ms 未満、答えの P95 は 5.3 秒。copilot がモデルを待つあいだ接続を返すようにする前は、1,126 件のうち 194 件が失敗 | 同じ、[ADR 0042](../adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md) | `uv run python -m scripts.load_test --only chat --people 300` |
| 本物のモデルの答えの時間 | P95 5.3 秒（目標 8 秒: 届いた。先に道具を実行する前は 9.6 秒） | 同じ | |
| ブローカーを kill、provider を切断、ベクトルの置き場所を停止 | 失ったものも二重になったものもなし。scoring はふだんの 1.02 倍の速さ。劣化を告げる平易な答えが 0.02 秒。キーワード検索が 0.08 秒。どれも回復した | [failure-drills.json](../evidence/failure-drills.json) | `make drills` |

![直す前と後の、score の遅延](../images/chart-scoring-delay.ja.svg)

![急増のあいだ、待っていたイベントの数](../images/chart-burst-waiting.ja.svg)

![同時 50 人での copilot。データベースの接続が 8 本のときと 40 本のとき](../images/chart-copilot-50-people.ja.svg)

![同時 300 人での copilot。モデルを待つあいだ接続を握るときと、返すとき](../images/chart-copilot-300-people.ja.svg)

グラフは、`make charts` が、ファイルの数字から描きます。

## 6. 復旧の訓練の記録

| 主張 | 数字 | ファイル | 作るコマンド |
|---|---|---|---|
| 悪い release を見つけ、戻し、直す。制限時間のうちに | 配備の 6.2 秒後に検知。その 0.4 秒後に、前の release が scoring を再開。312 件を計算し直した。検知から確認まで 16.6 秒（制限 15 分） | [bad-release-drill.json](../evidence/bad-release-drill.json) | `make drill-release GOOD=a8fc0b0 BAD=786dc6f` |
| 復旧は完全である | score 8,000、alert 1,380、case 700、fraud ring 5 が、悪い release が一度も動かなかったデータベースと等しい。fraud への alert 587 件は、前後で同じ | 同じ | |
| 何を学んだか | 対策 7 つ。うち 2 つは済み | [postmortem](../postmortems/2026-12-15-rule-change-alerts-on-good-customers-on-a-sale-day.md) | |

## 7. 監視

決定の記録: [ADR 0032](../adr/0032-monitoring-numbers-come-from-two-places-and-a-dashboard-reads-through-views.md) と [ADR 0033](../adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)。

| 主張 | 数字 | ファイル | 作り方 |
|---|---|---|---|
| False positive rate は、case を閉じるときの outcome から数える | 14.9%: 閉じた case 1,500 件の alert 4,381 件のうち 654 件 | [simulated-outcomes.json](../evidence/simulated-outcomes.json) | `make simulate-outcomes` |
| Grafana が読むときの役割に見えるのは、view だけ | view は 20 個。表、vault、特権の関数、すべての書き込みは拒否される | [test_metrics.py](../../tests/monitoring/test_metrics.py) | `uv run pytest tests/monitoring` |
| どの view にも、どの label にも、トークン・ID・個人の値はない | すべての view の全行を、その役割で読む。ID を含むリクエストのあとで、Prometheus が読むものを調べる | 同上 | |
| どの panel も、どの alert rule も、実在するものを求めている | panel 40 個、rule 4 つ。SQL のクエリはすべて、Grafana が読むときの役割で実行する | 同上 | |
| Console と Grafana の dashboard は、同じ数字を出す | 同じ日数で、console の alert の件数と勝率が、dashboard のクエリの結果と一致する。90 日では、どちらも alert 12,515 件、14.9% | [test_metrics.py](../../tests/monitoring/test_metrics.py)、[ADR 0034](../adr/0034-risk-numbers-are-shown-in-the-console-and-grafana-is-for-running-the-service.md) | `uv run pytest tests/monitoring` |
| モデルを、動いているあいだも見張っている | 判断できる新しい 2 週の precision は 94.9% と 90.3%。チャージバックで確定した fraud 314 件での recall は 81.5%。スコアの stability index は最大 0.15: 悪化していない | [model-drift.json](../evidence/model-drift.json)、[ADR 0035](../adr/0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md) | `make drift` |
| ほかの人がシステムを開ける。開くのは、pipeline がテストした release | Azure の staging に、pipeline が 5 つの release を続けて配備した。ストアは、再起動のあと、バックアップから自分で戻る（データベースは約 10 秒）。配備された API が、それぞれの release を答える。数字は手元と同じ（alert 12,515 件、false positive 14.9%） | [staging-deployment.json](../evidence/staging-deployment.json)、[ADR 0036](../adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md) | pipeline の `deploy` ジョブ。`ops/azure/provision.sh seed` |
| 数えることの負荷は、測れないほど小さい | 数えながら 1 秒 290 件: P50 34、P95 44、P99 45 ms（数えないとき: 35、45、49） | [scoring-delay-with-metrics.json](../evidence/scoring-delay-with-metrics.json) | `uv run python -m scripts.load_test --only steady --seconds 90` |

![Console の Overview](../images/console-overview.jpg)

![Risk の dashboard](../images/dashboard-risk.jpg)

![Operations の dashboard](../images/dashboard-operations.jpg)

画像は、2026-12-16 の手元のシステムのものです。Operations の画像は、動いている数字が写るように、3,205 件の取引のファイルを一度に渡しているあいだに撮りました。

## 証拠ではないもの

- **本番の設計。** [production-design.md](../more/production-design.md) に書いたことは、どれも測っていません。
- **事業の効果。** 計算は見せてあります。チームのいまの働き方についての数字は、仮定です（[business-case.md](business-case.ja.md)）。
- **課題文の規模の全体。** 未検証のものの一覧は、[exceptions.md](exceptions.ja.md#4-未検証のものを1-つの一覧に) にあります。
- **画面のキャプチャ。** console と dashboard の画像は、撮った日の画面の見た目です。頼りにする数字は、上のファイルにあります。
- **反論文の判定モデル。** 測りましたが、自分の試験に通っていません。その点数には、何も頼っていません（[draft-judge.json](../evidence/draft-judge.json)）。
