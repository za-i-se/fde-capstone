# 例外と制限: 試作が、要件を満たしていない所

[English](exceptions.md) の日本語版です。用語は課題文の英語のまま書きます。

課題文の非機能要件とセキュリティ要件のうち、試作が満たしていない所を、理由と、解消の計画と一緒に、すべて挙げます。テストしていない要件は、設計が何と言っていても、**UNTESTED（未検証）** と書きます。証拠へのリンクのない数字は、このリポジトリのどこでも主張していません。

ここでの言葉の意味:

- **Met（満たした）**: テストし、証拠があり、試作で試せる規模で満たした。その規模を書く。
- **Not met（満たしていない）**: テストし、結果が要件に届かなかった。
- **UNTESTED（未検証）**: テストがない。設計は [architecture.md](architecture.ja.md) か [production-design.md](production-design.md) にある。設計は、結果ではない。
- **Not built（作っていない）**: 試作に、それがない。

## 1. 非機能要件

| 要件 | 状態 | 測ったこと | 理由 | 解消の計画 |
|---|---|---|---|---|
| 1 日 2,500 万件の取引 | その量では **UNTESTED** | そこから出る平均の速さ（1 秒 289 件）を、ノート PC 1 台で 3 分間保った: 52,200 件、失ったものなし（[load-test.json](evidence/load-test.json)） | 機械が 1 台。この速さの 1 日分は 30 GB | 本番に近い環境で、1 秒 289 件を丸 1 日流す |
| ピークは 1 秒 10,000 件 | **UNTESTED**。worker 1 つでは、その約 10 分の 1 | worker 1 つで 1 秒 800〜1,053 件。1 秒 1,580 件の急増では 17,448 件がたまり、失ったものはなかった | worker は、データベースの返事を 1 文ずつ待つ（時間の 81%）。partition 1 つ、worker 1 つ | [戦略](load-test.md#the-way-to-10000-transactions-a-second-with-a-score-in-100-ms-p99) の 1〜7 を、1 つずつ測りながら |
| Fraud の score は 100 ms 以内（P99） | 1 台の機械、1 秒 289 件では **Met**。ピークでは **UNTESTED** | イベントを送る予定の時刻から、score が確定するまで: P99 49 ms、最悪 112 ms | worker 1 つの限界を超えると、遅延は、たまった列の長さになる: 急増で 17 秒 | partition と worker を 24 にする: 測った点からの試算で、ピークの P99 は約 87 ms（[estimate](load-test.md#estimate-the-p99-at-the-production-peak-not-measured)）。score を保存の前に配る。待ちの件数で worker を増やす |
| 最初の alert から 30 秒以内に case | 行ったテストでは **Met** | case は、alert と同じデータベースのトランザクションで開く: 一定の負荷で最大 112 ms、急増で 17 秒 | 試したより長い急増では、列がもっと長くなる。worker 1 つでは、上限がない | 上と同じ |
| Copilot の答えは 8 秒以内（P95） | **20 回答の 1 回で満たした** | 質問が明らかに必要とする道具をモデルより先に実行するようにして、本物のモデルで 5.3 秒、中央値 3.7 秒（[ADR 0041](adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)）。前は 9.6 秒と 11.5 秒 | P95 に対して 20 回答は少ない標本。先に実行する仕組みが見分けられない質問は、今も 2〜3 往復かかる | 答えを、書かれるそばから見せる。よくあるキューの質問は、コードで答える。簡単な質問では往復を減らす（[production-design.md](production-design.md#the-copilot-and-the-api-at-300-analysts)） |
| 加盟店 4 万 | **UNTESTED** | データセットの加盟店は 500 | 課題文が、データセットを約 10 万件と定めている | 設計の中に、加盟店ごとのものはない。顧客の加盟店の一覧で試す |
| Alert の種類 120 以上 | その幅では **Not built** | reason code は 22 種類: 4 つのルールと、モデルの理由 18 種類 | 試作が見せているのは仕組みで、顧客のルール一式ではない | 顧客のルールを、1 つずつテストつきで移す |
| Dispute は週 6,000 件 | 速さとしては **UNTESTED** | dispute は全部で 3,000 件。反論文 1 通は、中央値で 4.8 秒 | データセットの大きさ | 反論文は 1 通ずつ、互いに関係なく下書きする。1 週間の量は、数個のプロセスでさばける仕事の列 |
| 同時に 300 人のアナリスト | 代役のモデルで、API 1 つで **Met**。本物のモデルでは未検証 | 300 人で 2 分間: 17,085 リクエスト、失敗なし。キューの P95 は 80 ms 未満、答えの P95 は 5.3 秒（[load-test.json](evidence/load-test.json) の `copilot_with_300_people_on_one_process_after_giving_the_connection_back`）。モデルを待つあいだ接続を返す前は、1,126 件のうち 194 件が失敗 | リクエストは、モデルが考えているあいだ、データベースの接続とスレッドを握る | モデルを待つあいだ接続を返す。API のインスタンスを複数にする |
| Scoring の可用性 99.99% | **UNTESTED**。試作では満たせない | どの部品も 1 つしかない。ブローカー、provider、ベクトルの置き場所の障害を起こし、回復を確かめた（[failure-drills.json](evidence/failure-drills.json)） | 機械が 1 台 | 停止時間の見積もりで、1 年に許される 53 分のうち約 17 分。実測した時間と、仮定した頻度から（[production-design.md](production-design.md#availability)） |
| Copilot の可用性 99.9% | **UNTESTED** | provider を切ると、人は 0.02 秒で平易な文を受け取り、ほかはすべて動き続ける | 機械が 1 台。provider が 1 つ | 2 つめのモデルの endpoint。同じ breaker |
| Scoring は LLM に依存しない | **Met** | worker は、モデルのコードを読み込まない（読み込めば失敗するテストがある）。provider を切った状態で、scoring はふだんの 1.02 倍の速さだった | | |
| プロンプト、embedding、ログに、平文のカードや口座のデータがない | **Met** | 仕込んだ 410 の値を、すべての出口で探した: 見つからなかった | | |
| 役割による権限 | **Met** | すべての役割で、してはならないことを試した: 拒否され、記録された（[access-control-negative-tests.json](evidence/access-control-negative-tests.json)） | | |
| 承認され、記録される privileged action | **Met** | データベースが強制する。1 段階ずつ試した（[privileged-actions.json](evidence/privileged-actions.json)） | | |
| 通信の暗号化 | **Not built** | | すべてが 1 台の機械の上で、手元の接続で話している | すべての接続を TLS に。サービスどうしは、両側で証明書を確かめる |
| 保存の暗号化 | vault を除いて **Not built** | vault の値は AES-256-GCM で暗号化し、1 つずつトークンに結び付けてある | ノート PC のディスクは、私たちが管理するものではない | ディスク、データベース、バックアップ、object storage の、管理された暗号化 |
| カードデータについての PCI DSS の原則 | **一部 Met。評価は受けていない** | カード番号、CVV、有効期限を保存しない。権限を絞り、記録する。pipeline が scan とテストを行う | 鍵の管理を作っていない。ingestion が、トークンにする前のカード番号を見る | ゲートウェイの edge でのトークン化。HSM の中の鍵（[production-design.md](production-design.md#key-management-and-the-scope-of-card-data-rules)）。資格のある評価者による評価 |
| RBI の保管の決まり | **UNTESTED**。設計はある | | 試作はノート PC。ほかの人が試せるように配備する場合も、置くのは合成データと公開データだけ | 2 つのリージョンを、どちらもインド国内に（[production-design.md](production-design.md#two-regions-and-where-the-data-lives)） |
| DPDP Act 2023 | **一部 Met。評価は受けていない** | 役割、最小限のデータ、安全策、audit は作ってある | 本人が自分のデータを見る・直す・消すための機能は、まだない | vault の行を消すことでの消去。顧客のトークンごとの報告 |
| 完全な audit trail | **Met** | 追記だけ、ハッシュの鎖。書き換えた行は、検査で見つかる | | |
| イベントを失わない | 行ったテストでは **Met**。1 つの場合が **UNTESTED** | 負荷の下の 163,100 件、ブローカーのプロセスの kill、2 つの確定のあいだの異常終了: 失ったものなし | ブローカーは 1 台で、複製がない: ブローカーの機械そのものが失われる場合は、試していない | ブローカー 3 台。メッセージは、3 台すべてに載ってから確認する |
| Case の重複も二重の返金もない。action は idempotent | **Met** | 顧客ごとに開いている case は 1 つ（unique index）。action にはキーがあり、1 回しか動かない | | |
| 決めた alert の件数で、fraud の recall が 80% 以上 | **Met** | 学習に使っていない取引で 0.916（1 日 400 件の alert。[scoring-evaluation.json](evidence/scoring-evaluation.json)）。quality gate が使う小さいデータセットで 0.82 | データは合成: この数字が言えるのは「方法が働く」ことで、顧客の取引での値ではない | 顧客のデータで、学習と測定をやり直す |
| Evidence の完全性が 90% 以上 | **Met** | 1.00: 3,000 件の dispute のうち 3,000 件で、ラベルと一致 | reason code と evidence の決まりは、模したもので、ネットワークのものではない | ネットワークの本物の決まり |
| 15 分以内に rollback し、確認する | 8,000 件では **Met**。本番の量では **UNTESTED** | 検知から、対照と等しいデータベースになるまで 16.6 秒（[bad-release-drill.json](evidence/bad-release-drill.json)） | 修復は、履歴の全体を読み直す。ここでは数秒だが、2,500 万件の 1 日なら数時間 | 影響を受けた最初の取引の近くの、保存した状態から修復する |
| End-to-end の trace と、security の audit event | **Met** | 作って、テストしてある | | |
| リスクの metrics と dashboard | **Met** | dashboard 2 枚と alert rule 4 つが、測った数字を読む。panel のクエリはすべて、Grafana が読むときの役割で、テストの中で実行する（[ADR 0033](adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)） | alert rule は、状態を Grafana に出す。メッセージは送らない | Rule の通知先（チャットや呼び出し） |

## 2. セキュリティ要件

| 試作が届いていない所 | 理由 | いま被害を抑えているもの | 解消の計画 |
|---|---|---|---|
| **トークンの鍵と vault の鍵が、手元のファイルにある。** トークンの鍵があれば、カードの分からない 6 桁を、トークンに対して総当たりで試せる | 1 台の機械の試作には、鍵のサービスがない | ファイルは `make setup` が新しい乱数の鍵で作り、コミットされることはない（pipeline の secret scan が履歴を見ている）。リポジトリの中のカードのデータは、本物ではない | ゲートウェイの edge でのトークン化。HSM を使う key management service。鍵の入れ替え |
| **Ingestion が、トークンにする前の平文のカード番号を見る。** だから試作は、カードデータの決まりの対象範囲の中にある | 課題文が、データを平文で渡している | 値がメモリにあるのは、レコード 1 件のあいだ。エラーは値を持たない。ログは伏せ字にする | ゲートウェイが、送る前にトークンにする |
| **人は、パスワードでログインする。** 2 つめの要素も、single sign-on もない | 見本の利用者 | 15 分以内に 5 回まちがえると、ログインがロックされる。セッションはサーバー側。Cookie はスクリプトから読めない | 顧客の single sign-on |
| **Audit log の鎖が、システムの外につながれていない。** データベースの owner の役割を持つ人は、鎖の全体を、つじつまを合わせて書き直せる | データベースが 1 つ | API と worker が使う application の役割は、行を足すことしかできない | いちばん新しいハッシュを、このシステムが変えられない場所に書く |
| **Unmask に要るのは役割と理由で、2 人めの承認ではない** | 簡素にした | unmask は、人と理由つきで、すべて記録する。値は、画面から自分で消える | 値の種類によっては、2 人めの承認。件数が異常なときの知らせ |
| **アップロードされたファイルを、マルウェアの検査にかけていない** | 試作に、検査の道具がない | 先頭のバイトで判定した 3 つの形式、5 MB、dispute 1 件に 1 時間 10 個。API はファイルを開かない。intake は文字を取り出して、ファイルを消す。データのファイルは管理者だけが渡せて、受け入れる前に中身を検査する: プログラム、動く中身を持つ PDF、フォルダの外に書く圧縮ファイルは、丸ごと断る（[ADR 0037](adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md)） | intake の前に、検査の道具 |
| **コンテナのイメージを scan していない** | pipeline が scan するのは、依存とシークレット。イメージではない | 依存は版を固定し、security gate で scan する | security gate に、イメージの scan |
| **API に、全体の rate limit がない** | 必要だった所にだけ入れた | copilot は 1 人 10 分に 30 問まで。ログインはロックする。アップロードには上限がある | load balancer での rate limit |
| **氏名の検出は英語向け。** データセットでは、仕込んだ氏名は1つも残らない（苦情 10,000 のうち 0、加盟店の evidence 188 のうち 0）。分かっている氏名の各語も単独で消すようにしたあとの値。case が知らない氏名が英語以外で書かれた場合は、検出器だけが頼り | データセットの苦情は英語 | case から分かっている氏名（差出人、異議の口座名義、evidence のパックでラベルの付いた氏名）は、丸ごとと1語ずつの両方で、正確に消す。それ以外は、検出器が見つける（[text-protection-leak-rate.json](evidence/text-protection-leak-rate.json)） | 顧客が書く言語のための検出 |
| **Release の健康の検査は、尋ねられたときに動く。見張ってはいない。** 見つけるのは、alert を増やす release だけ | 訓練のために作った | 毎秒尋ねたとき、悪い release を 6 秒で見つけた | 定期的に動かす、人を呼び出す、逆向きの検査 |
| **仕込まれた脆弱性を、まだ修正していない** | 審査側の seed pack は、発表のときに渡される | scan、手順書、報告のひな形は用意してある（[docs/vuln](vuln/playbook.ja.md)） | 当日に行い、報告にまとめる |

## 3. 一部だけ満たしている機能要件

| 要件 | 足りないもの | 理由 | 計画 |
|---|---|---|---|
| 検索の metadata filter（加盟店、reason code、支払い方法、日付） | 加盟店の evidence については、4 つとも作ってある。苦情は日だけで絞り込め、ポリシーはどれでも絞り込めない | 苦情がどの dispute や加盟店のものかを、ingestion が項目として持っていない。ポリシーは、特定の加盟店のものではない | ingestion で、苦情のつながりを項目として持つ |
| Case に結び付いた記憶 | 長い会話の要約。同じ case を扱う人どうしで会話を共有するかどうか | 質問例には、直近の 4 往復で足りた | 先に、共有の決まりを顧客と決める |
| 返金・拒否・チャージバックの比率についての、加盟店のリスクの監視 | 拒否とチャージバックの比率 | 課題文の質問例は、返金について | 残りの 2 つの比率に、同じ分析 |
| 複数の agent の協調 | fraud の triage、fraud ring の調査、加盟店のリスクのそれぞれの agent: これらは、1 つの copilot の tool。作ったもの: fraud の側が A2A で知らせる、別の dispute の agent（[ADR 0039](adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)） | tool を持つ 1 つのモデルで、質問例に答えられる。agent を増やすたびに、秒数と、確かめる文が増える | 誰も待っていない長い仕事のための、tool を絞った agent（[production-design.md](production-design.md#several-agents-working-together)） |
| モデルに反論文を採点させる | 自分の試験に通る判定モデル: わざと悪くした写しより元の反論文に高い点を付けた割合は、4 種類の組で 100%、97%、90%、89%。決まりは「どの種類でも 90%」（[draft-judge.json](evidence/draft-judge.json)） | 厳密な検査（主張がすべて出典の中にあること）は作ってあり、通っている（325 のうち 325） | 指示をはっきりさせ、人が点を付けた反論文と照らし合わせる |
| カードネットワーク、銀行、payout のシステム、通知。本物の支払い処理 | すべて: 課題文が、代役でよいとしている | simulator が、行われたはずのことを記録する | 本物の接続口 |

## 4. 未検証のものを、1 つの一覧に

1. 2,500 万件の丸 1 日。
2. 1 秒 10,000 件と、その速さでの score の遅延。
3. 2 つ以上の worker、2 つ以上の partition、2 台以上のブローカー。
4. 機械そのものが失われる場合（プロセスが落ちる場合ではなく）。
5. どんな長さであれ、期間を通した可用性。
6. 本物のモデルでの同時 300 人（代役のモデルでは試した）。加盟店 4 万。alert の種類 120。週 6,000 件の dispute。
7. 本物のモデルでの、負荷の下の copilot（測ったのは 20 回答を 2 回）。
8. 本番の量での rollback。
9. 2 つのリージョンについてのすべて。
10. [production-design.md](production-design.md) に書いたことのすべて。
11. 3 分より長い実行: メモリや表がゆっくり増える問題は、見えていない。
