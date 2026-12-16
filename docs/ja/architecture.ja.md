# アーキテクチャ: 試作、本番の目標、その違い

[English](../architecture.md) の日本語版です。内容は同じです。技術用語と業務用語は、課題文の英語のまま書き、初めて出るところで一言だけ説明します。図も日本語版です（部品の名前は、本文と同じ英語のまま）。

顧客の技術・セキュリティ・運用のチームに向けた文書です。いま作ってあって動くもの、本番のシステムの姿、その 2 つの違いを書きます。測った数字には証拠へのリンクを、設計の選択には決定の記録（[docs/adr](../adr/README.md)）へのリンクを付けています。作らなかったものの設計は [production-design.md](../more/production-design.md) にあります。

## 1. このシステムがすること

決済ゲートウェイのリスク運用チームは、6 種類のデータを行き来しながら、不正の alert（疑わしい取引の知らせ）、カードネットワークからの dispute（支払いへの異議申し立て。チャージバック）、加盟店のリスクを扱っています。このシステムは、それらのデータを受け取り、機密の値を入口ですべて保護し、取引 1 件ごとに scoring（不正の疑いの点数付け）を行い、alert を case（調査の単位）にまとめ、case を fraud ring（つながった不正の集団）にまとめます。dispute の期限と evidence（証拠の書類）を追い、出典つきの反論文を下書きし、アナリストの質問に記録から答えます。privileged action（承認が要る操作。payout hold = 支払いの保留、返金、加盟店の停止）は、人が提案し、人が承認します。システムが自分で実行することはありません。

次の 4 つの原則が、ほかのすべてを決めています。

1. **機密の値は、ingestion（データの取り込み）のときに 1 回だけ保護し、その先には平文を置かない**（[ADR 0007](../adr/0007-keyed-hash-tokens-and-vault.md)）。
2. **scoring は、言語モデルを待たない。読み込みさえしない**（[ADR 0002](../adr/0002-modular-monolith-two-processes.md)）。
3. **モデルは主張を書く。コードがそれを確かめ、何を見せるかを決める。** モデルは記録を変えられない（[ADR 0015](../adr/0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.md)、[ADR 0019](../adr/0019-copilot-tools-inside-the-gateway-statements-checked-drafts-only.md)）。
4. **権限の検査は 1 か所で行い、データベースが強制できることは、データベースに強制させる**（[ADR 0016](../adr/0016-access-checked-in-one-place-append-only-audit-log-gated-unmask.md)、[ADR 0017](../adr/0017-privileged-actions-as-state-transitions-enforced-in-the-database.md)）。

## 2. 試作の構成（作ってあるもの）

![試作の構成](../images/architecture-prototype.ja.svg)

図の読み方: 実線はデータの流れ、破線は「ファイルの受け渡し」「索引の同期」「trace と metrics の送信」です。オレンジは、平文の機密の値に触れる唯一の場所。緑はデータの置き場所、青は私たちのプロセスです。

1 つのコードベース、数個のプロセス、3 つのデータの置き場所。すべて 1 台の機械の Docker Compose の上で動きます（[ADR 0006](../adr/0006-docker-compose-local-stack.md)）。同じ部品が、Azure の staging 環境でも動きます。pipeline が、gate を通った release をそこに配備します（[ADR 0036](../adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md)）: console つきの API、intake、event stream、scoring worker、dispute の agent、2 つのデータの置き場所、そしてログインの要る dashboard（[ADR 0043](../adr/0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.md)）。

