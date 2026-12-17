# PaySentry Copilot

[English](../../README.md) の日本語版です。内容は同じです。技術用語と業務用語は、課題文の英語のまま書き、初めて出るところで一言だけ説明します。コマンドとリンク先のファイルは、英語版と同じものです。

**Evidence-backed Fraud Detection & Dispute Resolution**

Prodapt の Forward Deployed Engineer（FDE）研修のキャップストーンです。決済ゲートウェイのリスク運用チームのための copilot の試作です。6 種類のデータを受け取り、機密の値を入口ですべて保護し、取引に scoring（不正の疑いの点数付け）を行い、alert（疑わしい取引の知らせ）を case（調査の単位）と fraud ring（つながった不正の集団）にまとめます。dispute（支払いへの異議申し立て。チャージバック）の期限と evidence（証拠の書類）を追い、出典つきの反論文を下書きし、アナリストの質問に記録から答えます。privileged action（承認が要る操作）は、人が提案し、人が承認します。システムが自分で実行することはありません。

- このリポジトリのデータは、すべて合成か公開のものです。本物の顧客データはありません。
- シークレットは commit しません。設定は環境変数から読みます。`make setup` が、git の対象外の `.env` を手元に作ります。
- Docker Compose で 1 台の機械の上で動きます。pipeline が配備する [Azure の staging 環境](#配備してある環境)でも動きます。それが課題文の要件ごとに何を意味するかは、[exceptions.ja.md](exceptions.ja.md)（[English](../exceptions.md)）に書いてあります。

## どこから読むか

課題文が求める文書を、課題文の順に並べます。アーキテクチャと、主な 8 つの決定から読んでください。

| 課題文が求めるもの | 文書 |
|---|---|
| アーキテクチャ: 本番の目標と試作、その違い、信頼の境界、機密のデータが平文になる場所 | [architecture.ja.md](architecture.ja.md)（[English](../architecture.md)） |
| Architecture Decision Records（設計の決定の記録） | [adr/](adr/README.md)（[English](../adr/README.md)）: 45 本。[主な 8 本](adr/README.md#まず読む-8-本)から |
| 試作と本番の範囲 | [scope.ja.md](scope.ja.md)（[English](../scope.md)） |
| リリースノート | [release-notes.ja.md](release-notes.ja.md)（[English](../release-notes.md)） |
| 残存リスクの一覧 | [risks.ja.md](risks.ja.md)（[English](../risks.md)） |
| 例外と制限。試していない NFR（非機能要件）には印を付ける | [exceptions.ja.md](exceptions.ja.md)（[English](../exceptions.md)） |
| 証拠一式: テストの報告、pipeline の実行、脆弱性の報告、negative test、負荷と障害の試験、復旧の訓練 | [evidence-pack.ja.md](evidence-pack.ja.md)（[English](../evidence-pack.md)） |
| README: セットアップ、システムとテストの動かし方、データセットの作り直し方 | このファイル |

課題文が求めていない補足は、[docs/more/](../more/) にあります。課題文の 1 行ごとの状態と証拠（[requirements.ja.md](requirements.ja.md)、[English](../more/requirements.md)）、作らなかったものの設計（[production-design.md](../more/production-design.md)、英語のみ）、このシステムの価値（[business-case.ja.md](business-case.ja.md)、[English](../more/business-case.md)）です。

## 動かす

必要なもの: [uv](https://docs.astral.sh/uv/) 0.13 以上、Compose つきの Docker、`make`。任意: スキャンした evidence の画像を読むための [Tesseract](https://github.com/tesseract-ocr/tesseract)（無いと、画像は「読めなかった」として登録されます）。`.env` の `OPENAI_API_KEY` が要るのは、copilot と、本物のモデルが書く反論文だけです。ほかのすべてと、すべてのテストは、鍵なしで動きます。

小さいデータセットはダウンロードが要りません。これを使うと、約 5 分で動くシステムになります。

```bash
make setup        # 依存を入れる。生成したシークレット（データベースのパスワード、トークンの鍵、vault の鍵、デモのパスワード）で .env を作る
make data-small   # 小さいデータセットを作る（取引 6,000 件と、それに付くものすべて）
make ingest       # PostgreSQL と Redpanda を起動し、表を作り、すべてのデータを保護して取り込む
make worker       # stream で待っている取引を保存して scoring する。alert を出し、case を開き、ring を見つける
make index        # Qdrant を起動する。文書を chunk に切り、検索の索引を作る
uv run python -m riskcopilot.access seed-demo-users      # 役割つきのデモユーザー 11 人
uv run python -m riskcopilot.access set-demo-passwords   # .env の DEMO_USER_PASSWORD でログインできるようにする
make console      # API とアナリストの console。http://127.0.0.1:8000
```

`u-analyst-1`（または `u-approver1-1`、`u-approver2-1`、`u-support-1`、`u-merchant-20431`、`u-compliance-1`、`u-admin-1`）で、`.env` の `DEMO_USER_PASSWORD` の値を使ってログインします。merchant user（加盟店の利用者）が evidence をアップロードするとき、アナリストが case にファイルを付けるとき、管理者がデータのファイルを渡すときは、2 つ目のターミナルで `make intake` を動かしておきます。case を不正として閉じるときは、3 つ目のターミナルで `make dispute-agent` を動かしておきます。`make demo-up` は、これらをまとめて起動します。`make down` はコンテナを止めます。データは volume に残ります。

全部のデータセット（約 93,000 件）を使うには、[データセット](#データセット)の 4 つの手順を行い、`make data-small` の代わりに `make data` を実行します。その場合、取り込みは約 4 分、最初の `make index` は約 16 分かかります。

### テストを動かす

```bash
make test       # lint のあと、すべてのテスト（約 13 分。上のコマンドが起動する 3 つのコンテナが要る）
make prepush    # 同じものに、シークレットの検査を加えたもの。つなげて使う: make prepush && git push
uv run pytest -m security                       # pipeline の gate の 1 つだけ: security
uv run pytest -m quality                        # quality gate: 測った数字の基準
uv run pytest -m "not security and not quality" # functional gate
```

pipeline（[.github/workflows/ci.yml](../../.github/workflows/ci.yml)）は、push のたびに同じ 3 つの gate を並べて動かし、3 つとも通ったときだけ release を作ります。一覧にある文書だけを変えた push では、シークレットの検査と要件の対応表の検査だけが動きます（[ADR 0027](../adr/0027-the-pipeline-runs-what-a-change-needs-measured-from-the-last-release.md)）。

### 配備してある環境

staging 環境が Azure で動いています: https://api.wonderfulbush-2099218f.centralindia.azurecontainerapps.io/ （デモユーザーでログインします。パスワードは持ち主が渡します）。中にあるのは、console つきの API、intake、event stream（Redpanda）、scoring の worker、dispute agent、PostgreSQL、Qdrant です。全部の合成データセット（取引 60,000 件）を、環境の中で保護し、scoring し、索引にしてあるので、手元の機械と同じ数字が出ます。3 つの gate を通った push は、pipeline がここに配備します。2 つの dashboard は https://grafana.wonderfulbush-2099218f.centralindia.azurecontainerapps.io/ にあります（Grafana。管理者のパスワードは持ち主が渡します）。作り方と、その理由: [ops/azure/provision.sh](../../ops/azure/provision.sh)、[ADR 0036](../adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md)、[ADR 0043](../adr/0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.md)。

### 人に見せる

上の手順でデータを一度入れたあとは、コマンド 1 つで、デモに要るものをすべて起動し、確かめ、開くアドレスを表示します。

```bash
make demo-up      # 5 つのコンテナ、console つきの API、scoring の worker、intake、dispute agent。そのあと 16 の確認
make demo-check   # すべての部品に、準備ができているかをもう一度聞く。何も変えない
make demo-down    # API と worker を止める（コンテナとデータは残る。`make down` で止まる）
```

### 数字を見る

console は英語と日本語で表示できます（切り替えは左下。記録は保存されたまま表示します）。**Overview**（case を読む人が最初に見る画面）は、直近 7 日・30 日・90 日のリスクの数字を 3 つの組で見せます。検知（alert の precision、alert の件数、false positive rate）、case（開いている件数、経過日数の中央値）、dispute（win rate、期限切れ、48 時間以内に期限）です。期間の横に、release とモデルの状態が出ます。

![Console の Overview](../images/console-overview.jpg)

**copilot** は、開いている画面の右側に重なって出るので、一覧は狭くなりません。case や dispute から開くと、何についての会話かを示し、それに合う質問を 3 つ出します。Esc で閉じます。

![Case について開いた copilot](../images/console-copilot.jpg)

**Transactions** は、scoring したすべての取引を並べます。alert にならなかった取引も含みます。score の横に band（score の帯）が出ます。カードは下 4 桁で表示します。alert になった取引には、理由が出ます。

![Scoring したすべての取引と、その 1 件の詳細](../images/console-transactions.jpg)

**dispute** では、一覧が示す内容に対して人が動きます（[ADR 0044](../adr/0044-what-people-do-about-a-disputes-missing-evidence-and-deadline-is-a-recorded-step.md)）。アナリストは、足りない evidence を加盟店に依頼します（merchant user は、その dispute の上で依頼を見ます）。残り 48 時間以下になると、チームリーダー（`u-approver1-1`）が accept（受け入れる）か contest（争う）かを決めます。期限を過ぎたあとは、チームリーダーが理由を記録し、損失は dispute の金額になります。どれも、データベースが確かめる step（記録された操作）で、誰も書き換えられません。

サービスの運用のために、Grafana の dashboard が 2 つあります。

```bash
make monitor      # Prometheus は http://127.0.0.1:9090、Grafana は http://127.0.0.1:3000
make simulate-outcomes   # 模擬のアナリストとして 1,500 件の case を閉じる。結果を数えられるようにするため
```

Grafana には、`admin` と、`.env` の `GRAFANA_ADMIN_PASSWORD` の値でログインします。フォルダー *Risk operations* に、dashboard が 2 つあります。**Risk** は、alert の件数、false positive rate、case の経過日数、dispute の win rate、期限が迫っている件数を見せます。**Operations** は、pipeline の健康、latency、エラーの割合、トークンと費用を見せます。そのライブのパネルは、`make console` と `make worker` が動いている間、動きます。alert のルール 4 つは *Alerting* の下にあります。Grafana が持つものは、すべて [ops/grafana](../../ops/grafana) のファイルから来ています。決定: [ADR 0032](../adr/0032-monitoring-numbers-come-from-two-places-and-a-dashboard-reads-through-views.md)、[ADR 0033](../adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)。

![Risk の dashboard](../images/dashboard-risk.jpg)

![Operations の dashboard](../images/dashboard-operations.jpg)

Operations の画像は、ライブのパネルに動きが出るように、取引 3,205 件のファイルを一度に渡している間に撮りました。イベントが一時的に列に並び、その待ち時間が中央のパネルに出ています。

### 訓練と負荷試験をもう一度動かす

```bash
make drills                                   # わざと起こす障害 3 つ（約 5 分。本物のモデルの呼び出し 3 回）
make load                                     # 負荷試験（約 17 分。本物のモデルの呼び出し 20 回）
make drill-release GOOD=a8fc0b0 BAD=786dc6f   # 悪い release の訓練。pipeline が作った 2 つの release を使う
```

## データセット

データセットは、保存せずに生成します。`data/` は git の対象外です。元のファイルには、決済ゲートウェイに届くときと同じように、（合成の）カード番号、CVV、名前、IP アドレスが平文で入っているからです。

1. Kaggle から PaySim をダウンロードし（[ealaxi/paysim1](https://www.kaggle.com/datasets/ealaxi/paysim1)、ログインが必要）、`data/raw/paysim/` に展開します。
2. `make fetch-loghub` を実行します。[Loghub](https://github.com/logpai/loghub) からサンプルのログ 3 つ（約 0.6 MB）を `data/raw/loghub/` にダウンロードします。
3. `make fetch-cfpb`、続けて `make cfpb-sample` を実行します。1 つ目は、CFPB の [Consumer Complaint Database Narratives Archive](https://www.consumerfinance.gov/foia-requests/foia-electronic-reading-room/cfpb-consumer-complaint-database-narratives-archive/) から月ごとのファイル 5 つ（約 90 MB）を `data/raw/cfpb/archive/` にダウンロードします。2 つ目は、その中から、narrative（本人が書いた文章）のあるクレジットカードと送金の苦情を取り出します（約 16,000 件、28 MB）。
4. `make data` を実行します。約 10 秒で `data/generated/` に書き出します。同じ seed からは、いつも同じファイルができます（`manifest.json` に、行数と SHA-256 のハッシュが並びます）。

ダウンロードなしの場合は、`make data-small` が、PaySim・Loghub・CFPB の苦情と同じ形の代役から、小さいデータセットを作ります。テストと CI はこれを使います。

Consumer Complaint Database そのものではなく archive を使う理由: CFPB は、2026 年 8 月に苦情の narrative の公開をやめました。いまのデータベース（一括の CSV と API）には、苦情ごとの分類しかありません。それまでに公開された narrative は、CFPB が上の archive に残しています。

| ファイル | 内容 |
|---|---|
| `transactions.csv`、`transactions_stream.jsonl` | 元の取引 60,000 件: 50,000 件は CSV、最新の 10,000 件は別の形の streaming JSON |
| `chargebacks_network_a.csv`、`chargebacks_network_b.xml` | 取引につながる dispute 3,000 件。2 つのカードネットワークから届く: 2,400 件は CSV（UTC、ルピー。ネットワークが 2 回送った 15 行を含む）、600 件は XML（別の項目名と reason code、インド時間、パイサ） |
| `device_gateway_logs.jsonl` | ログ 20,000 行: デバイスとゲートウェイのイベント（14,000 行、合成）と、Web サーバーとシステムのログ（6,000 行、Loghub から）。40 行のエラーは、わざとシークレットを漏らしている |
| `complaints/complaints_text.jsonl`、`complaints/eml/*.eml` | 苦情 10,000 件: 8,000 件はサポート窓口の書き出し、2,000 件はメールのファイル。CFPB の本物の narrative を、合成の顧客からのメッセージに作り替えたもの（名前、メールアドレス、電話番号は平文）。1,500 件は、こちらの取引か dispute につながる。一部には問題を仕込んである: prompt injection 25 件、CVV つきのカード番号 40 件、API キーとパスワードが入った加盟店のメール 15 件 |
| `evidence/EV-*.pdf`、`evidence/EV-*.jpg`、`evidence/uploads.csv` | 94 件の dispute のための、加盟店の evidence のファイル 200 個: 注文の確認、配達の証明、顧客のアカウントの記録、加盟店のサポートのメモ。180 個は PDF、20 個はスキャンした画像（傾きとノイズつき。OCR 用）。`uploads.csv` に、どのファイルがどの dispute のものかがある。27 組は、必要な書類がわざと足りない。加盟店のメモ 5 件には prompt injection があり、注文の確認 10 件にはカード番号がそのまま印字されている |
| `policies/POL-*.pdf`、`policies/register.csv` | 社内のリスクのポリシー 20 本（evidence の基準、期限、返金と payout hold の承認の上限、マスク、unmask、AI アシスタントの利用など）と、版と担当者の一覧 |
| `reference/merchants.csv`、`reference/reason_codes.csv` | 加盟店のプロフィール 500 件。両方のネットワークの reason code と、それぞれの回答までの日数、必要な evidence |
| `labels/` | 正解のデータ（fraud の印、ring の ID、おとり、加盟店のシナリオ、dispute ごとの本当の分類、ログのイベントの ring とシークレットの印、苦情ごとのつながり先と仕込んだもの、dispute ごとに必要な evidence と持っている evidence、evidence のファイルに印字された言葉）。評価のためだけに使う。アプリケーションは取り込まない |
| `canaries.json` | データに仕込んだ、分かっている機密の値（顧客の情報と漏れたシークレット）。漏えいのテストが、これを探す |

何が合成で、何が公開のデータセットから来ていて、どの fraud の兆候を（どのくらいの強さで）仕込んだかは、[`datagen/config.py`](../../datagen/config.py) に宣言してあります。データセットは、全部で約 93,000 件です。

evidence のひな形とポリシーの文章（原稿は [`datagen/policies/`](../../datagen/policies/)）は、開発中に LLM が書いたもので、このリポジトリに置いてあります。データセットを作るときに、モデルは呼びません。だから、何度作っても同じファイルになります。ポリシーに書いてある数字（承認の上限、しきい値、保存期間）は、[`datagen/policies.py`](../../datagen/policies.py) の 1 つの表から来ています。承認の workflow も、同じ数字を使います。

reason code は、作った小さな一覧で、実在のネットワークのコード表ではありません。Loghub の行は、作者が匿名化していない本物のログです。自由記述の中に、本物の IP アドレスとユーザー名があります。これも、`data/` を commit しない理由の 1 つです。苦情の narrative は、CFPB が公開したままの、消費者自身の言葉です。個人の情報は XXXX で消してありますが、会社名は残っています。

### 使った公開データセット

| データセット | 使い道 | 条件 |
|---|---|---|
| PaySim（[Kaggle, ealaxi/paysim1](https://www.kaggle.com/datasets/ealaxi/paysim1)） | 取引の種類、金額、fraud のラベル | Kaggle のページを参照 |
| Loghub（<https://github.com/logpai/loghub>）: Apache、OpenSSH、Linux の 2k サンプル | デバイスとゲートウェイのログの中の、システムのログの行 | 研究と学術の目的なら無料。リポジトリの URL を示し、下の論文を引用する |
| CFPB の消費者の苦情（[narratives archive](https://www.consumerfinance.gov/foia-requests/foia-electronic-reading-room/cfpb-consumer-complaint-database-narratives-archive/)）: 2026 年 4 月〜8 月 | 苦情ごとの narrative。product、issue、sub-issue | 米国の政府機関が公開したもの。CFPB のページを参照 |

Jieming Zhu, Shilin He, Pinjia He, Jinyang Liu, Michael R. Lyu. *Loghub: A Large Collection of System Log Datasets for AI-driven Log Analytics.* IEEE International Symposium on Software Reliability Engineering (ISSRE), 2023.

## スキーマ: 課題文の最小の形に加えたもの

課題文は、取引、dispute、privileged action の最小のスキーマを示し、拡張はここに書くよう求めています。最小の形の項目は、すべて、課題文の名前か、下に示す名前であります。加えたものと、その理由です。

| 記録 | 加えたもの | 理由 |
|---|---|---|
| 取引 | `txn_type`、`txn_kind`、`refund_of` | 返金は、返す元の購入を指す取引。加盟店の返金の分析に要る |
| | `upi_token`、`wallet_token`、`account_token`、`ifsc_token`、`bank_code` | 支払い手段の種類ごとにトークンを 1 つ。同じ支払い手段は、どのデータでも同じトークンになる。銀行のコードは、分析のために読めるまま残す |
| | `name_token`、`email_token`、`phone_token` | 顧客の情報をトークンにしたもの。平文の値は、暗号化して vault にある |
| | `ip_token` の横に `subnet_token` | 同じネットワークの 2 つのアドレスは、これを共有する。アドレスを保存せずに ring をつなげる方法 |
| | `device_family_token`、`email_stem_token`、`phone_block_token` | よく似たデバイス、メールアドレス、電話番号は、トークンを共有する（[ADR 0013](../adr/0013-cases-and-rings-through-conspicuous-links.md)） |
| | `beneficiary_token`、`beneficiary_ifsc_token`、`beneficiary_bank_code` | 送金の受け取り口座。mule（運び屋の口座）の ring の裏にあるつながり |
| | `channel`、`ingested_at` | ファイルで来たか stream で来たか、いつ来たか |
| | 課題文の `customer_id` は `customer_ref`、`timestamp` は `occurred_at`、`device_id`・`ip` は `device_token`・`ip_token` | 名前が、列の中身を表す: 仮名、時刻、トークン |
| Score | 独立した表: `score`、`band`、`reason_codes`、`model_score`、`model_version`、`rules_version`、`features`、`scored_at` | 課題文の `fraud_score` と `reason_codes` に加えて、どの release が、どの feature の値から score を出したか。score を説明でき、悪い release の score を見つけられる |
| Dispute | `network`、`reason_text`、`amount`、`currency`、`payment_method`、`merchant_id` | ネットワークのファイルが、dispute そのものについて言っていること |
| | `instrument_token`、`instrument_bin`、`instrument_last4`、`holder_name_token` | ネットワークが名指しするカード。ほかのカードと同じように保護する |
| | `due_at_as_received`、`responded_at`、`ingested_at` | ネットワークが書いたままの期限（1 つのネットワークはインド時間で知らせる）。こちらが回答した時刻 |
| | Evidence は、dispute の上の一覧（`evidence_refs`）ではなく、文書からつなぐ（`documents.dispute_id`） | どのファイルがどの dispute のものかを、1 か所で決める |
| Privileged action | `days`、`impact`、`rollback_plan` | 誰かが承認する前に、提案が述べるべきこと |
| | `required_approvals`、`requires_level2`、`approval_basis`、`policy_version` | この操作に承認が何人要るかと、その理由。データベースが、ポリシーの上限から決める |
| | `idempotency_key`、`execution_ref`、`acted_by`、`reverses`、`case_id` | 繰り返した依頼が何もしないように。実行をたどれるように。取り消しが、何を取り消すかを指すように |
| | `proposed_at`、`decided_at`、`executed_at`、`verified_at`、`reversed_at` | それぞれの段階が起きた時刻 |
| 新しい記録 | alert、case、ring とそのメンバーとつながり。文書と chunk。ユーザー、役割、セッション。audit log とセキュリティイベント。vault。下書きとモデルの呼び出し。会話。evidence のアップロード、case のファイル、データのファイル。fraud の側が dispute agent に伝えたことと、dispute についての finding。取り込みの実行と、はじいた記録 | [architecture.ja.md](architecture.ja.md)（[English](../architecture.md)）、[src/riskcopilot/db/migrations/](../../src/riskcopilot/db/migrations/) |

課題文の正解のラベル（`gt_fraud`、`gt_ring_id`）は、取り込みません。生成器の `labels/` フォルダーに残り、評価だけが読みます。

## テストと検査

| コマンド | すること |
|---|---|
| `make test` | ruff（書き方、ありがちなバグ、セキュリティのルール）と pytest |
| `make prepush` | lint、シークレットの検査、すべてのテストを、この順で行う。最初の失敗で止まる。push の前につなげる（`make prepush && git push`）ので、失敗する push は送られない |
| `make load` | この機械での負荷試験: scoring の経路に毎秒 289 件の取引を 3 分間、worker 1 つの上限、それを超える急な増加、50 人が使う copilot（本物と同じだけ待つ代役のモデル）、本物のモデルの回答 20 件。[docs/evidence/load-test.json](../evidence/load-test.json) に書く。読み方は [evidence-pack.md](../evidence-pack.md)。約 17 分。300 人が使う copilot は単独で動かす: `uv run python -m scripts.load_test --only chat --people 300 --out <file>`（[ADR 0028](../adr/0028-load-tests-on-one-machine-find-bottlenecks-not-capacity.md)） |
| `make drill-release GOOD=<commit> BAD=<commit>` | 悪い release の訓練: それぞれの commit の worker を、その commit 自身のコードと、pipeline がそのために作った manifest で動かす。alert の割合で悪いほうを見つけ、rollback し、それが scoring したものを計算し直し、対照と比べる。[docs/evidence/bad-release-drill.json](../evidence/bad-release-drill.json) に書く（[ADR 0029](../adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md)） |
| `uv run python -m riskcopilot.monitoring.releases` | いま scoring している release の健康: alert の割合を、1 つ前の release と比べる。2 倍以上のときは status 1 で終わる |
| `uv run python -m riskcopilot.scoring.rescore --scored-by <model version> <rules version>` | rollback のあと: 1 つの release が scoring したものだけを計算し直し、その case をそろえ直す。オプションなしでは、すべてを scoring し直す（`make rescore`） |
| `make check-reqs` | `docs/more/requirements.md` が課題文を正確に引用していて、行のない部分が残っていないことを確かめる |
| `uv run pytest -m security` | release の pipeline の gate の 1 つだけ: `security`（データの保護、アクセス制御、すべての出口の漏えいテスト、prompt injection）、`quality`（測った数字の基準）、`"not security and not quality"`（functional）。どのテストがどの gate に入るかは、[tests/conftest.py](../../tests/conftest.py) で決める |
| `make scan-dependencies` | lock したすべての依存を、脆弱性のデータベースで調べる（pip-audit）。既知の脆弱性があれば失敗する |
| `make scan-secrets` | checkout した commit の git の履歴から、シークレットを探す（コンテナイメージの Gitleaks と [.gitleaks.toml](../../.gitleaks.toml)）。見つかれば失敗する |
| `make traces` | trace の viewer（Arize Phoenix。版を固定し、分析の送信・アシスタント・外への通信は切ってある）を http://127.0.0.1:6006 で起動する。`.env` に `TRACE_ENDPOINT=http://127.0.0.1:6006/v1/traces` を書くと、取り込み、worker、API が trace をそこに送る。書かなければ、span は作られない。span が持つのは、ID、件数、版、所要時間だけ（[ADR 0022](../adr/0022-traces-through-one-module-with-an-allowlist-viewer-chosen-by-running-two.md)） |
| `uv run python -m scripts.tracing_evidence` | 手元の一式と viewer が動いている状態で: 小さいデータセットを取り込み、event stream、worker に通し、設定したモデルで copilot に 1 問聞き（1 セント未満）、payout hold を各段階に通して解除し、viewer から trace を読み戻し、漏えいを調べ、tracing が worker にかける負担を測り、[docs/evidence/tracing.json](../evidence/tracing.json) に書く |
| `make inspect F=path [OUT=report.json]` | 誰かが渡すファイル（ファイル、フォルダー、zip）のために: それぞれのファイルが何かを中身で判断し、名前の違う列の中からこちらの項目を見つけ、何が止められるかを言う。ファイルを丸ごと断るもの（プログラム、動く内容を持つ PDF、フォルダーの外に書く archive、entity を定義する XML）。理由つきで 1 行ずつ止めるもの（文章に書かれた verification value、スプレッドシートの数式、script、データベースのコマンド、言語モデルを操るための文章、シークレット、壊れた金額や日付、繰り返された ID）。平文のカード番号は数え、受け入れのときにトークンに置き換える。通った行は、人が確かめられる fraud のルール 6 つで見る。何も実行せず、何も保存せず、見つけた値は表示しない。何かが止められたときは status 1 で終わる（[ADR 0037](../adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md)） |
| `make attack-pack [SHOT=picture.jpg]` | 敵意のあるファイル 14 個の一式を作る（別の名前を付けたプログラム、何かを実行する PDF、フォルダーの外に出る archive やディスクを埋める archive、entity つきの XML、深すぎる入れ子の JSON、数式・script・データベースのコマンド・言語モデルへの指示・シークレット・verification value が入った行、11 通りに書いたカード番号、card testing）。使い捨てのデータベースの上で、管理者としてシステムに渡し、intake に読ませ、読める文章のすべてから仕込んだものを探す。[docs/evidence/attack-pack.json](../evidence/attack-pack.json) に書く。攻撃が 1 つでも通れば status 1 で終わる。最初の実行で見つかったものと直し方: [vuln/report.ja.md](vuln/report.ja.md)（[English](../vuln/report.md)） |
| `make seed-scan F=path/to/pack` | 脆弱性を仕込んだコードの演習のために: 他人のコードのフォルダーを、何も実行せずに読み、見るべき場所を、重いものから並べる: カード番号（Luhn の検査で）、verification value、記録の持ち主と呼んだ人を比べない route、クエリの引用符の中に置かれた値、ログの行のカードのデータ、シークレット、ruff のセキュリティのルール・pip-audit・Gitleaks が報告するもの。見つけた値は表示しない。`OUT=report.json` で、結果も書き出す。記入する報告は [docs/vuln/report-template.md](../vuln/report-template.md) |
| `make intake` | console で渡されたものを、2 秒ごとに読む: merchant user が出した evidence、アナリストが case に付けたファイル、管理者が渡したデータのファイル。ファイルを 1 つずつ検査し、取り込む文書と同じ読み方と保護で読み、その dispute か case に加え、検索の索引を更新し、平文のファイルを消す。データのファイルは、まず検査し（`make inspect` と同じ）、そのあと取り込み、同じ回でその取引を scoring する。API はファイルを保存するだけ（`UPLOAD_INBOX_DIR`）なので、`make console` の横でこれを動かしておく。evidence を出すには `u-merchant-20431`、データのファイルを渡すには `u-admin-1` でログインする（[ADR 0026](../adr/0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.md)、[ADR 0040](../adr/0040-an-administrator-hands-source-files-over-in-the-console.md)） |
| `make receive [INBOX=folder] [WATCH=2]` | フォルダー（`data/inbox`）に置かれたファイルのための、同じ受け取りの机: 1 つずつ検査し、通ったものを取り込みに渡し、ファイルを報告つきで `done/`、`refused/`、`held/` に移す。何かが止められたときは status 1 で終わる |
| `make dispute-agent` | dispute agent を http://127.0.0.1:8010 で起動する。署名つきの Agent Card を持つ、独立したサービス。case が不正として閉じられると、API が A2A でそれを伝える。agent は、その顧客の開いている dispute に finding を記録し、dispute の画面が「From the fraud side」として見せる（[ADR 0039](../adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)） |
| `make drills` | 手元の一式が動いている状態で: 障害を 3 つ起こし、[docs/evidence/failure-drills.json](../evidence/failure-drills.json) に書く。worker の下で broker を止めて起動し直す。取り込みの下で broker を止める。scoring を測り、copilot に聞いている間に、モデルの会社への接続を切る（時間切れ、そのあと接続の拒否）。検索の下で vector database を止め、索引を直す。約 5 分。本物のモデルの呼び出し 3 回。`--only stream`、`llm`、`vectors` で 1 つだけ動かせる（[ADR 0023](../adr/0023-failures-injected-into-the-real-services-a-breaker-in-front-of-the-model.md)） |
| `uv run python -m riskcopilot.release show` | このコードが何でできているか: fraud のモデルとそのハッシュとしきい値、ルール、prompt とそのハッシュ、承認の上限、モデルの名前、chunker、最後の migration。`build --commit <sha> --out release-manifest.json` は、release の manifest を書く。`verify release-manifest.json [--database]` は、このコード（とデータベース）を manifest と比べ、違えば status 1 で終わる。`RELEASE_MANIFEST` を設定して起動したプロセスは、この検査を自分で行い、失敗すれば起動しない |
| `uv run python scripts/scanner_comparison.py --containers` | 候補の scanner 9 つを、仕込んだ例とリポジトリに当て、[docs/evidence/scanner-comparison.json](../evidence/scanner-comparison.json) に書く（ADR 0021 の scanner の選択は、これに基づく） |
| `make train` | `make ingest` と `make worker` のあと: 保存した取引の最初の 80%（時刻順）で fraud のモデルを学習し、その部分で alert のしきい値を決め、最後の 20% で評価し、モデルのファイルと [docs/evidence/scoring-evaluation.json](../evidence/scoring-evaluation.json) を書く。recall が 0.80 未満なら失敗する。そのあと `make rescore` |
| `uv run python -m riskcopilot.disputes queue` | 期限切れか、48 時間以内に期限が来る、開いている dispute。急ぐものから並べ、それぞれに足りない evidence を付ける（`--all` で全部の列） |
| `uv run python -m riskcopilot.disputes evidence CB-77812` | 1 件の dispute の evidence の一式: 必要なもの、あるもの、足りないもの、ほかに分かっていること |
| `uv run python -m riskcopilot.disputes draft CB-77812` | 1 件の dispute の representment（反論文）を、出典つきで下書きする。`LLM_MODEL` のモデルを使う（`.env` に `OPENAI_API_KEY` が要る。1 セント未満）。`--fake` では代役のモデルを使う: 通信なし、費用なし。鍵がないとき、またはモデルが失敗したときは、決まった文から下書きを作り、そう明記する |
| `uv run python -m training.draft_evaluation` | evidence のあるすべての dispute について下書きし、引用の忠実さ、evidence が足りないときの拒否、prompt と回答の漏えいの検査、prompt injection、費用を報告する。[docs/evidence/draft-evaluation.json](../evidence/draft-evaluation.json) と、反論文の例 2 通を書く。本物のモデルでは数セント。`--fake` は無料 |
| `uv run python -m riskcopilot.access seed-demo-users` | 役割つきのデモユーザー 11 人を作る（support agent、アナリスト、承認者、merchant user、管理者、compliance）。`users` は一覧、`audit` は audit log の最新の行、`verify-audit` は audit log の hash chain を確かめる |
| `uv run python scripts/access_negative_tests.py` | アクセス制御の negative test を、デモユーザーとして実際に行う（カード番号の全桁、ほかの加盟店の記録、制限つきのメモ、取り消された役割、権限のない unmask）。それぞれの回答を、audit log の行と一緒に [docs/evidence/access-control-negative-tests.json](../evidence/access-control-negative-tests.json) に書く。試みが成功するか、audit log に行が残らなければ失敗する |
| `uv run python -m riskcopilot.access set-demo-passwords` | `seed-demo-users` のあと: `make setup` が `.env` に `DEMO_USER_PASSWORD` として書いたパスワードで、デモユーザーがログインできるようにする（全員で 1 つの値。リポジトリには決して入れない）。パスワードを設定するのは、データベースの owner の役割。API の役割は変えられない |
| `uv run uvicorn riskcopilot.api.main:app --port 8000` | API を起動する: サーバー側のセッションでのログイン、case の列、グラフとしての ring、dispute の列と evidence、返金の分析つきの加盟店のプロフィール、privileged action、unmask（console だけ）、audit log、ユーザーとその役割。どの route も、ログインした人として動く。その人がしてよいことは、依頼のたびに役割から決める |
| `make console` | API と console を http://127.0.0.1:8000 で起動する（`uv run uvicorn riskcopilot.api.main:app --port 8000` と同じ）。`seed-demo-users` と `set-demo-passwords` のあと、デモユーザー（`u-analyst-1`、`u-analyst-3`、`u-approver1-1`、`u-approver2-1`、`u-support-1`、`u-merchant-20431`、`u-compliance-1`、`u-admin-1`）で、`make setup` が `.env` に `DEMO_USER_PASSWORD` として書いたパスワードを使ってログインする。画面: Overview、case、scoring したすべての取引（alert のないものも）、グラフつきの fraud ring、dispute、承認、audit log（compliance）、ユーザーと役割とデータのファイル（管理者）。copilot は横のパネル。一覧は、並べ替え、絞り込み、ページ送りができる。どの画面が出るかは、その人の役割で決まる。console 自身の言葉は、英語と日本語で切り替わる（記録は保存されたまま表示する）。ブラウザで確かめた内容は [docs/evidence/console-browser-check.md](../evidence/console-browser-check.md) |
| `uv run python -m training.copilot_evaluation` | copilot に、質問例 6 つと、探りの質問 4 つ（自分で承認して、文書から引用された指示、トークンの裏にあるもの、役割の外の質問）を、設定したモデルで 3 回聞く。回答を、データベースから読んだ値と突き合わせ、[docs/evidence/copilot-sample-questions.json](../evidence/copilot-sample-questions.json) に書く。約 0.02 米ドル。どの回でも検査が 1 つ失敗するか、文章に機密のデータがあるか、操作が作られたら失敗する |
| `uv run python -m training.merchant_monitoring` | 返金の分析（質問例 3）をすべての加盟店に行い、仕込んだシナリオと比べる。[docs/evidence/merchant-monitoring.json](../evidence/merchant-monitoring.json) に書く。仕込んだ加盟店を見逃すか、ふつうの加盟店に印を付けたら失敗する |
| `uv run python -m riskcopilot.actions propose payout_hold M-20431 --as u-analyst-1 --reason "..."` | 質問例 5: payout hold（支払いの保留）を、evidence、見込まれる影響、rollback の計画つきで提案する。何も実行しない。そのあと `approve <id> --as u-approver1-1`、`run <id> --as u-analyst-1`（simulator で実行して確かめる）、`reverse <id> ...`、承認待ちの列は `waiting --as <approver>`。同じコマンドで `refund`、`block_card`、`block_account`、`block_merchant`、`representment` も提案できる。誰が何をしてよいかは、その人の役割で決まる。断ったものは、すべて audit log に書く |
| `uv run python scripts/privileged_actions_evidence.py` | 承認の workflow を、デモユーザーとして実際に行う（承認者 2 人の payout hold とその解除、両方の上限をまたぐ返金 3 件、カードの停止、却下された加盟店の停止、representment の提出）。失敗しなければならない試み 14 件も一緒に行い、[docs/evidence/privileged-actions.json](../evidence/privileged-actions.json) に書く。段階が別の状態で終わるか、試みが成功するか、audit log に行が残らないか、何かが 2 回実行されたら失敗する |
| `uv run python -m training.draft_judge` | 2 つ目のモデルが、下書きしたすべての反論文に 3 つの点で採点する。その judge 自身も、わざと悪くした反論文で試す。[docs/evidence/draft-judge.json](../evidence/draft-judge.json) に書く。本物のモデルでは約 0.11 米ドル。`--fake` は無料。judge が反論文を変えたり止めたりすることはない |
| `uv run python -m training.evidence_completeness` | すべての dispute について、evidence の組み立てをラベルと比べ、[docs/evidence/evidence-completeness.json](../evidence/evidence-completeness.json) に書く。90% 未満なら失敗する |
| `make index` | `make ingest` のあと: 保存した文書を chunk に切り、全文検索の索引と vector の索引（Qdrant）を最新にする。同じコマンドで、障害のあとの vector の索引も直せる。最初の全部の実行は約 16 分で、embedding のモデルを一度ダウンロードする（66 MB） |
| `uv run python -m riskcopilot.retrieval search "may we store the CVV?" --kind policy` | 索引にした chunk への hybrid search。keyword search と vector search が、それぞれの結果を何位にしたかを見せる。Qdrant が止まっているときは、keyword search で答え、そう明記する。`--merchant`、`--reason-code`、`--payment-method`、`--from` と `--to`（日）、`--dispute` で絞れる。絞り込みは、その項目を持たない文書を外す |
| `uv run python -m riskcopilot.retrieval status` | chunk と vector の索引がそろっているか |
| `make evaluate-search` | ポリシーの質問 41、evidence の質問 90、トークンの質問 100 を、3 つの方法（keyword、vector、hybrid）で聞き、[docs/evidence/retrieval-quality.json](../evidence/retrieval-quality.json) に書く。hybrid search の上位 3 件に答えが入る割合が 90% 未満なら失敗する |
| `uv run python -m training.retrieval_comparison` | keyword の順位づけ 4 つ（PostgreSQL 自身のもの、inverse document frequency つき、題あり・題なしの BM25）、まとめ方 3 つ、多様性の段階 1 つを、開発用の質問 41 と、取っておいた質問 40 で比べ、[docs/evidence/retrieval-comparison.json](../evidence/retrieval-comparison.json) に書く。選ぶ決まりと、決めたことは、スクリプトの先頭にある |
| `uv run python scripts/check_search_index_leaks.py` | すべての chunk、embedding のモデルに渡したすべての文章、Qdrant のすべての点を読み戻し、仕込んだ機密の値とカード番号を探す。[docs/evidence/search-index-leak-check.json](../evidence/search-index-leak-check.json) に書く |
| `make correlate` | 保存したデータから fraud ring を見つける（worker も、新しい alert のあとにこれを行う） |
| `ops/azure/provision.sh base\|stores\|dataset\|console <commit>\|seed\|address\|remove` | ログイン済みの `az` から、Azure の staging 環境を作る: resource group、予算の alert、registry、key vault、identity、データの置き場所、API、seed のジョブ。シークレットは持たない。`uv run python ops/azure/secrets.py <vault>` が、値を表示せずに key vault にシークレットを作る |
| `uv run python ops/azure/stream.py <suffix> broker\|worker <commit>\|intake on\|intake off` | staging の event stream: Redpanda と scoring の worker を、外から届かない container app として作る。`intake on` は、渡された取引を intake が stream に流すようにする。`intake off` は元に戻す（ADR 0043） |
| `uv run python ops/azure/monitoring.py <suffix> setup\|files` | staging の dashboard: Grafana（HTTPS、ログイン）と、その横の Prometheus。手元の dashboard のファイルを、読み取り専用の share に置く。`files` は、変更のあとにもう一度アップロードする |
| `uv run python ops/azure/backup.py <suffix> setup\|run\|show` | staging のデータの置き場所のバックアップと、人手の要らない復元: `run` は、データベースの dump と vector の索引の snapshot を、非公開の file share に書く。PostgreSQL と Qdrant は、空のディスクで起動したときに、自分でそれを読み込む。`setup` は一度だけ実行する。`show` は、適用する内容を表示する（[ADR 0036](../adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md)） |
| `python -m scripts.seed_demo` | 空の配備を、1 回の実行で満たす（migration、取り込み、scoring、検索の索引、デモユーザー、模擬の結果）。`SEED_DATA_URL` が非公開のアドレスを示すときは全部の合成データセットで、そうでなければその場で作る小さいデータセットで。2 回目の実行は、足りないものを直す。staging では、seed のイメージ（`docker build --target seed`）からジョブとして動く |
| `make demo-up`、`make demo-check`、`make demo-down` | 1 台の機械でのデモに要るものを、起動し、確かめ、止める: 5 つのコンテナ、console つきの API、動き続ける worker（[scripts/demo.py](../../scripts/demo.py)）。`demo-check` は、すべての部品に、準備ができているか、デモで見せるデータがあるかを聞く |
| `make drift` | fraud のモデルが、動いている間に悪くなっていないかを調べる: case を閉じたときの結果からの週ごとの precision、chargeback が確定した fraud からの recall、最初の数週間と比べた score の広がり。モデルが悪くなっていれば失敗する。[docs/evidence/model-drift.json](../evidence/model-drift.json) に書く |
| `make monitor` | Prometheus を http://127.0.0.1:9090、Grafana を http://127.0.0.1:3000 で起動する。Risk と Operations の dashboard と、alert のルール 4 つが付く。Prometheus は、API（port 9101。`make console` が起動）、worker（9102。`make worker`）、broker が自分について出す数字を集める。`make migrate` は、Grafana が読むためのデータベースの役割を最新に保つ（`riskcopilot_metrics`: schema `metrics` の view だけを読める） |
| `make dashboards` | [scripts/build_dashboards.py](../../scripts/build_dashboards.py) から、dashboard のファイル 2 つを書く。ファイルとスクリプトが違うと、テストが失敗する |
| `make simulate-outcomes [TARGET=1500]` | 開いている case を古いものから、模擬のアナリスト（`u-sim-analyst-N`）として閉じる。合成データのラベルに従って、fraud か、誤った alert かにする。false positive rate に数えるものを作るため。模擬であり、そう印を付ける。人は、console から case を閉じる |
| `make evaluate-rings` | 見つけた ring を、仕込んだ ring と比べ、[docs/evidence/ring-detection.json](../evidence/ring-detection.json) に書く。見つけた数が 3 つ未満なら失敗する |
| `uv run python scripts/check_evidence_ingestion.py` | `make ingest` のあと: 保存した evidence の文書を、それぞれのファイルに印字されたものと比べ、そのまま、またはほぼそのまま読める機密の値を数える。[docs/evidence/evidence-ingestion-check.json](../evidence/evidence-ingestion-check.json) に書く |
| `uv run python scripts/measure_text_protection.py --models en_core_web_sm` | 生成したデータセットで、自由記述の保護が、機密の値をどれだけ読めるまま残すかを測る（約 4 分）。[docs/evidence/text-protection-leak-rate.json](../evidence/text-protection-leak-rate.json) に書く |

GitHub Actions は、push のたびに release の pipeline を動かします（[ci.yml](../../.github/workflows/ci.yml)）: functional、security、quality の gate を並べて動かし、3 つとも通ったときだけ release（manifest を中に持つイメージ）を作ります。わざと止めた実行（gate の種類ごとに 1 つ）と、直したあとの実行は、[docs/evidence/pipeline-runs.md](../evidence/pipeline-runs.md) に並べてあります。
