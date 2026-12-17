# 試作と本番の範囲: 作ったもの、一部作ったもの、代役、設計のみ

[English](../scope.md) の日本語版です。用語は課題文の英語のまま書きます。

主な機能ごとに、いまの状態と、本番のシステムで追加に必要なものを並べます。状態は、課題文の 4 つです。

- **Built（作った）**: 動く。テストがある。証拠がある。
- **Partially built（一部作った）**: 課題文が求めるものの一部が動く。足りない部分を名指しする。
- **Stubbed（代役）**: 本物の代わりに、代役が入っている。
- **Designed only（設計のみ）**: 書いてあるが、作っていない。

試作が要件に届いていない所の理由と計画は [exceptions.md](exceptions.ja.md) に、右の列の背景にある構成は [architecture.md](architecture.ja.md) と [production-design.md](../more/production-design.md) にあります。

## データの受け取り

| 機能 | 状態 | いまあるもの | 本番で追加に必要なもの |
|---|---|---|---|
| 6 種類のデータの ingestion: 取引（CSV と streaming の JSON）、端末と IP のログ（JSON Lines）、2 つのネットワークのチャージバックのファイル（CSV と XML）、加盟店の evidence（PDF とスキャン画像。OCR で読む）、顧客の苦情（テキストとメール）、ポリシーの文書 | **Built** | どのデータのどの項目にも、宣言した決まりがある。決まりを破るレコードは、理由つきで脇に置く。ingestion を 2 回流しても、何も増えない（[evidence-ingestion-check.json](../evidence/evidence-ingestion-check.json)） | フォルダのファイルの代わりに、生きたデータへの接続。データの形式とその版の台帳。ある 1 日を取り込み直すための道具 |
| 取引を event stream 経由で worker へ | **Built** | ブローカーを kill しても、2 つの確定のあいだで異常終了しても、失ったものも二重になったものもない（[failure-drills.json](../evidence/failure-drills.json)、[load-test.json](../evidence/load-test.json)） | ブローカー 3 台、partition、partition ごとの worker（[evidence-pack.md](../evidence-pack.md)） |
| 加盟店ユーザーが、console から evidence を提出する。アナリストが、case にファイルを添付する | **Built** | API はファイルを開かずに受け取る。別のプロセスが読み、保護し、消す。大きさ・形式・回数に上限。case のファイルは、保護した文字だけを残す | intake が読む前のマルウェアの検査。フォルダの代わりに object storage |
| 管理者が、console でデータのファイルを渡す | **Built** | 開かずに受け取り、受け入れる前に中身を検査する: 危険なファイルは丸ごと断り、行は理由を付けて止め、平文のカード番号は入るときにトークンにする。取引、チャージバック、ログ、苦情、policy を中身で見分けて取り込み、同じ回で scoring するか、検索できるようにする。ファイルは消す（[ADR 0037](../adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md)、[ADR 0040](../adr/0040-an-administrator-hands-source-files-over-in-the-console.md)） | 同じ検査を、本物のデータの入口の前に置く。マルウェアの検査 |
| カードネットワーク、銀行、通知 | **Stubbed** | チャージバックのファイルをフォルダから読む。回答も、支払いも、メッセージも、どこにも送らない | ネットワークと銀行の接続口。加盟店と顧客への通知の配信 |

## 機密データの保護