| 部品 | すること | コード | 決定 |
|---|---|---|---|
| Ingestion | CSV、XML、JSON Lines、メール、PDF、スキャン画像を読む。すべての項目を、宣言した決まりどおりに保護する。取引は event stream に出し、それ以外はデータベースに書く。2 回流しても、何も増えない | [ingestion/](../../src/riskcopilot/ingestion/)、[protection/](../../src/riskcopilot/protection/) | [0007](../adr/0007-keyed-hash-tokens-and-vault.md)、[0008](../adr/0008-presidio-for-names-rules-for-the-rest.md)、[0009](../adr/0009-psycopg-sql-migrations-two-roles.md)、[0011](../adr/0011-reading-documents-pdf-tables-and-strict-ocr.md) |
| Event stream | 保護した取引のイベントを、ingestion から worker へ運ぶ。ブローカーがメッセージを受け取ったと確認してから、ingestion は先へ進む | Redpanda（Kafka のプロトコル）、[stream/](../../src/riskcopilot/stream/) | [0004](../adr/0004-redpanda-event-stream.md)、[0010](../adr/0010-stream-first-transactions-idempotent-worker.md) |
| Scoring worker | 取引を 1 回だけ保存し、ルールとロジスティック回帰で scoring し、alert を出し、顧客ごとに case を 1 つ開き、fraud ring を見つける。先にデータベースを確定し、次に stream の位置を確定する | [worker.py](../../src/riskcopilot/worker.py)、[scoring/](../../src/riskcopilot/scoring/)、[correlation/](../../src/riskcopilot/correlation/) | [0010](../adr/0010-stream-first-transactions-idempotent-worker.md)、[0012](../adr/0012-logistic-regression-with-rules-and-alert-threshold.md)、[0013](../adr/0013-cases-and-rings-through-conspicuous-links.md) |
| Intake | console で渡されたものを読む、別のプロセス: 加盟店の evidence、アナリストが case に添付したファイル、管理者が渡したデータのファイル。データのファイルは、中身を検査してから受け入れ、取り込み、scoring する。文字は、ingestion した文書と同じように保護し、平文のファイルは消す | [ingestion/intake.py](../../src/riskcopilot/ingestion/intake.py)、[receiving/](../../src/riskcopilot/receiving/)、[inspection/](../../src/riskcopilot/inspection/) | [0026](../adr/0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.md)、[0037](../adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md)、[0040](../adr/0040-an-administrator-hands-source-files-over-in-the-console.md) |
| Dispute の agent | 別のサービス。case が fraud として閉じられると、fraud の側が A2A で知らせる。その顧客の開いている dispute に finding（分かったこと）を記録し、ネットワーク自身が fraud と呼ぶ dispute の反論文を止める。それ以外の dispute については、その fraud が何を意味するかをモデルに尋ね、主張を 1 つずつ出典と突き合わせる | [agents/](../../src/riskcopilot/agents/) | [0039](../adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md) |
| Indexer と検索 | 文書を chunk（小さな断片）に切り、手元のモデルで embedding（文の意味を表す数値の列）にし、全文検索とベクトル検索の結果を合わせる | [retrieval/](../../src/riskcopilot/retrieval/) | [0014](../adr/0014-hybrid-search-local-embeddings-vectors-without-text.md) |
| API | セッション、権限の検査、キュー、承認の workflow、dispute の下書き、copilot、unmask（マスクの解除） | [api/](../../src/riskcopilot/api/)、[access/](../../src/riskcopilot/access/)、[actions/](../../src/riskcopilot/actions/)、[disputes/](../../src/riskcopilot/disputes/)、[copilot/](../../src/riskcopilot/copilot/) | [0016](../adr/0016-access-checked-in-one-place-append-only-audit-log-gated-unmask.md)、[0017](../adr/0017-privileged-actions-as-state-transitions-enforced-in-the-database.md)、[0018](../adr/0018-server-side-sessions-one-json-api-refund-analysis-by-code.md)、[0019](../adr/0019-copilot-tools-inside-the-gateway-statements-checked-drafts-only.md) |
| LLM gateway | モデルを呼ぶ唯一のコード。出ていく文と戻ってきた文に機密の形がないかを調べ、すべての呼び出しを記録し、失敗し続ける provider を呼ぶのをやめる | [llm/gateway.py](../../src/riskcopilot/llm/gateway.py) | [0015](../adr/0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.md)、[0023](../adr/0023-failures-injected-into-the-real-services-a-breaker-in-front-of-the-model.md) |
| Console | 1 枚の静的なページ。文字だけから組み立て、例外のない content policy の下で動く。画面の言葉は、1 つの表から英語か日本語にする。記録は、保存したまま見せる。概要の画面がリスクの数字を見せ、数字は 5 秒ごとにサーバーに合わせる | [console/](../../src/riskcopilot/console/) | [0020](../adr/0020-console-as-a-static-page-built-from-text-only.md)、[0034](../adr/0034-risk-numbers-are-shown-in-the-console-and-grafana-is-for-running-the-service.md)、[0038](../adr/0038-the-console-speaks-two-languages-from-one-table-and-the-records-stay-as-stored.md) |
| PostgreSQL | 記録の正本: 取引、score、alert、case、fraud ring、dispute、文書、ハッシュの鎖でつないだ audit log、vault（暗号化した値の置き場所）、セッション、action。役割は 2 つ: owner は migration と ingestion を行い、application は読むことと足すことだけができる | [db/migrations/](../../src/riskcopilot/db/migrations/) | [0003](../adr/0003-postgresql-system-of-record.md)、[0009](../adr/0009-psycopg-sql-migrations-two-roles.md) |
| Qdrant | ベクトルと chunk の ID。文字は入れない | | [0014](../adr/0014-hybrid-search-local-embeddings-vectors-without-text.md) |
| Trace | span（処理の 1 区間の記録）は、すべて 1 つのモジュールで作る。そのモジュールは、一覧にある属性しか外に出さない。Phoenix で見る | [tracing.py](../../src/riskcopilot/tracing.py) | [0022](../adr/0022-traces-through-one-module-with-an-allowlist-viewer-chosen-by-running-two.md) |
| Pipeline | 3 つの gate（functional、security、quality）が並んで動く。release は部品の一覧（manifest）で、3 つとも通ったときだけ作られ、どのプロセスも起動のときに自分と照らし合わせる。通った release は staging に配備する | [.github/workflows/ci.yml](../../.github/workflows/ci.yml)、[release/](../../src/riskcopilot/release/) | [0021](../adr/0021-release-manifest-three-gates-scanners-chosen-by-measurement.md)、[0027](../adr/0027-the-pipeline-runs-what-a-change-needs-measured-from-the-last-release.md)、[0036](../adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md) |
| Metrics、dashboard、drift | 数字の出どころは 2 つ: 読み取り専用の役割が見るデータベースの view と、Prometheus。Grafana の dashboard 2 枚と alert rule 4 つは、すべてファイルから作る。不正モデルの drift（性能の変化）は、case を閉じたときの outcome から見張る | [monitoring/](../../src/riskcopilot/monitoring/)、[ops/grafana/](../../ops/grafana/) | [0032](../adr/0032-monitoring-numbers-come-from-two-places-and-a-dashboard-reads-through-views.md)、[0033](../adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)、[0035](../adr/0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md) |