| 機能 | 状態 | いまあるもの | 本番で追加に必要なもの |
|---|---|---|---|
| カード番号は ingestion でトークンにし、BIN と下 4 桁を残す。CVV と有効期限は捨てる。氏名・連絡先・口座はトークンにし、値は vault に暗号化して置く。IP アドレスは、トークンと、サブネットのトークン | **Built** | 同じ値は、どのデータでも同じトークンになる。ingestion より先に、平文の値を持つものはない（[architecture.md](architecture.ja.md#3-信頼の境界と機密データが平文で存在する場所)） | ゲートウェイの edge でのトークン化。HSM の中の鍵。鍵の入れ替え（[production-design.md](../more/production-design.md#key-management-and-the-scope-of-card-data-rules)） |
| 自由記述（苦情、evidence、メモ）を、ルールと氏名の検出で保護する | **Built** | 苦情に仕込んだ氏名 10,000 件と、加盟店の evidence の 188 件のうち、丸ごとでも一部でも、残ったものは 0。メール・電話・口座・カード番号は、残ったものなし（[text-protection-leak-rate.json](../evidence/text-protection-leak-rate.json)）。加盟店の evidence では、仕込んだ 970 の値のうち、PDF の文字でも OCR の文字でも、残ったものなし（[evidence-ingestion-check.json](../evidence/evidence-ingestion-check.json)） | 英語以外の言語の氏名の検出。検出器が「氏名ではないのに消したもの」の確認 |
| すべての出口での leak test（漏えいのテスト）: stream と表、検索の索引とベクトル、プロンプトと答え、ログ、trace、チャット | **Built** | 既知の値をテストデータに仕込み、出口ごとに探す。見つからなかった。このテストは security gate で動く | 本物の形式の、本番に近い量に対する同じテスト |
| 値 1 つの unmask | **Built** | データベースの関門を通す。関門は役割を確かめ、何かを返す前に依頼を記録する。画面は自分で消える | 値の種類によっては、2 人めの承認。unmask の件数が異常なときの知らせ |

## 不正（fraud）

| 機能 | 状態 | いまあるもの | 本番で追加に必要なもの |
|---|---|---|---|
| ルールとモデルによる scoring。reason code つき。1 日の alert の件数を決めたうえで | **Built** | 学習に使っていない取引で recall 0.916（[scoring-evaluation.json](../evidence/scoring-evaluation.json)）。score 1 つに 0.02 ms | 顧客のデータでの学習のやり直し。複数の worker のための共有の履歴 |
| Alert の種類の幅（課題文は 120 種類以上と言っている） | **Partially built** | reason code は 22 種類: 4 つのルールと、モデルの理由 18 種類（強く効いた特徴量を理由として挙げる） | 顧客のいまのルール一式の移し替え。ルールごとにテストを持たせ、manifest に載せる |
| 顧客ごとに case は 1 つ。alert をそこに集める | **Built** | 最初の alert と同じデータベースのトランザクションの中で開く。1 人の顧客に、開いている case が 2 つできることはない。担当者が、fraud か false alarm として閉じる。閉じた case は、そのあと変わらない（[ADR 0031](../adr/0031-a-case-is-closed-with-an-outcome-and-what-was-judged-stays.md)） | 閉じた case を開き直すこと。デモ用のデータの模擬の outcome ではなく、アナリストが付けた outcome |
| Fraud ring: 共有された端末や受け取り口座でつながった顧客 | **Built** | 仕込んだ 5 つのうち 5 つを見つけ、作り話は 0（[ring-detection.json](../evidence/ring-detection.json)） | この 2 種類以外のつながり。1 つの alert のために見るグラフの大きさの上限 |
| 加盟店のリスクの監視 | **Partially built** | 加盟店の返金率を以前の率と比べ、原因（fraud、返金の悪用、運用上の問題）を、数えることで見分ける（[merchant-monitoring.json](../evidence/merchant-monitoring.json)）。拒否率とチャージバック率は、分析していない | 拒否とチャージバックについての同じ分析。質問されたときではなく、定期的に動かして知らせる |

## Dispute

| 機能 | 状態 | いまあるもの | 本番で追加に必要なもの |
|---|---|---|---|
| 期限を、ネットワーク自身の時刻で追う | **Built** | 48 時間以内に期限が来るものと、期限を過ぎたものを一覧にする。copilot も、同じ数字から答える | 期限の前の知らせ。ネットワークの暦と休日 |
| Evidence を集め、reason code に対してそろっているかを判定する | **Built** | 3,000 件の dispute のうち 3,000 件で、ラベルと一致（[evidence-completeness.json](../evidence/evidence-completeness.json)） | 模したものの代わりに、ネットワークの本物の reason code と evidence の決まり |
| 出典つきの反論文の下書き | **Built** | 67 通。325 の主張のすべてが、挙げた出典の中に見つかった（[draft-evaluation.json](../evidence/draft-evaluation.json)） | 人の承認の記録。ネットワーク自身の様式での反論文 |
| 足りない evidence と期限について、人がすること | **Built** | アナリストが、足りないものを加盟店に依頼し、加盟店に依頼が見える。期限まで 48 時間以内なら、チームリーダーが、受け入れるか反論するかを決める。期限のあとは、チームリーダーが、理由と損失を記録する。どれも、データベースが検査する、監査つきのステップで、誰も変えられない（[ADR 0044](adr/0044-what-people-do-about-a-disputes-missing-evidence-and-deadline-is-a-recorded-step.ja.md)） | console の外での、加盟店への知らせ。判断をネットワークに送ること。チーム（リーダーが、自分のチームの分を決める） |
| 反論文の送信 | **Stubbed** | 何も送らない | ネットワークへの提出と、その回答の追跡 |

## 検索と copilot

| 機能 | 状態 | いまあるもの | 本番で追加に必要なもの |
|---|---|---|---|
| ポリシー、evidence、苦情に対する hybrid search（全文とベクトルを合わせた検索） | **Built** | 41 の質問のうち 0.98 で、正しいポリシーが上位 3 件に入る（[retrieval-quality.json](../evidence/retrieval-quality.json)）。ベクトルの置き場所に、文字はない | ベクトルの置き場所の複製 |
| 検索の metadata filter（絞り込み） | **Built** | 加盟店、reason code、支払い方法、文書を受け取った日での絞り込み。dispute と、その人が見てよい範囲でも絞り込む。全文の側とベクトルの側の両方に当てる。evidence は 4 つすべてを持ち、苦情は日だけを持つ（[ADR 0030](../adr/0030-search-filters-are-labels-on-the-chunk-applied-to-both-sides.md)） | 苦情から dispute へのつながりを項目として持つこと。そうすれば、苦情も加盟店や reason code で絞り込める |
| Copilot: 読み取り専用の tool を通して、記録から質問に答える | **Built** | 課題文の 6 つの質問例が、3 回の実行の 3 回とも通る（[copilot-sample-questions.json](../evidence/copilot-sample-questions.json)）。tool の結果が支えない文は、落とす。質問が明らかに必要とする tool を、モデルに尋ねる前に動かす: 本物のモデルの 20 回答で P95 5.3 秒（[ADR 0041](../adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)）。モデルを待つあいだは、データベースの接続を返す（[ADR 0042](../adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)） | 答えを、書かれるそばから見せる。もっと多い回答での同じ測定 |
| Case に結び付いた、会話の記憶 | **Partially built** | 会話は、人ごと・case か dispute ごとに残す。直近の 4 往復をモデルに渡す。長い会話の要約はなく、同じ case を扱う人どうしで共有する記憶もない | 長い会話の要約。case の会話を共有するかどうかの決定 |
| 複数の agent の協調。agent から agent への仕事の受け渡し | **Partially built** | case が fraud として閉じられると、fraud の側が、別の dispute の agent に A2A で知らせる: 署名つきの agent card、token、中身は ID だけ。agent は、その顧客の開いている dispute に finding を記録し、fraud の dispute の反論文を止め、それ以外はモデルで判断して、主張を 1 つずつ出典と突き合わせる（[ADR 0039](../adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)）。triage、fraud ring の調査、加盟店のリスクは、1 つの copilot の tool | 誰も待っていない長い仕事のための、tool を絞った agent（[production-design.md](../more/production-design.md#several-agents-working-together)） |

## 権限と privileged action

| 機能 | 状態 | いまあるもの | 本番で追加に必要なもの |
|---|---|---|---|
| 7 つの役割。呼び出しのたびに役割を読む、1 つの権限の検査。加盟店ユーザーは、自分の加盟店しか見えない | **Built** | すべての役割で、してはならないことを試した: すべて拒否され、すべて記録された（[access-control-negative-tests.json](../evidence/access-control-negative-tests.json)） | 顧客の single sign-on でのログイン。役割は、そのディレクトリから |
| 気づかれずには書き換えられない audit log | **Built** | 追記だけ。行ごとに、前の行と合わせてハッシュを取る。書き換えた行は見つかる | いちばん新しいハッシュを、このシステムが変えられない場所に書く |
| Privileged action: 提案、承認（金額によって 1 人か 2 人）、実行、取り消し | **Built** | 決まりは、データベースが強制する。提案した本人は承認できない。同じ依頼が 2 回来ても、何も起きない（[privileged-actions.json](../evidence/privileged-actions.json)） | 顧客の本物の上限と、承認の経路 |
| Action の実行（payout hold、返金、停止） | **Stubbed** | simulator が、行われたはずのことを記録する。お金は動かない | ゲートウェイの payout・返金・加盟店のサービス |
| アナリストの console | **Built** | 1 枚の静的なページ。英語か日本語（[ADR 0038](../adr/0038-the-console-speaks-two-languages-from-one-table-and-the-records-stay-as-stored.md)）: リスクの数字の概要、case、scoring した取引すべて、fraud ring のグラフ、dispute とその下書き、承認、ソースのファイル、利用者と役割、audit の画面。copilot は、どの画面の上にも開くパネル。数字は 5 秒ごとにサーバーに合わせる。どの画面が出るかは、その人の役割で決まる | 本物のアナリストと一緒に行う、使いやすさとアクセシビリティの作業 |

## Release、運用、証明

| 機能 | 状態 | いまあるもの | 本番で追加に必要なもの |
|---|---|---|---|
| functional・security・quality の gate を持つ pipeline。3 つとも通ったときだけ release を作る | **Built** | gate ごとに、止められた実行が 1 回、そのあと修正と、通った実行（[pipeline-runs.md](../evidence/pipeline-runs.md)）。release は manifest で、どのプロセスも起動のときに照らし合わせる | gate の後ろに、staging と本番の段階 |
| ほかの人が使える形での配備 | **Built** | Azure の staging 環境。デモ用のパスワードを知っている人なら、誰でも HTTPS で開ける。3 つの gate を通った release を、pipeline が registry に入れて起動する（保存したパスワードなしでログインする）。シークレットは Key Vault にある。データは全体の合成データセットで、環境の中で保護・scoring・索引づくりを行う。数字は、手元と同じ。intake、イベントストリーム、scoring の worker、dispute の agent は、API の隣で動き、環境の中からしか届かない。dashboard は、HTTPS で開けて、ログインが要る（[ADR 0036](../adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md)、[ADR 0043](../adr/0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.md)） | 管理型のデータベースと、管理型のストリーム |
| 脆弱性の対応（見つけてから、修正を確かめるまで） | **Built** | seed pack は配られないので、敵意のあるファイル 14 個を実行のたびに作り、管理者としてシステムに渡す（`make attack-pack`）。最初の実行で、弱点が 3 つ見つかった: 変わった書き方のカード番号が平文で残る、ファイル 1 つで intake が止まる、日本語の指示がフィルターを通る。それぞれ直し、再発防止のテストを足し、同じ一式で確かめ直した: [report.ja.md](vuln/report.ja.md)、[attack-pack.json](../evidence/attack-pack.json)。一式は、push のたびに security gate で動く | 漏れの測定で、仕込む値をもっと多くの書き方にすること |
| 障害を起こす: event stream、モデルの provider、ベクトルの置き場所 | **Built** | それぞれの障害で何が起き、どう回復したか（[failure-drills.json](../evidence/failure-drills.json)） | 同じ訓練を、本番に近い環境で、定期的に |
| 悪い release を見つけ、戻し、直す | **Built** | 8,000 件で、検知から確認まで 16.6 秒（[bad-release-drill.json](../evidence/bad-release-drill.json)、[postmortem](../postmortems/2026-12-15-rule-change-alerts-on-good-customers-on-a-sale-day.md)） | 健康の検査を定期的に動かし、人を呼び出す。最初は取引の一部だけ。保存した状態からの修復 |
| 詰まる場所を見つけた load test | **Built** | 見つけて直した詰まりが 2 つ、見つけて直していないものが 1 つ（[evidence-pack.md](../evidence-pack.md)） | 課題文のピークでの同じ試験を、複数の機械で |
| ingestion から copilot までの trace。security の audit event | **Built** | span は、一覧にある属性だけを持つ。4,307 個の span のどれにも、仕込んだ値はなかった（[tracing.json](../evidence/tracing.json)） | span を observability の仕組みへ送る |
| リスクの metrics と dashboard | **Built** | Console の Overview が、リスクの数字を、case を扱う人に見せる（[ADR 0034](../adr/0034-risk-numbers-are-shown-in-the-console-and-grafana-is-for-running-the-service.md)）。サービスを動かす人向けには、Grafana の dashboard 2 枚（Risk と Operations）と alert rule 4 つ。設定はすべてファイルから入れる。業務の数字は、読み取り専用の役割に見える view を通してデータベースから、いま動いている数字は Prometheus から取る（[ADR 0032](../adr/0032-monitoring-numbers-come-from-two-places-and-a-dashboard-reads-through-views.md)、[ADR 0033](../adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)）。閉じた case 1,500 件で、false positive は 15% | alert rule の通知先。アナリストが付けた outcome |
| fraud のモデル、fraud ring、evidence、出典、漏えいのための評価の枠組み | **Built** | 自前の指標。しきい値を下回ると、quality gate が release を止める | 顧客のラベルつきのデータ |
| モデルの drift の監視 | **Built** | Case を閉じるときの outcome から、週ごとの precision（新しい 2 週で 94.9% と 90.3%）。チャージバックで確定した fraud から recall（314 件で 81.5%）。スコアの散らばり方を、最初の週と比べる。Console と、Grafana の dashboard（alert rule つき）に出し、モデルが悪化したら失敗する検査にもなっている（[ADR 0035](../adr/0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md)） | 特徴量ごとの比較。定期的に動かして、再学習の作業を起こすこと |
| モデルに反論文を採点させる | **Partially built** | 2 つ目のモデルが、反論文に 3 つの観点で点を付ける。先に、わざと悪くした反論文で試す。4 種類の組のうち、元の反論文に高い点を付けた割合は 100%、97%、90%、89%。決まりは「どの種類でも 90%」なので、測ってはあるが、gate ではまだ使っていない（[draft-judge.json](../evidence/draft-judge.json)） | 自分の試験に通る判定モデル。人が点を付けた反論文との照らし合わせ |
| アナリストの判断を学習へ戻す | **Designed only** | case を閉じるときに outcome を記録している。そこからの再学習はしていない（[production-design.md](../more/production-design.md#analysts-decisions-back-into-training)） | 設計のとおり |

## システム全体の性質

| 機能 | 状態 | いまあるもの | 本番で追加に必要なもの |
|---|---|---|---|
| 1 秒 10,000 件。score は 100 ms 以内 | **Designed only** | ノート PC 1 台で、1 秒 289 件を 3 分間保ち、P99 は 49 ms。その点からの試算では、partition と worker を 24 にすると、ピークの P99 は約 87 ms（[evidence-pack.md](../evidence-pack.md#estimate-the-p99-at-the-production-peak-not-measured)） | 戦略の 1〜7 を、測りながら |
| 同時に 300 人のアナリスト | **Partially built** | API のプロセス 1 つ、データベースの接続 40 本、代役のモデルで 300 人: 17,085 リクエストで失敗なし（[ADR 0042](../adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)） | 本物のモデルで同じ試験。プロセスを複数に |
| 2 つのリージョン。データはインドに保存 | **Designed only** | 機械 1 台 | [production-design.md](../more/production-design.md#two-regions-and-where-the-data-lives) |
| 通信の暗号化。ディスクとバックアップの暗号化 | **Designed only** | vault の値は暗号化してある | すべて TLS。管理された保存時の暗号化 |
| 鍵の管理 | **Designed only** | 手元のファイルに鍵が 2 つ | HSM を使う key management service |