### 部品は、どうつながっているか

**取引 1 件の流れ。** ファイルか stream のデータが ingestion に届きます。clear zone（平文を扱う区画）の中で、項目ごとに、宣言した決まりに従って「残す・捨てる・トークンにする・マスクする」を行います。決まりのない項目があれば、そのレコードは止まります。保護したイベントは、顧客をキーにして stream に出ます。worker がそれを読み、メモリに持っている履歴から scoring し、1 つのデータベースのトランザクションの中で、取引・score・（あれば）alert・その alert が属する case を保存します。そのあとで、stream 上の自分の位置を確定します。同じメッセージが 2 回届いても、保存済みの行が見つかるので飛ばされます。顧客どうしを目立つ形でつなぐ alert（共有された端末、共有された受け取り口座）は、fraud ring を作るか、広げます。

**Dispute 1 件の流れ。** チャージバックのファイルを ingestion します。期限は、カードネットワーク自身のタイムゾーンで計算して追います。evidence はファイルとして届きます（ingestion を通るか、加盟店がアップロードする）。読んで、保護して、dispute に結び付けます。その reason code（dispute の理由の区分）に必要な evidence がそろっているかは、コードが判定します。そろっている dispute について、モデルに「出典つきの主張」を書かせます。コードが主張を 1 つずつ出典と突き合わせ、通ったものだけで反論文を組み立てます。アナリストがそれを読みます。どこにも送信はしません。

**Fraud として閉じた case の流れ。** アナリストが case を閉じます。同じデータベースのトランザクションの中で、dispute の agent あてのメッセージを書きます。中身は ID だけです。スレッドが、agent の署名つきのカードを確かめてから、A2A で送ります。agent は、メッセージではなくデータベースを信じます。finding を記録するのは、fraud として閉じた case について、その顧客の開いている dispute にだけです。dispute の画面には、fraud の側が見つけたことが出ます。ネットワークが fraud と呼ぶ dispute には、反論文を作りません（[ADR 0039](../adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)）。

**渡されたファイルの流れ。** 管理者が、console でデータのファイルを渡します。API は開かないまま置きます。intake が、中身から何のファイルかを判定します。危険なファイル（プログラム、動く中身を持つ PDF、フォルダの外に書く圧縮ファイル）は丸ごと断り、行は理由を付けて 1 行ずつ止め、残りを ingestion に渡します。取引は同じ回で scoring し、苦情と policy は検索できるようになり、ファイルは消します。報告に入るのは件数と種類だけで、値は入りません（[ADR 0037](../adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md)、[ADR 0040](../adr/0040-an-administrator-hands-source-files-over-in-the-console.md)）。

**質問 1 件の流れ。** 人が copilot に尋ねます。カードのデータを求める質問には、モデルを呼ぶ前に、コードが答えます。それ以外では、まずコードが、質問が明らかに必要とする読み取り専用の tool を実行します（[ADR 0041](../adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)）。モデルは、さらに tool を呼べます。tool は、その人として動き、その人が見てよいものだけを返します。答えの文は 1 つずつ、挙げた tool の結果と突き合わせます。成り立たない文は「落とした文」として見せます。copilot は、反論文の下書きと、privileged action の下書きを用意できます。承認も、実行も、変更もできません。

**Privileged action 1 件の流れ。** 人が提案します。その人に提案の権限があるか、金額が 1 人の承認で足りるか 2 人要るかは、データベースが決めます。提案した本人が承認することは、データベースが拒否します。実行は simulator（本物の支払いシステムの代役）に対して行い、action をキーにするので、同じ依頼が 2 回来ても何も起きません。どの段階も、ハッシュの鎖でつないだ audit log の 1 行になります。

## 3. 信頼の境界と、機密データが平文で存在する場所

![信頼の境界と、機密の値が平文で存在する 5 か所](../images/trust-boundaries.ja.svg)

図の読み方: 上の帯が「私たちの管理の外」、中の帯が「平文を扱う edge」、下の帯が「保護された core」です。赤い番号 1〜5 が、機密の値が平文で存在する場所です。

区画は 3 つあります。**外側**は、私たちが管理していないものすべて: データの出どころ、人のブラウザ、モデルの provider。**Edge** は、平文の値を扱う少数のプロセス。**保護された core** はそれ以外のすべてで、持っているのは、トークン、マスク、カードの BIN（最初の 6 桁）と下 4 桁だけです。

| # | 場所 | 平文で存在するもの | いつまで | 誰が届くか | 被害を抑えるもの |
|---|---|---|---|---|---|
| 1 | 届いたままの元ファイル | 出どころが持っているものすべて。カード番号も含む | 運用者がファイルを消すまで | ingestion を実行する運用者 | このシステムの外。本番では、ゲートウェイがトークンにしてから送る（5 章） |
| 2 | Ingestion の clear zone | レコード 1 件。メモリの中 | そのレコードを解析して保護しているあいだ | ingestion のプロセス | そこで起きたエラーは、「エラーの種類と位置」だけを持つエラーに置き換える。値は持たせない（[ADR 0009](../adr/0009-psycopg-sql-migrations-two-roles.md)）。ログには、機密の形を伏せる最後の安全網がある |
| 3 | アップロードの受け取り箱 | 加盟店がアップロードしたファイル、アナリストが case に添付したファイル、管理者が渡したデータのファイル。開かないまま | intake が読むまで。読んだら消す | API（書く）、intake（読む） | API はファイルを開かない。5 MB まで、先頭のバイトで判定した 3 つの形式だけ、dispute 1 件につき 1 時間 10 個まで（[ADR 0026](../adr/0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.md)）。データのファイルは管理者だけ、1 時間 30 個まで（[ADR 0040](../adr/0040-an-administrator-hands-source-files-over-in-the-console.md)） |
| 4 | Vault | 氏名、連絡先、住所、銀行口座、UPI や wallet の ID。AES-256-GCM の暗号文として | 記録を保持するあいだ | 鍵を渡すのは API と ingestion だけ。scoring worker には渡さない | 値は 1 つずつ、データベースの関門を通して読む。関門は、その人の役割を確かめ、何かを返す前に audit log の行を書く（[ADR 0016](../adr/0016-access-checked-in-one-place-append-only-audit-log-gated-unmask.md)） |
| 5 | 人の画面 | unmask した値 1 つ | 数秒。console が自分で消す | 権限のある人 | 誰が・どの値のトークンを・どんな理由で見たかを、security event として記録する（[ADR 0020](../adr/0020-console-as-a-static-page-built-from-text-only.md)） |

**どこにも、どんな形でも保存しないもの**: カード番号の全桁、CVV、カードの有効期限、端末の fingerprint、IP アドレス。カードは、トークンと、BIN と下 4 桁で表します。持っていないものは漏らせません。全桁を求める依頼は、返すものがないので失敗します。

**平文が決して入らない場所**。既知の値を仕込んで、すべての出口で探すテストで確かめています（[access-control-negative-tests.json](../evidence/access-control-negative-tests.json)、[search-index-leak-check.json](../evidence/search-index-leak-check.json)、[draft-evaluation.json](../evidence/draft-evaluation.json)、[tracing.json](../evidence/tracing.json)）: event stream、表、検索の索引とベクトル、プロンプトとモデルの答え、ログ、trace、チャット。

**境界を越える場所と、そこでの検査:**

| 越える場所 | 検査 |
|---|---|
| ブラウザから API へ | サーバー側のセッション。Cookie は、スクリプトから読めず、ほかのサイトからは送れない。何かを変えるリクエストには、私たち自身のページだけが付けるヘッダーが要る。権限の検査は 1 つで、呼び出しのたびに、その人の役割をデータベースから読む |
| API からモデルの provider へ | gateway が、出ていく文に機密の形がないかを調べ、あれば呼び出しを止める。文書から来た文は「データ」として囲う。戻ってきた答えも、使う前に同じように調べる |
| 加盟店のファイルからシステムへ | 開かないまま受け取る。読むのは別のプロセスで、セッションにも API にも届かない。文字は、ingestion した文書と同じように保護する。中に見つかった指示は取り除いて記録する |
| 渡されたデータのファイルからシステムへ | 管理者だけ。開かないまま受け取る。受け入れる前に、中身を検査する: 危険なファイルは丸ごと断り、行は理由を付けて止め、平文のカード番号は入るときにトークンにする（[ADR 0037](../adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md)） |
| Fraud の側から dispute の agent へ | 送る前に、agent の署名つきのカードを確かめる。メッセージごとに token。メッセージの中身は ID だけで、agent はそれをデータベースと照らし合わせる（[ADR 0039](../adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)） |
| Release から、動くプロセスへ | プロセスは、自分のコード・モデル・ルールを manifest と比べ、違っていれば起動しない |

## 4. 容量: 課題文の数字は、機械とバイトで言うと何か

課題文の入力: 1 日 2,500 万件の取引、ピークは 1 秒 10,000 件、加盟店 4 万、dispute は週 6,000 件、同時に 300 人のアナリスト。単位の値は試作で測ったもので、合計はそこから計算しています。

| 量 | 測った単位の値 | 課題文の規模では |
|---|---|---|
| 平均の速さ | | 25,000,000 ÷ 86,400 = **1 秒 289 件**。ピークはその 35 倍 |
| Stream | 届いたままのイベントは 0.5 KB。保護すると約 0.9 KB | 1 日 22 GB。3 つの複製を 7 日保持すると、**約 470 GB**。ピークでは 1 秒に 9 MB が届く |
| データベースの行 | 取引 1 件（score、alert、case を含む）で 1.2 KB（53,500 件で 64 MB。[load-test.json](../evidence/load-test.json)） | **1 日 30 GB**、1 か月 0.9 TB。だから、表を日ごとに分割し、データベースには 90 日分（2.7 TB）、それより古い日は object storage にファイルとして置く |
| Scoring worker | worker 1 つで、1 秒 800〜1,050 件を保存して scoring する。限界を決めているのは CPU ではなく、データベースとの往復（[evidence-pack.md](../evidence-pack.md)） | 平均には worker 1 つで足りる。**ピークには、測った値で 10〜13 個。24 の partition と worker を計画**（測った中で最も遅い速さでも P99 を 100 ms 以内に収め、ピークの最中に worker が 1 つ落ちてもよいように。[試算](../evidence-pack.md#estimate-the-p99-at-the-production-peak-not-measured)） |
| Scoring そのもの | score 1 つに 0.02 ms（[scoring-latency.json](../evidence/scoring-latency.json)） | どの速さでも、CPU は限界にならない。限界は、データベースとの往復と、共有する履歴 |
| Score の遅延 | ノート PC 1 台、1 秒 289 件で P99 が 49 ms | 100 ms の目標は、1 台の機械で平均の速さなら満たす。ピークでは、[戦略](../evidence-pack.md#the-way-to-10000-transactions-a-second-with-a-score-in-100-ms-p99) の 1〜4 しだい |
| Dispute と evidence | evidence のある dispute 1 件にファイル 2.1 個、文書 1 つに chunk 2.8 個、ベクトル 1 つ 1.5 KB | 週 6,000 件は年 31 万件。ファイル約 65 万個、chunk 180 万個で、**ベクトルは年 3 GB**。検索は、規模の問題にならない |
| 反論文 | 1 通につき入力 1,923 トークン、出力 956 トークン。中央値 4.8 秒、定価で 0.0007 ドル（[draft-evaluation.json](../evidence/draft-evaluation.json)） | 週 6,000 通で、**週に約 4 ドル** |
| Copilot の答え | 1 つの答えに入力 3,000〜7,000 トークンほど、0.0007 ドル（[copilot-sample-questions.json](../evidence/copilot-sample-questions.json)）。質問に必要な tool をモデルより先に動かすようにしてから、中央値 3.7 秒（[load-test.json](../evidence/load-test.json)、[ADR 0041](../adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)） | 300 人が 1 日 40 問で 12,000 回答、**1 日約 8 ドル**。モデルの費用は、アナリスト 1 人の 1 時間に比べて小さい。制約になるのは、費用ではなく時間 |
| API | 同時 50 人で、1 秒 17 リクエスト、失敗なし。プロセス 1 つ、データベースの接続 40 本（[evidence-pack.md](../evidence-pack.md)） | 300 人: モデルを待つあいだ接続を返すようにしてから、プロセス 1 つ・接続 40 本で、失敗なし（[ADR 0042](../adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)）。可用性のために 2 つ以上 |

トークンの値段は、測った日の provider の定価で、変わります。トークンの数は、私たちが測った値です。

## 5. 本番の目標

![本番の目標の構成](../images/architecture-production.ja.svg)

図の読み方: 紫は、試作にはないもの。それ以外は、試作では 1 つだけ存在しています。

本番のシステムは、同じ設計のまま、部品を増やし、冗長にし、インド国内に置いたものです。

- **トークン化を、ゲートウェイの edge に移す。** いまは、カード番号が最後に見える場所が ingestion です。本番では、ゲートウェイ自身のトークン化のサービス（鍵は HSM = 鍵を外に出さない専用の装置の中）が、このシステムにトークンだけを渡します。clear zone がこのシステムから出ていき、カードデータの規制の対象範囲の大半も一緒に出ていきます（[production-design.md](../more/production-design.md#key-management-and-the-scope-of-card-data-rules)）。
- **Event stream はブローカー 3 台。** メッセージは、3 台すべてに載ってから「受け取った」と確認します。partition は 24 で、いまと同じく顧客をキーにします（[試算](../evidence-pack.md#estimate-the-p99-at-the-production-peak-not-measured)）。
- **Worker の集まり。** partition ごとに 1 つ。待っているイベントの数で、増やしたり減らしたりします。scoring に要る履歴は、各 worker のメモリから、共有の置き場所に移します。
- **データベースは高可用。** 別の zone に待機系、console 用の読み取りの複製、日ごとに分割した表。
- **Evidence のファイルは object storage へ。** 暗号化し、版を残します。いまはフォルダです。
- **API は、状態を持たないインスタンスを複数。** load balancer と web application firewall の後ろに置きます。セッションは、すでにデータベースにあります。
- **人は、顧客の single sign-on でログインする。** 役割は、顧客のディレクトリから来ます。
- **鍵は key management service に置く。** 定期的に入れ替え、1 人では使えないようにします。
- **モデルは、リージョン内の endpoint で呼ぶ。** 同じ gateway と breaker（失敗が続くと呼ぶのをやめる仕組み）を通します。
- **Observability（システムの中を外から見えるようにする仕組み）を 1 つにまとめる。** trace、metrics、audit event を受け取り、dashboard を見せ、人を呼び出します。
- **インド国内の 2 つのリージョン。** 両方が処理を受け持ちます。支払いのデータは、国の外に出ません（[production-design.md](../more/production-design.md#two-regions-and-where-the-data-lives)）。

## 6. 違いの一覧

| 観点 | 試作 | 本番 | 印 |
|---|---|---|---|
| 動く場所 | ノート PC 1 台、Docker Compose | インドの 2 リージョン、それぞれ 3 つの zone | **違う** |
| ほかの人が使えるか | 使える: Azure の staging 環境。ログインが必要（[ADR 0036](../adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md)） | 使える | **広げる** |
| 平文のカード番号 | ingestion が見て、そこで消える | このシステムには届かない。ゲートウェイがトークンにする | **違う** |
| 値の保護 | 鍵つきハッシュのトークン、マスク、暗号化した vault、自由記述はルールと氏名の検出 | 同じ | 同じ |
| 鍵 | 手元の `.env` に 2 つ。`make setup` が生成 | HSM を使う key management service、入れ替え、権限の分離 | **違う** |
| Event stream | ブローカー 1 台、partition 1 つ、複製なし | ブローカー 3 台、partition 24、複製 3 つ | **増やす** |
| Scoring worker | プロセス 1 つ。履歴はメモリにあり、起動のときにデータベースから作り直す | partition ごとに 1 つ。履歴は共有の置き場所 | **増やす。共有の履歴は新規** |
| Score の確定 | scoring から 20 ms 以内。文は 1 つずつ送る | 同じ上限。文をまとめて送る。score は、保存の前に配る | **変える** |
| データベース | 1 台。複製なし、分割なし | 待機系、読み取りの複製、日ごとの分割、古い日は object storage | **増やす** |
| Evidence のファイル | 手元のフォルダ | object storage | **置き換える** |
| 渡されるファイル | 管理者が、console でデータのファイルを渡す。受け入れる前に検査する（[ADR 0040](../adr/0040-an-administrator-hands-source-files-over-in-the-console.md)） | 同じ検査を、本物のデータの入口の前に置く。マルウェアの検査 | 同じ。追加 1 つ |
| 検索 | 全文とベクトルを合わせる。embedding のモデルは手元 | 同じ。ベクトルの置き場所は複製する | 同じ |
| モデルの呼び出し | gateway は 1 つ。出入りを検査、breaker、呼び出しを記録 | 同じ。リージョン内の endpoint へ | 同じ |
| Copilot | 読み取り専用の tool、文の検査、下書きだけ。質問が明らかに必要とする tool を先に動かし、モデルを待つあいだはデータベースの接続を返す（[ADR 0041](../adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)、[ADR 0042](../adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)） | 同じ | 同じ |
| ログイン | 見本の利用者のパスワード、サーバー側のセッション | single sign-on。セッションは同じ | **置き換える** |
| 権限の検査と audit | 検査は 1 つ、呼び出しのたびに役割を読む。追記だけの log とハッシュの鎖 | 同じ。鎖の先頭を、このシステムが変えられない場所にも書く | 同じ。追加 1 つ |
| Privileged action | データベースが強制する workflow。実行は simulator に対して | 同じ workflow。実行は、ゲートウェイの本物の payout と返金のサービスに対して | **simulator は代役** |
| カードネットワーク、銀行、通知 | フォルダからファイルを読む。どこにも送らない | ネットワークと銀行との接続 | **代役** |
| 通信の暗号化 | 1 台の中の平文の接続 | すべて TLS。サービスどうしは相互に証明書を確かめる | **違う。作っていない** |
| 保存の暗号化 | vault の値だけ | vault の値に加えて、すべてのディスクとバックアップ | **違う。作っていない** |
| Pipeline | 3 つの gate、manifest、検査されるイメージ、そのイメージの staging への配備 | 同じ。そのあと staging、次に本番（最初は取引の一部だけ） | **広げる** |
| Release の健康 | 尋ねられたときに動く検査（[ADR 0029](../adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md)） | 同じ検査を定期的に動かし、人を呼び出す | **広げる** |
| Trace | 作ってある。見る画面は 1 つ | 同じ span を observability の仕組みへ | 同じ |
| Metrics と dashboard | アプリの横に Prometheus と Grafana: dashboard 2 枚と alert rule 4 つ（[ADR 0033](../adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)） | 同じ数字を observability の仕組みに入れ、人を呼び出す | **広げる** |
| 不正モデルの drift | Outcome からの precision、確定したチャージバックからの recall、スコアの散らばり方を、週ごとに（[ADR 0035](../adr/0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md)） | 同じものを定期的に、特徴量ごとに動かし、再学習の作業を起こす | **広げる** |
| 複数の agent | fraud の側が、別の dispute の agent に A2A で知らせ、その agent がモデルで判断する（[ADR 0039](../adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)）。triage、fraud ring の調査、加盟店のリスクは、1 つの copilot の tool | 誰も待っていない長い仕事のための、tool を絞った agent（[production-design.md](../more/production-design.md#several-agents-working-together)） | **一部を作った** |
| 反論文の判定モデル、学習への feedback | 2 つ目のモデルが反論文に点を付ける。わざと悪くした反論文で試した結果、自分の決まりではまだ使えない（[draft-judge.json](../evidence/draft-judge.json)）。outcome は記録している。そこからの再学習はしていない | [production-design.md](../more/production-design.md#analysts-decisions-back-into-training) に設計 | **判定モデルは測った。残りは設計のみ** |

## 7. 非機能要件ごとに、設計がどう満たすか

「検証」の列は、実際に測ったことだけを書いています。測っていない設計は、結果ではありません。満たしていないもの・検証していないものの全体の一覧（理由と計画つき）は、例外の文書にまとめます。

| 要件 | 設計がどう満たすか | 検証 |
|---|---|---|
| 1 日 2,500 万件、ピーク 1 秒 10,000 件 | partition と、それぞれの worker。書き込みをまとめる。score を保存の前に配る | 平均の速さ（1 秒 289 件）を、ノート PC で 3 分間保った。**ピークは未検証** |
| Score は 100 ms 以内（P99） | scoring は 0.02 ms。確定は 20 ms が上限 | 1 台の機械、1 秒 289 件で P99 49 ms。**ピークでは未検証** |
| 最初の alert から 30 秒以内に case | case は、alert と同じデータベースのトランザクションの中で開く | 一定の負荷で最大 112 ms。worker 1 つの限界を超える急増で 17 秒 |
| Copilot の答えは 8 秒以内（P95） | ほとんどすべてが、モデルの時間。そのため、質問が明らかに必要とする道具を、モデルに尋ねる前に実行する（[ADR 0041](../adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)） | **1 回の測定で満たした**: 20 回答で 5.3 秒（前は 9.6 秒と 11.5 秒） |
| 加盟店 4 万、alert の種類 120 以上、dispute 週 6,000 件、アナリスト 300 人 | 設計の中に、加盟店ごとのものはない。検索と反論文は、この規模では小さい（4 章） | 同時 300 人を、代役のモデルとプロセス 1 つで試した: 失敗なし。**加盟店 4 万と alert の種類 120 は未検証** |
| Scoring 99.99%、copilot 99.9% | scoring の経路に、1 つしかないものを置かない。scoring は、モデルにもベクトルの置き場所にも頼らない | ブローカー、モデルの provider、ベクトルの置き場所の障害を起こして試した（[failure-drills.json](../evidence/failure-drills.json)）。**長い期間での可用性は未検証** |
| Scoring は LLM に依存しない | worker は、モデルのコードを読み込まない。読み込んだら失敗するテストがある | provider を切った状態で、scoring はふだんの 1.02 倍の速さだった |
| プロンプト、embedding、ログに、平文のカードや口座のデータがない | ingestion での保護。出口ごとに最後の検査 | 仕込んだ値を、すべての出口で探した: 見つからなかった |
| 役割による権限。承認され、記録される privileged action | 検査は 1 つ。workflow はデータベースが強制する | 役割ごと、段階ごとの negative test（[access-control-negative-tests.json](../evidence/access-control-negative-tests.json)、[privileged-actions.json](../evidence/privileged-actions.json)） |
| 通信と保存の暗号化 | 本番では TLS とディスクの暗号化。いまは vault の値を暗号化 | **作って検証してあるのは、vault の暗号化だけ** |
| PCI DSS の原則、RBI の保管の決まり、DPDP Act 2023 | 5 章と [production-design.md](../more/production-design.md#rules-for-payment-and-personal-data) | **原則への対応づけであって、適合の評価ではない** |
| 完全な audit trail | 追記だけの log。行ごとに、前の行と合わせてハッシュを取る | 検証済み。行を書き換えた場合も含む |
| イベントを失わない。case の重複も二重の返金もない。action は idempotent（何度実行しても結果が同じ） | 先にデータベース、次に stream。顧客ごとに開いている case は 1 つ（unique index）。action にはキーがある | 負荷の下の 163,100 件、ブローカーの kill、2 つの確定のあいだでの異常終了: 失ったものも、二重になったものもなかった |
| 決めた alert の件数で recall 80%。evidence の完全性 90% | ルールと、件数から決めたしきい値つきのモデル。完全性はコードが判定 | 学習に使っていない取引で recall 0.916。ラベルつきのデータで完全性 1.00 |
| 15 分以内に rollback し、確認する | 前の manifest で起動する。悪い release が scoring したものを計算し直す。対照と比べる | 8,000 件で 16.6 秒（[bad-release-drill.json](../evidence/bad-release-drill.json)）。**本番の量では未検証** |
| Trace、audit event、リスクの metrics、dashboard | tracing のモジュールは 1 つ。audit と security の event はデータベースにある | trace、audit event、metrics、2 枚の dashboard は、作って検証してある |
