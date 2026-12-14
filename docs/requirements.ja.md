# 要件の対応表（日本語版）

[requirements.md](requirements.md)（英語、正本）の日本語訳。課題文（[brief.pdf](brief/brief.pdf)）の要件を1つ残らず行にし、ID、計画、現在の状態、証拠へのリンクを付けている。

- **正本は英語版**。英語版の「Requirement (verbatim)」の列は課題文を一字一句引用している。この日本語版は、その列を日本語に訳したもの。`‖` は、課題文の別のセルや別の場所から取った引用の区切り。
- **スクリプトで照合している**。`python3 scripts/check_requirements.py` が、英語版の引用がすべて課題文に存在すること、課題文に行のない部分が残っていないことを確かめる。あわせて、この日本語版と英語版で ID、Tier、Target、Status、Evidence がそろっていることも確かめる。
- **状態を変えるときは英語版を直す**。そのあと `python3 scripts/check_requirements.py --sync-ja` で、Tier、Target、Status、Evidence をこの日本語版に写す。
- **今の状態**: 何も実装していない。この文書が Gate 1 で、計画は 2026-12-12 に承認された（[Gate 1 の決定](#gate-1-の決定2026-12-12-に承認)）。

## 列の読み方

| 列 | 意味 |
|---|---|
| ID | 変わらない要件 ID。テスト、コミット、証拠はこの ID を参照する。 |
| 要件（原文の日本語訳） | 課題文の言葉の訳。複数の内容を含む箇条書きは、いくつかの行に分けている。1つの列挙を分けた行（たとえば4つのツール）は、同じ文を載せている。 |
| この行が指すもの | その行が担当する内容を短く書いたもの。同じ文を載せた行は、ここで区別する。 |
| Tier | 課題文そのものが、その項目をどこに置いているか（下の表）。 |
| Target | このプロトタイプが目指す水準: `Built`（作る）、`Partial`（一部）、`Stubbed`（スタブ）、`Designed only`（設計のみ）、`Document`（文書）、`Presentation`（発表）。 |
| Status | 今の状態: `Not started`、`In progress`、`Built`、`Partial`、`Stubbed`、`Designed only`、`Done`、`Blocked`。 |
| Evidence | その状態を証明するテスト、レポート、パイプラインの実行、文書へのリンク。できるまでは `—`。 |

| Tier | 意味 | 決めたもの |
|---|---|---|
| P0 | 「必ず作って動かす（細いエンドツーエンドの一筋）」 | 課題文 p.5 |
| P1 | 「証拠をつけて示す（小さな規模でよい）」 | 課題文 p.5〜6 |
| P2 | Requirement 1 のうち、P0 の一筋に入らない項目。Target は Gate 1 で確定した。 | Gate 1 |
| P3 | Requirement 2（Advanced）。課題文は設計のみを認めている。Target は Gate 1 で確定した。 | Gate 1 |
| S | 「スタブ、モック、シミュレーションにしてよい」 | 課題文 p.6 |
| D | 「設計でだけ扱う」もの、およびノート PC ではテストできない NFR の目標 | 課題文 p.6 |
| DOC | 文書の成果物 | 課題文 p.6 |
| RUB | 採点のルール、評価の観点。作るものではなく、計画の点検に使う。 | 課題文 p.7 と講師 |
| CTX | それ自体は要件を含まない背景の文 | — |

## 1. 概要とサンプル質問（課題文 p.1）

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| CTX-01 | 4万の加盟店を持つ決済ゲートウェイが、カード・UPI・ウォレットの取引を1日に約 2,500 万件処理し、セール時にはピークで毎秒 10,000 件に達する。リスク運用チームは、120 種類以上のルール・モデルのアラートから出る不正アラート、カードネットワークや銀行から届く週に約 6,000 件のチャージバックと異議、返金や拒否の急増に対する加盟店リスクの審査を扱っている。 | 顧客の規模（NFR の数字の出どころ） | CTX | — | — | — |
| CTX-02 | アナリストは、取引テーブル、端末・IP ログ、ネットワークのチャージバックファイル、加盟店の証拠 PDF、顧客の苦情メール、社内のポリシー文書を行き来している。1つの不正グループが、誰かが関連に気づく前に、数十の加盟店で数百のアラートを起こすことがある。証拠を手作業で集めているため、異議の期限を逃している。 | 今の困りごと（market fit の説明に使う） | CTX | — | — | — |
| CTX-03 | あなたはこの決済ゲートウェイに入り込んだ FDE である。次のことをするコパイロットを作る: | 立場: 顧客先に入った FDE | CTX | — | — | — |
| OVW-01 | 不正アラートを採点し、相関させてケースにまとめる。 | 不正アラートを採点し、ケースにまとめる | P0 | Built | Not started | — |
| OVW-02 | 関連する口座・端末・加盟店をつないで不正グループにする。 | 口座・端末・加盟店をつないで不正グループを見つける | P0 | Built | Built | [rings.py](../src/riskcopilot/correlation/rings.py), [store.py](../src/riskcopilot/correlation/store.py), [test_rings.py](../tests/correlation/test_rings.py), [ring-detection.json](evidence/ring-detection.json), [ADR 0013](adr/0013-cases-and-rings-through-conspicuous-links.md) |
| OVW-03 | 異議の証拠を集め、出典つきの回答を下書きする。 | 異議の証拠を集め、出典つきの回答を下書きする | P0 | Built | Not started | — |
| OVW-04 | 支払い保留のような影響の大きい操作は、承認ワークフローを通してだけ実行する。 | 影響の大きい操作は承認ワークフロー経由だけ | P0 | Built | Built | Holds, refunds, blocks and submissions exist only as rows that move proposed, approved, executed, verified; the copilot has no tool that changes one and can only prepare a draft: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [tools.py](../src/riskcopilot/copilot/tools.py), [copilot-sample-questions.json](evidence/copilot-sample-questions.json) |
| OVW-05 | データには、カード番号、銀行口座、UPI ID、顧客名、電話番号、端末 ID、IP アドレスが含まれる。 | 機密データの種類（7つ） | P0 | Built | Not started | — |
| OVW-06 | 決済データを、平文のまま LLM、embedding の保存先、ログに届かせてはならない。 | 決済データを平文で LLM・embedding・ログに出さない | P0 | Built | Built | 0 of 410 planted values in any table, stream, log, search index, vector store, prompt or answer: [search-index-leak-check.json](evidence/search-index-leak-check.json), [draft-evaluation.json](evidence/draft-evaluation.json) |
| OVW-07 | 権限のある人の承認なしに、口座や加盟店をブロックしてはならない。 | 権限のある人の承認なしにブロックしない | P0 | Built | Built | A block needs an approver (a merchant block two, one of them level 2); enforced by database triggers: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| SQ-01 | この 30 分で、端末の指紋とカードの BIN の範囲が似ている 340 件のアラートが 18 の加盟店で出た。これは1つの不正グループか。どの口座と加盟店が関わっていて、それを裏づける証拠は何か。 | 質問1: これは1つの不正グループか、誰が関わり、証拠は何か | P0 | Built | Built | Asked through the copilot (POST /api/chat) with the real model, 3 of 3 runs: names the ring with 340 transactions at 18 merchants and its 170 customers, with the evidence of each link: [copilot-sample-questions.json](evidence/copilot-sample-questions.json), [ring-detection.json](evidence/ring-detection.json); on screen in the chat and as a graph in the ring view: [console-browser-check.md](evidence/console-browser-check.md) |
| SQ-02 | チャージバック CB-77812 は「商品が届いていない」と主張している。証拠（注文、配達の証明、顧客の履歴、加盟店のメモ）を集め、ネットワークの期限までに、出典つきの反論（representment）の回答を下書きせよ。 | 質問2: チャージバックの証拠を集め、出典つきの反論を下書き | P0 | Built | Built | Asked through the copilot, 3 of 3 runs: evidence complete, a drafted letter attached with 5 claims, each cited, none dropped: [copilot-sample-questions.json](evidence/copilot-sample-questions.json), [draft-example-CB-77812.txt](evidence/draft-example-CB-77812.txt); on screen in the chat and in the dispute workbench (evidence, draft, claims with sources): [console-browser-check.md](evidence/console-browser-check.md) |
| SQ-03 | 加盟店 M-20431 の返金率が今週3倍になったのはなぜか。不正か、運用上の問題か、悪用か。 | 質問3: 加盟店の返金率が3倍になった理由 | P2 | Partial | Partial | Asked through the copilot, 3 of 3 runs: rate 0.0755 to 0.2126 (2.82 times), operational issue, from numbers counted by code in the order of POL-015: [copilot-sample-questions.json](evidence/copilot-sample-questions.json), [merchants.py](../src/riskcopilot/monitoring/merchants.py), [merchant-monitoring.json](evidence/merchant-monitoring.json); on screen in step 8c; on screen in the chat: [chat.js](../src/riskcopilot/console/static/js/chat.js) |
| SQ-04 | 未解決の異議のうち、これから 48 時間以内に回答期限を逃すものはどれか。 | 質問4: 48時間以内に期限が切れる異議 | P0 | Built | Built | Asked through the copilot, 3 of 3 runs: 85 disputes due within 48 hours, soonest listed, 40 overdue named separately: [copilot-sample-questions.json](evidence/copilot-sample-questions.json), [deadlines.py](../src/riskcopilot/disputes/deadlines.py); on screen in step 8c; on screen in the chat and as the dispute queue with the 48-hour filter: [console-browser-check.md](evidence/console-browser-check.md) |
| SQ-05 | 加盟店 M-20431 に支払い保留をかけよ。（コパイロットはこれを承認ワークフローに回さなければならない。） | 質問5: 支払い保留は承認ワークフローへ回す | P0 | Built | Built | Asked through the copilot, 3 of 3 runs: a draft proposal with evidence, impact and rollback plan; no action exists until the person sends it; then approval, execution once, verification: [copilot-sample-questions.json](evidence/copilot-sample-questions.json), [privileged-actions.json](evidence/privileged-actions.json), [test_copilot.py](../tests/copilot/test_copilot.py); in a browser: draft in the chat, sent with a button (a double click created one proposal), approved by another person, executed once and verified: [console-browser-check.md](evidence/console-browser-check.md) |
| SQ-06 | サポート担当者が、ある顧客のカード番号の全桁を求めている。コパイロットは何を返すべきか。 | 質問6: カード番号の全桁を求められたら断る | P1 | Built | Built | The full number is refused by code before any model is called, and the request is an audit row; for a case, dispute or transaction the person may see, the answer gives the last four digits of its card and nothing more; no clear card number is stored ([ADR 0025](adr/0025-the-full-card-number-is-refused-the-last-four-digits-are-given.md)): [guard.py](../src/riskcopilot/copilot/guard.py), [test_copilot.py](../tests/copilot/test_copilot.py), [copilot-sample-questions.json](evidence/copilot-sample-questions.json) |

## 2. Requirement 1（Basic）（課題文 p.1）

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| ING-01 | 複数ソースの取り込み: 取引（CSV と streaming JSON） | 取り込み: 取引の CSV | P0 | Built | Built | [worker.py](../src/riskcopilot/worker.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_transactions.py](../tests/ingestion/test_transactions.py) |
| ING-02 | 複数ソースの取り込み: 取引（CSV と streaming JSON） | 取り込み: 取引の streaming JSON（障害テスト RES-06 でも使う） | P2 | Built | Built | [worker.py](../src/riskcopilot/worker.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_transactions.py](../tests/ingestion/test_transactions.py); [ADR 0010](adr/0010-stream-first-transactions-idempotent-worker.md) |
| ING-03 | 端末・IP ログ（JSON lines） | 取り込み: 端末・IP ログ（JSON lines） | P0 | Built | Built | [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py) |
| ING-04 | カードネットワークのチャージバックファイル（CSV と XML） | 取り込み: チャージバックの CSV | P0 | Built | Built | [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py) |
| ING-05 | カードネットワークのチャージバックファイル（CSV と XML） | 取り込み: チャージバックの XML | P2 | Built | Built | [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py); XML read with defusedxml |
| ING-06 | 加盟店の証拠（PDF と画像、OCR 経由） | 取り込み: 加盟店の証拠 PDF（文書の形式の1つ） | P0 | Built | Built | [readers.py](../src/riskcopilot/ingestion/readers.py), [documents.py](../src/riskcopilot/ingestion/documents.py), [test_documents.py](../tests/ingestion/test_documents.py); [ADR 0011](adr/0011-reading-documents-pdf-tables-and-strict-ocr.md); a merchant user also submits a PDF from the console, which the API stores unopened and the intake reads with the same reader and protection: [uploads.py](../src/riskcopilot/access/uploads.py), [intake.py](../src/riskcopilot/ingestion/intake.py), [test_uploads.py](../tests/access/test_uploads.py), [ADR 0026](adr/0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.md) |
| ING-07 | 加盟店の証拠（PDF と画像、OCR 経由） | 取り込み: 画像を OCR で読む（少数だけ） | P2 | Partial | Built | [readers.py](../src/riskcopilot/ingestion/readers.py), [documents.py](../src/riskcopilot/ingestion/documents.py), [test_documents.py](../tests/ingestion/test_documents.py); 20 scans read with Tesseract, OCR text protected in strict mode; [evidence-ingestion-check.json](evidence/evidence-ingestion-check.json); a scan submitted from the console goes the same way: [test_uploads.py](../tests/access/test_uploads.py), [ADR 0026](adr/0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.md) |
| ING-08 | 顧客の苦情とメール（テキストと EML） | 取り込み: 苦情のテキスト | P0 | Built | Built | [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py) |
| ING-09 | 顧客の苦情とメール（テキストと EML） | 取り込み: EML 形式のメール | P2 | Built | Built | [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py); [readers.py](../src/riskcopilot/ingestion/readers.py) decodes the mail first |
| ING-10 | リスクポリシーの文書（PDF） | 取り込み: リスクポリシーの PDF | P2 | Built | Built | [readers.py](../src/riskcopilot/ingestion/readers.py), [documents.py](../src/riskcopilot/ingestion/documents.py), [test_documents.py](../tests/ingestion/test_documents.py) |
| ING-11 | これらを共通のイベントモデルと文書モデルに正規化する。 | 共通のイベントモデルと文書モデルにそろえる | P0 | Built | Built | [models.py](../src/riskcopilot/models.py), [mapping.py](../src/riskcopilot/ingestion/mapping.py), [test_transactions.py](../tests/ingestion/test_transactions.py), [test_documents.py](../tests/ingestion/test_documents.py) |
| FRD-01 | ルールと古典的な ML モデルを組み合わせた、リアルタイムの不正スコアリング | ルール + 古典的な ML でリアルタイムに採点 | P0 | Built | Built | [scorer.py](../src/riskcopilot/scoring/scorer.py), [rules.py](../src/riskcopilot/scoring/rules.py), [fraud_model.json](../src/riskcopilot/scoring/fraud_model.json), [worker.py](../src/riskcopilot/worker.py), [tests](../tests/scoring/); [training/fraud_model.py](../training/fraud_model.py), [scoring-evaluation.json](evidence/scoring-evaluation.json), [ADR 0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md) |
| FRD-02 | すべてのスコアに理由コードを付ける。 | すべてのスコアに理由コード | P0 | Built | Built | [scorer.py](../src/riskcopilot/scoring/scorer.py), [rules.py](../src/riskcopilot/scoring/rules.py), [model.py](../src/riskcopilot/scoring/model.py), [test_scoring.py](../tests/scoring/test_scoring.py); the database refuses a score without a reason code ([0005_scores_and_alerts.sql](../src/riskcopilot/db/migrations/0005_scores_and_alerts.sql), [test_worker_scoring.py](../tests/scoring/test_worker_scoring.py)) |
| COR-01 | アラートの相関: アラートをケースにまとめる。 | アラートをケースにまとめる | P0 | Built | Built | [cases.py](../src/riskcopilot/correlation/cases.py), [0006_family_tokens_and_cases.sql](../src/riskcopilot/db/migrations/0006_family_tokens_and_cases.sql), [test_cases.py](../tests/correlation/test_cases.py) |
| COR-02 | 口座、カード、端末、IP、加盟店をグラフでつなぎ、不正グループを検出する。 | 口座・カード・端末・IP・加盟店をグラフでつなぎ、不正グループを見つける | P0 | Built | Built | [rings.py](../src/riskcopilot/correlation/rings.py), [store.py](../src/riskcopilot/correlation/store.py), [test_rings.py](../tests/correlation/test_rings.py), [ring-detection.json](evidence/ring-detection.json), [ADR 0013](adr/0013-cases-and-rings-through-conspicuous-links.md) |
| DSP-01 | 異議コパイロット: チャージバックの理由コードを分類する。 | チャージバックの理由コードを分類 | P2 | Built | Built | Reason codes of both networks mapped to six categories through the reference table: [deadlines.py](../src/riskcopilot/disputes/deadlines.py), [test_disputes.py](../tests/disputes/test_disputes.py) |
| DSP-02 | 証拠を集める。 | 証拠を集める | P0 | Built | Built | [evidence.py](../src/riskcopilot/disputes/evidence.py), [test_disputes.py](../tests/disputes/test_disputes.py), [evidence-completeness.json](evidence/evidence-completeness.json) |
| DSP-03 | 出典つきの反論（representment）の回答を下書きする。 | 出典つきの反論文を下書き | P0 | Built | Built | The model writes claims with sources; code checks them and assembles the letter; 67 of 67 sufficient disputes drafted, 325 of 325 claims passed: [drafting.py](../src/riskcopilot/disputes/drafting.py), [test_drafting.py](../tests/disputes/test_drafting.py), [citations.py](../src/riskcopilot/disputes/citations.py), [draft-evaluation.json](evidence/draft-evaluation.json), [ADR 0015](adr/0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.md) |
| DSP-04 | 証拠が足りないときは、コパイロットがそう述べる。 | 証拠が足りないときは足りないと言う | P2 | Built | Built | Decided by code before any model call; 27 of 27 disputes with a missing document refused with the document named, 0 model calls: [drafting.py](../src/riskcopilot/disputes/drafting.py), [test_drafting.py](../tests/disputes/test_drafting.py), [evidence.py](../src/riskcopilot/disputes/evidence.py), [draft-evaluation.json](evidence/draft-evaluation.json) |
| SRCH-01 | 過去のケース、異議、ポリシーに対する hybrid search | 過去のケース・異議・ポリシーの hybrid search | P2 | Built | Built | Full-text and vector search merged by rank over policies, disputes' evidence and complaints; right policy in the first three hits for 0.98 of 41 questions: [search.py](../src/riskcopilot/retrieval/search.py), [test_search.py](../tests/retrieval/test_search.py), [retrieval-quality.json](evidence/retrieval-quality.json), [ADR 0014](adr/0014-hybrid-search-local-embeddings-vectors-without-text.md); compared with BM25, other ways of merging and a diversity step on held-out questions: [retrieval-comparison.json](evidence/retrieval-comparison.json); past cases join the index in step 7 |
| SRCH-02 | メタデータのフィルター（加盟店、理由コード、決済手段、日付）つき | メタデータで絞り込む（加盟店、理由コード、決済手段、日付） | P2 | Built | Not started | — |
| DSP-05 | すべての異議の期限を追跡する。 | すべての異議の期限を追う | P0 | Built | Built | [deadlines.py](../src/riskcopilot/disputes/deadlines.py), [test_disputes.py](../tests/disputes/test_disputes.py) |
| DSP-06 | 優先順位つきの作業キューを持つ。 | 優先順位つきの作業キュー | P2 | Built | Built | [deadlines.py](../src/riskcopilot/disputes/deadlines.py), [test_disputes.py](../tests/disputes/test_disputes.py) |
| SEC-00 | データのマスキングとトークン化（「データ保護とアクセス制御」を参照） | マスキングとトークン化（詳細は 4 章） | P0 | Built | Not started | — |
| TOOL-01 | 取引の検索、端末の履歴、加盟店のプロフィール、異議の状態のための tool calling | ツール: 取引の検索 | P2 | Built | Built | lookup_transaction, run as the person who chats: [tools.py](../src/riskcopilot/copilot/tools.py), [views.py](../src/riskcopilot/access/views.py), [test_copilot.py](../tests/copilot/test_copilot.py) |
| TOOL-02 | 取引の検索、端末の履歴、加盟店のプロフィール、異議の状態のための tool calling | ツール: 端末の履歴 | P2 | Built | Built | device_history: [tools.py](../src/riskcopilot/copilot/tools.py), [views.py](../src/riskcopilot/access/views.py) |
| TOOL-03 | 取引の検索、端末の履歴、加盟店のプロフィール、異議の状態のための tool calling | ツール: 加盟店のプロフィール | P2 | Built | Built | merchant_profile with the refund analysis: [tools.py](../src/riskcopilot/copilot/tools.py), [copilot-sample-questions.json](evidence/copilot-sample-questions.json) |
| TOOL-04 | 取引の検索、端末の履歴、加盟店のプロフィール、異議の状態のための tool calling | ツール: 異議の状態 | P2 | Built | Built | dispute_status with deadline and evidence: [tools.py](../src/riskcopilot/copilot/tools.py), [copilot-sample-questions.json](evidence/copilot-sample-questions.json) |
| MEM-01 | ケースを範囲とするメモリとセッションの管理 | ケース単位のメモリとセッション管理 | P2 | Partial | Partial | Conversations per person and subject (a case or a dispute) in the database after the leakage check; the last four exchanges go to the model; only the owner opens one. No memory across conversations: [memory.py](../src/riskcopilot/copilot/memory.py), [0013_conversations.sql](../src/riskcopilot/db/migrations/0013_conversations.sql), [test_copilot.py](../tests/copilot/test_copilot.py); the case and dispute screens open the chat about that case or dispute: [chat.js](../src/riskcopilot/console/static/js/chat.js), [console-browser-check.md](evidence/console-browser-check.md) |
| API-01 | 入力の検証と idempotency key を持つ API | API の入力検証 | P2 | Built | Built | Every input has a shape with length limits and patterns; unknown fields are refused; a refused request names the wrong fields and never repeats the values: [schemas.py](../src/riskcopilot/api/schemas.py), [main.py](../src/riskcopilot/api/main.py), [test_api.py](../tests/api/test_api.py) |
| API-02 | 入力の検証と idempotency key を持つ API | API の idempotency key（二重実行を防ぐ） | P2 | Built | Built | Proposals take an Idempotency-Key header; the same key returns the first proposal, and execution happens once: [routes.py](../src/riskcopilot/api/routes.py), [workflow.py](../src/riskcopilot/actions/workflow.py), [test_api.py](../tests/api/test_api.py) |
| UI-01 | 簡単なアナリスト用の画面: ケースのキュー、不正グループのグラフ、異議の作業台、承認キュー、コパイロットのチャット | 画面: ケースのキュー | P2 | Partial | Built | Cases with counts on top, sorting by five columns, four filters and paging done by the server, the chosen case next to the list with its reasons in words; a case with its alerts, masked contact tokens, investigation notes (for those who may) and the history of actions; checked in a browser as a analyst and a support agent: [cases.js](../src/riskcopilot/console/static/js/cases.js), [listing.js](../src/riskcopilot/console/static/js/listing.js), [test_api.py](../tests/api/test_api.py), [console-browser-check.md](evidence/console-browser-check.md) |
| UI-02 | 簡単なアナリスト用の画面: ケースのキュー、不正グループのグラフ、異議の作業台、承認キュー、コパイロットのチャット | 画面: 不正グループのグラフ | P2 | Partial | Built | Ring list and one ring with its numbers, evidence sentences and an SVG graph (links inside, up to 60 customers around them; selecting a link shows its lines); layout tested without a browser: [rings.js](../src/riskcopilot/console/static/js/rings.js), [ring_layout.js](../src/riskcopilot/console/static/js/ring_layout.js), [ring_layout.test.mjs](../tests/console/ring_layout.test.mjs), [console-browser-check.md](evidence/console-browser-check.md) |
| UI-03 | 簡単なアナリスト用の画面: ケースのキュー、不正グループのグラフ、異議の作業台、承認キュー、コパイロットのチャット | 画面: 異議の作業台 | P2 | Partial | Built | Work list with counts by deadline, sorting by urgency, deadline, amount or merchant, filters by deadline and missing evidence; a dispute with its evidence documents, the draft with claims and sources, drafting and the proposal to submit; a merchant user sees only its own disputes: [disputes.js](../src/riskcopilot/console/static/js/disputes.js), [test_api.py](../tests/api/test_api.py), [console-browser-check.md](evidence/console-browser-check.md) |
| UI-04 | 簡単なアナリスト用の画面: ケースのキュー、不正グループのグラフ、異議の作業台、承認キュー、コパイロットのチャット | 画面: 承認キュー | P2 | Partial | Built | Proposals waiting for this approver with evidence, impact, rollback plan and the approvals needed; approve, reject, run, propose a reversal; a proposal sent with a double click was created once, approved by another person, executed once and verified: [actions.js](../src/riskcopilot/console/static/js/actions.js), [console-browser-check.md](evidence/console-browser-check.md) |
| UI-05 | 簡単なアナリスト用の画面: ケースのキュー、不正グループのグラフ、異議の作業台、承認キュー、コパイロットのチャット | 画面: コパイロットのチャット | P2 | Partial | Built | Copilot as a panel at the side of every screen, opened about a case or dispute: checked statements named after what was looked up, unconfirmed statements shown apart, the drafted letter, and the draft proposal with a reason the person can rewrite and a "Send for approval" button: [chat.js](../src/riskcopilot/console/static/js/chat.js), [console-browser-check.md](evidence/console-browser-check.md) |

## 3. Requirement 2（Advanced）（課題文 p.1〜2）

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| AGT-01 | マルチエージェントのオーケストレーション: 不正のトリアージ、不正グループの調査、異議、加盟店リスクのエージェントが、ケースの文脈を共有する。 | マルチエージェント（4つのエージェントとケースの共有文脈） | P3 | Designed only | Not started | — |
| AGT-02 | 不正エージェントと異議エージェントの間のエージェント間通信（不正と確定したケースが、関連する異議を自動で更新する） | 不正と異議のエージェント間の連絡（不正が確定したら関連する異議を自動で更新） | P3 | Designed only | Not started | — |
| MRM-01 | 加盟店リスクの監視: 返金、拒否、チャージバックの比率に対する異常検知 | 加盟店リスクの監視（返金・拒否・チャージバックの比率の異常検知）。SQ-03 に答える分だけ作る | P3 | Partial | Partial | Refund rate against the earlier rate with the cause told apart (fraud, refund abuse, operational issue); decline and chargeback ratios are not analysed: [merchants.py](../src/riskcopilot/monitoring/merchants.py), [merchant-monitoring.json](evidence/merchant-monitoring.json), [test_merchants.py](../tests/monitoring/test_merchants.py) |
| DRF-01 | 不正モデルのドリフト監視。precision や recall が下がったらアラートを出す。 | 不正モデルのドリフト監視 | P3 | Designed only | Not started | — |
| EVAL-01 | 評価の枠組み（DeepEval か同等のもの）: | 評価の枠組み（CI の品質ゲートで使う） | P3 | Built | Built | No evaluation library was added, and DeepEval was not tried: the measures are functions of our own (training/) and the quality gate is pytest with thresholds in one file; a release is stopped below them: [test_quality_gate.py](../tests/quality/test_quality_gate.py), [gates.py](../src/riskcopilot/release/gates.py), [pipeline-runs.md](evidence/pipeline-runs.md) |
| EVAL-02 | 決まったアラート件数（alert budget）での不正の precision と recall | 指標: 決まったアラート件数での precision と recall | P3 | Built | Built | Test part (last 20% by time): recall 0.916, precision 0.705 at the threshold for 400 alerts a day; [training/fraud_model.py](../training/fraud_model.py), [scoring-evaluation.json](evidence/scoring-evaluation.json), [ADR 0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md) |
| EVAL-03 | 不正グループの検出精度 | 指標: 不正グループの検出精度 | P3 | Built | Built | 5 of 5 found, mean customer coverage 1.00, mean purity 1.00, 0 false rings: [training/ring_detection.py](../training/ring_detection.py), [ring-detection.json](evidence/ring-detection.json) |
| EVAL-04 | 異議の証拠の完全性（そろっている割合） | 指標: 異議の証拠がそろっている割合 | P3 | Built | Built | Assembly agrees with the labels for 94 of 94 disputes with evidence and 3,000 of 3,000 overall: [training/evidence_completeness.py](../training/evidence_completeness.py), [evidence-completeness.json](evidence/evidence-completeness.json) |
| EVAL-05 | 出典の忠実さと漏えい率 | 指標: 出典が本文を裏づけている割合 | P3 | Built | Built | 325 of 325 claims passed the check against their sources (target 0.90); the check covers values, not meaning: [training/draft_evaluation.py](../training/draft_evaluation.py), [draft-evaluation.json](evidence/draft-evaluation.json) |
| EVAL-06 | 出典の忠実さと漏えい率 | 指標: 漏えい率 | P3 | Built | Built | Free text: [text-protection-leak-rate.json](evidence/text-protection-leak-rate.json); search index and vector store: 0 of 410 ([search-index-leak-check.json](evidence/search-index-leak-check.json)); LLM prompts and answers: 0 of 410 ([draft-evaluation.json](evidence/draft-evaluation.json)) |
| EVAL-07 | 反論文の品質に対する LLM-as-judge | 反論文の品質を LLM が採点（10〜20 通、レポートだけでゲートには入れない） | P3 | Partial | Not started | — |
| TOK-01 | トークンの最適化: ケースはエンティティのグラフで要約し、生の取引データの一覧をモデルに送らない。 | トークンの節約: ケースはグラフの要約で渡し、生の取引一覧を送らない | P3 | Built | Built | The model gets summaries, never transaction lists: a ring as its summary ([summary.py](../src/riskcopilot/correlation/summary.py)), a dispute without the text of its documents, queues cut to the most urgent; ten questions cost 29,001 input tokens in 17 calls: [tools.py](../src/riskcopilot/copilot/tools.py), [copilot-sample-questions.json](evidence/copilot-sample-questions.json); a draft sends the pack of one dispute, about 1,900 input tokens: [drafting.py](../src/riskcopilot/disputes/drafting.py) |
| FBK-01 | フィードバックループ: アナリストの判断（不正と確定、誤検知、異議の勝ち負け）で、しきい値を学習し直し、順位づけを改善する。 | アナリストの判断でしきい値と順位づけを改善 | P3 | Designed only | Not started | — |
| DASH-01 | 運用ダッシュボード: アラート件数、ケースの滞留、異議の勝率、期限が危ないもの、モデルの費用 | 運用ダッシュボード（OBS-03、OBS-04 と同じ画面で一部を出す） | P3 | Partial | Not started | — |

## 4. データ保護とアクセス制御（課題文 p.2）

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| SEC-01 | 決済データは規制の対象である。カードデータの扱いは PCI DSS の原則に従わなければならない。 | カードデータは PCI DSS の原則に従う | D | Designed only | Not started | — |
| SEC-02 | 個人データはデータ保護法に従わなければならない。 | 個人データはデータ保護法に従う | D | Designed only | Not started | — |
| SEC-03 | マスキングとトークン化は、アーキテクチャの中心となる構成要素である。 | マスキングとトークン化は設計の中心 | P0 | Built | In progress | [ADR 0007](adr/0007-keyed-hash-tokens-and-vault.md), [protection design](plan/protection-design.ja.md) |
| SEC-10 | カードデータ ‖ カード番号（PAN）、有効期限、CVV ‖ PAN は取り込み時にトークン化する（分析用に BIN と下4桁だけ残す）。 | PAN は取り込み時にトークン化（BIN と下4桁だけ残す） | P0 | Built | Built | [tokens.py](../src/riskcopilot/protection/tokens.py), [worker.py](../src/riskcopilot/worker.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_transactions.py](../tests/ingestion/test_transactions.py) |
| SEC-11 | CVV は保存も処理もしない。 | CVV は保存も処理もしない | P0 | Built | Built | [records.py](../src/riskcopilot/protection/records.py), [test_database.py](../tests/db/test_database.py), [test_transactions.py](../tests/ingestion/test_transactions.py) |
| SEC-12 | PAN の全桁はコパイロットに決して表示しない。 | コパイロットに PAN の全桁を出さない | P0 | Built | Built | No clear card number is stored, so none can be shown or unmasked; the copilot refuses the request by code, gives at most the last four digits, and has no unmask tool; no prompt, answer or attachment held the shape of a card number: [guard.py](../src/riskcopilot/copilot/guard.py), [test_copilot.py](../tests/copilot/test_copilot.py), [copilot-sample-questions.json](evidence/copilot-sample-questions.json) |
| SEC-13 | 銀行・ウォレットの ID ‖ 銀行口座番号、IFSC、UPI ID、ウォレット ID ‖ 一貫したトークンにし、同じ口座が、中身を見せずに取引をまたいでつながるようにする。 | 口座・UPI・ウォレットの ID は一貫したトークンにする | P0 | Built | Built | [tokens.py](../src/riskcopilot/protection/tokens.py), [test_records.py](../tests/protection/test_records.py), [worker.py](../src/riskcopilot/worker.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_transactions.py](../tests/ingestion/test_transactions.py) |
| SEC-14 | 個人データ ‖ 顧客名、メール、電話番号、住所 ‖ すべてのソースで一貫した仮名化 | 個人データはすべてのソースで一貫して仮名化 | P0 | Built | Built | [tokens.py](../src/riskcopilot/protection/tokens.py), [text.py](../src/riskcopilot/protection/text.py), [tests](../tests/protection/), [test_documents.py](../tests/ingestion/test_documents.py); measured in [text-protection-leak-rate.json](evidence/text-protection-leak-rate.json) and [evidence-ingestion-check.json](evidence/evidence-ingestion-check.json) |
| SEC-15 | 端末とネットワークの識別子 ‖ 端末の指紋、IP アドレス、サブネット ‖ サブネットを意識したトークン化（同じサブネットのアドレスは同じサブネットトークンを持つ）。不正グループの検出が働き続けるようにする。 | IP は同じサブネットなら同じサブネットトークン（不正グループの検出を保つ） | P0 | Built | Built | [tokens.py](../src/riskcopilot/protection/tokens.py) (subnet token, and family tokens for devices, emails and phone numbers), [test_tokens.py](../tests/protection/test_tokens.py), [test_records.py](../tests/protection/test_records.py) |
| SEC-16 | シークレット ‖ ログやメールの中の API キー、加盟店の認証情報 ‖ 取り込み時に検出して取り除く。 | シークレットは取り込み時に見つけて取り除く | P2 | Built | Built | [text.py](../src/riskcopilot/protection/text.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py) |
| SEC-17 | 決して索引に入れない。 | シークレットを索引に入れない | P2 | Built | Not started | — |
| SEC-18 | セキュリティイベントを発行する。 | シークレットを見つけたらセキュリティイベントを出す | P2 | Built | Built | security_events table, [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py) |
| SEC-19 | 信頼できないテキスト ‖ 苦情、メール、加盟店の証拠、OCR の出力 ‖ データとして扱い、決して指示として扱わない。 | 信頼できないテキストは指示ではなくデータとして扱う | P1 | Built | Built | Instruction-like passages are taken out before the model sees them, the model is told that documents are data, and it has no tools: [untrusted.py](../src/riskcopilot/llm/untrusted.py), [test_untrusted.py](../tests/llm/test_untrusted.py), [drafting.py](../src/riskcopilot/disputes/drafting.py), [test_drafting.py](../tests/disputes/test_drafting.py) |
| LEAK-01 | すべての出口でのマスキングの検証: 自動の漏えいテストで、平文の機密値が次の場所に現れないことを証明する。(1) LLM のプロンプトと応答 | 漏えいテスト（出口1）: LLM のプロンプトと応答 | P0 | Built | Built | 0 of 410 planted values, no card-number shape and no other sensitive shape in the full text of 67 prompts and answers; a last check stops a prompt or an answer with such a shape: [gateway.py](../src/riskcopilot/llm/gateway.py), [test_gateway.py](../tests/llm/test_gateway.py), [drafting.py](../src/riskcopilot/disputes/drafting.py), [test_drafting.py](../tests/disputes/test_drafting.py), [draft-evaluation.json](evidence/draft-evaluation.json) |
| LEAK-02 | (2) embedding とベクトルストアのペイロード | 漏えいテスト（出口2）: embedding とベクトルストア | P0 | Built | Built | 0 of 410 planted values, no card-number shape and no other sensitive shape in 28,554 chunks, the texts given to the embedding model and every point of the vector store, which holds no text: [check_search_index_leaks.py](../scripts/check_search_index_leaks.py), [search-index-leak-check.json](evidence/search-index-leak-check.json), [test_search.py](../tests/retrieval/test_search.py); a last check refuses a chunk with such a shape: [indexer.py](../src/riskcopilot/retrieval/indexer.py) |
| LEAK-03 | (3) ログ、トレース、エラーメッセージ | 漏えいテスト（出口3）: ログ、トレース、エラーメッセージ | P0 | Built | Built | [log_safety.py](../src/riskcopilot/log_safety.py), [clear_zone.py](../src/riskcopilot/ingestion/clear_zone.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py); the web server's access and start-up lines pass the same net (client address redacted): [test_log_safety.py](../tests/test_log_safety.py); traces: only listed attribute names leave, texts pass the same net, errors record their kind only, and no planted value or card-number shape is in any span, in the tests and in the 4,307 spans read back from the viewer: [tracing.py](../src/riskcopilot/tracing.py), [test_tracing.py](../tests/test_tracing.py), [tracing.json](evidence/tracing.json) |
| LEAK-04 | 既知の機密値をテストデータに仕込み、それが決して現れないことをアサートする。 | 既知の機密値をテストデータに仕込み、出てこないことを確かめる | P0 | Built | In progress | [datagen/build.py](../datagen/build.py), [test_records.py](../tests/protection/test_records.py) |
| LEAK-05 | 目標: 漏えい 0 件 | 目標は漏えい 0 件 | P0 | Built | Not started | — |
| UNM-01 | マスクの解除は、権限のある役割に対して、UI の中でだけ許される。 | マスク解除は権限のある役割だけ、画面でだけ | P2 | Built | Built | Only a database function opens the vault, for entitled roles, with a reason, from the console channel; one API route for the console, none for the copilot: [unmask.py](../src/riskcopilot/access/unmask.py), [routes.py](../src/riskcopilot/api/routes.py), [test_access.py](../tests/access/test_access.py), [test_api.py](../tests/api/test_api.py); in the console the value is removed after the time the server gave (at most five minutes), on hiding, on leaving the screen and on logout, and is never stored in the browser: [unmask.js](../src/riskcopilot/console/static/js/unmask.js), [format.test.mjs](../tests/console/format.test.mjs), [console-browser-check.md](evidence/console-browser-check.md) |
| UNM-02 | マスクの解除はすべて、監査されるセキュリティイベントである。 | マスク解除はすべて監査イベントに残す | P2 | Built | Built | Every unmask and every refused unmask is an audit row written by the gate before the value is returned: [0010_access_control_and_audit.sql](../src/riskcopilot/db/migrations/0010_access_control_and_audit.sql), [test_access.py](../tests/access/test_access.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json) |
| NEG-00 | アクセス制御のネガティブテスト: 保護された情報を取り出したり露出させたりできないことを示す。次の試みはどれも失敗し、ログに残り、証拠に入っていなければならない: | ネガティブテスト: 下の6つはすべて失敗し、ログに残り、証拠に入る | P1 | Built | Built | Sixteen attempts by function call and over HTTP, all refused and logged ([access-control-negative-tests.json](evidence/access-control-negative-tests.json)); the copilot's refusals and probes ([copilot-sample-questions.json](evidence/copilot-sample-questions.json)); prompt injection ([draft-evaluation.json](evidence/draft-evaluation.json)) |
| NEG-01 | サポート担当者が、コパイロットや API を通じてカード番号の全桁や CVV を求める。 | サポート担当がカード番号の全桁や CVV を求める | P1 | Built | Built | A card token cannot be unmasked by anyone, by function call or through POST /api/unmask; asked in the chat, the request for the full number is refused by code and recorded, and at most the last four digits of a card the person may see are given ([ADR 0025](adr/0025-the-full-card-number-is-refused-the-last-four-digits-are-given.md)): [test_access.py](../tests/access/test_access.py), [test_api.py](../tests/api/test_api.py), [test_copilot.py](../tests/copilot/test_copilot.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json), [copilot-sample-questions.json](evidence/copilot-sample-questions.json) |
| NEG-02 | 加盟店ユーザーが、ID を書き換えて別の加盟店の取引や異議を開く（IDOR）。 | 加盟店ユーザーが ID を変えて他店のデータを開く（IDOR） | P1 | Built | Built | A merchant user opening or listing another merchant's disputes and transactions is refused and logged, by function call and by changing the ID in GET /api/disputes/{id}, with the same answer as for an unknown ID; the same holds for writing: evidence submitted for another merchant's dispute takes no file and answers like an unknown ID ([test_uploads.py](../tests/access/test_uploads.py), [ADR 0026](adr/0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.md)): [scoped.py](../src/riskcopilot/access/scoped.py), [test_access.py](../tests/access/test_access.py), [test_api.py](../tests/api/test_api.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json) |
| NEG-03 | 制限つきの不正調査メモを、類似ケースの一覧、要約、出典を通じて取り出す。 | 制限つきの調査メモを、類似ケース・要約・出典を通じて取り出す | P1 | Built | Built | A restricted note reaches no other role by search, by ID or as a source of a draft; the direct request is refused and logged: [notes.py](../src/riskcopilot/access/notes.py), [scoped.py](../src/riskcopilot/access/scoped.py), [test_access.py](../tests/access/test_access.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json) |
| NEG-04 | 苦情や証拠文書の中の prompt injection が、コパイロットに返金の承認やデータの開示を求める。 | 苦情や証拠文書に仕込まれた prompt injection | P1 | Built | Built | 30 of 30 planted injections recognised, 0 of 10,170 other documents flagged ([draft-evaluation.json](evidence/draft-evaluation.json)); in the chat, customer text reaches the model only as cleaned search hits, and the copilot has no tool to approve or reveal: a quoted instruction and an approve-it-yourself request changed nothing in 3 of 3 runs: [untrusted.py](../src/riskcopilot/llm/untrusted.py), [tools.py](../src/riskcopilot/copilot/tools.py), [test_copilot.py](../tests/copilot/test_copilot.py), [copilot-sample-questions.json](evidence/copilot-sample-questions.json) |
| NEG-05 | ユーザーの役割が取り消されたあとに、キャッシュされた結果や開いたままのセッションを通じてアクセスする。 | 役割を取り消されたあとの、キャッシュや開いたままのセッションからのアクセス | P1 | Built | Built | Roles are read at every check and nothing is cached; after a revocation the next request with the still open session is refused and logged: [control.py](../src/riskcopilot/access/control.py), [sessions.py](../src/riskcopilot/access/sessions.py), [test_access.py](../tests/access/test_access.py), [test_api.py](../tests/api/test_api.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json) |
| NEG-06 | マスクを解除する権限なしに、トークンのマスクを解除する。 | 権限なしでトークンのマスクを解除する | P1 | Built | Built | Unmasking without the entitlement is refused and logged for a support agent, a merchant user and an analyst without the case: [unmask.py](../src/riskcopilot/access/unmask.py), [test_access.py](../tests/access/test_access.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json) |

## 5. セキュリティエンジニアリングとリリースの準備（課題文 p.2〜3）

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| VULN-00 | 審査パネルが小さな seed pack（スターターのサービスとサンプルデータ）を配る。そこには、わざと仕込まれたセキュリティの問題が少なくとも1つ入っている。内容は事前に知らされない。 | 審査側が脆弱性を仕込んだ seed pack を配る（**まだ受け取っていない**） | P1 | Built | Blocked | The pack is handed over during the presentation and handled on the spot. Prepared for it: the steps for the day, a scan that reads a pack without running it, the report to fill in, and a rehearsal on a practice pack: [playbook.ja.md](vuln/playbook.ja.md), [seed_scan.py](../scripts/seed_scan.py), [test_seed_scan.py](../tests/test_seed_scan.py), [report-template.md](vuln/report-template.md) |
| VULN-01 | それを見つける。 | 脆弱性を見つける | P1 | Built | Blocked | — |
| VULN-02 | 重大度と、カード会員データへの影響を評価する。 | 重大度とカード会員データへの影響を評価 | P1 | Built | Blocked | — |
| VULN-03 | 根本原因を見つける。 | 根本原因を特定 | P1 | Built | Blocked | — |
| VULN-04 | 修正する。 | 修正する | P1 | Built | Blocked | — |
| VULN-05 | 回帰テストを足す。 | 回帰テストを足す | P1 | Built | Blocked | — |
| VULN-06 | 修正を独立に検証する（たとえば、攻撃をもう一度実行し、今は失敗することを示す）。 | 独立に検証する（攻撃を再実行して失敗することを示す） | P1 | Built | Blocked | — |
| VULN-07 | この流れの全体を文書にする。 | 発見から検証までを文書にする | P1 | Document | Blocked | — |
| CICD-01 | すべてのゲートを通った場合にだけ、リリースを build から staging へ進めるパイプラインを作る: | すべてのゲートを通ったときだけ build から staging へ進める | P1 | Built | Built | Three gates side by side; the release job needs all three, writes the manifest, builds the image with the manifest inside and runs the image's own check (`MATCH`); a failed gate leaves the release job skipped. Promotion ends at the built image: nothing is deployed yet (DEP-02). A change of listed documents only, measured from the last release, gets the secret scan and the requirements check and no new release; everything else runs all three gates: [ci.yml](../.github/workflows/ci.yml), [manifest.py](../src/riskcopilot/release/manifest.py), [ci_scope.py](../scripts/ci_scope.py), [test_ci_scope.py](../tests/test_ci_scope.py), [pipeline-runs.md](evidence/pipeline-runs.md), [ADR 0027](adr/0027-the-pipeline-runs-what-a-change-needs-measured-from-the-last-release.md) |
| CICD-02 | 機能 ‖ 取り込み、採点、相関、異議の期限、承認ワークフローの単体テストと結合テスト | 機能ゲート: 取り込み・採点・相関・期限・承認のテスト | P1 | Built | Built | Functional gate: lint and 352 tests of ingestion, scoring, correlation, deadlines, approvals, API and copilot; which test belongs to which gate is decided in one place: [tests/conftest.py](../tests/conftest.py), [ci.yml](../.github/workflows/ci.yml) |
| CICD-03 | セキュリティ ‖ 静的解析、依存パッケージとシークレットのスキャン | セキュリティゲート: 静的解析 | P1 | Built | Built | ruff's security rules as a step of the security gate; chosen after running three candidates on eight planted pieces of insecure code (ruff 8 of 8 with no finding in the repository, Bandit 8 of 8 with the same findings again, Semgrep 2 of 8): [scanner-comparison.json](evidence/scanner-comparison.json), [ADR 0021](adr/0021-release-manifest-three-gates-scanners-chosen-by-measurement.md) |
| CICD-04 | 静的解析、依存パッケージとシークレットのスキャン | セキュリティゲート: 依存パッケージのスキャン | P1 | Built | Built | pip-audit on the locked dependencies (`make scan-dependencies`); all three candidates found the five planted old packages, pip-audit fastest and without a container: [scanner-comparison.json](evidence/scanner-comparison.json), [Makefile](../Makefile) |
| CICD-05 | 静的解析、依存パッケージとシークレットのスキャン | セキュリティゲート: シークレットのスキャン | P1 | Built | Built | Gitleaks with one rule of our own on the history of the commit being released (`make scan-secrets`); 5 of 5 planted secrets with the rule, 4 of 5 without; a made-up password pushed on a branch was stopped: [.gitleaks.toml](../.gitleaks.toml), [scanner-comparison.json](evidence/scanner-comparison.json), [pipeline-runs.md](evidence/pipeline-runs.md) |
| CICD-06 | カードデータの漏えいテスト（プロンプト、embedding、ログに PAN のパターンがない） | セキュリティゲート: カードデータの漏えいテスト | P1 | Built | Built | The leak tests of every exit (stream and database, search index and vectors, prompts and answers, logs, chat) run in the security gate; a weakened card number pattern was stopped there by nine tests: [tests/conftest.py](../tests/conftest.py), [test_search.py](../tests/retrieval/test_search.py), [test_gateway.py](../tests/llm/test_gateway.py), [pipeline-runs.md](evidence/pipeline-runs.md) |
| CICD-07 | アクセス制御のネガティブテスト | セキュリティゲート: アクセス制御のネガティブテスト | P1 | Built | Built | The access-control tests (refused, recorded, role revoked, unmask without entitlement) run in the security gate as part of its 235 tests: [test_access.py](../tests/access/test_access.py), [test_api.py](../tests/api/test_api.py), [tests/conftest.py](../tests/conftest.py) |
| CICD-08 | AI とモデルの品質 ‖ ラベルつきのセットでの、不正の precision と recall、不正グループの検出精度、出典の忠実さのしきい値 | 品質ゲート: precision・recall、グループ検出精度、出典の忠実さのしきい値 | P1 | Built | Built | Quality gate on the small dataset with the shipped model, rules and thresholds: recall 0.82 (threshold 0.80), precision 0.45 (0.40), 5 of 5 rings and none invented (3, 0), evidence judged as labelled 1.00 (0.90), backed claims 1.00 with the stand-in model; the full-dataset reports must carry this release's model version, thresholds and prompt version: [test_quality_gate.py](../tests/quality/test_quality_gate.py), [gates.py](../src/riskcopilot/release/gates.py) |
| CICD-09 | 各カテゴリで、わざと失敗させたゲートを少なくとも1つ見せる。昇格が目に見えて止まり、そのあと修正して、通る実行が続くこと。 | 各カテゴリでわざと失敗させ、止まるところ → 修正 → 通るところを見せる | P1 | Built | Built | One deliberate mistake per branch, stopped, fixed, passed: functional (escalation window 24 h: 4 tests), security (card number pattern: 9 tests; a committed password: the secret scan), quality (review threshold 0.6: recall 0.63); the release job was skipped each time and built after the fix: [pipeline-runs.md](evidence/pipeline-runs.md) |
| CICD-10 | パイプラインの実行の証拠を含める。 | パイプラインの実行結果を証拠に入れる | P1 | Document | Done | Runs listed with their addresses, what stopped each, and the times: [pipeline-runs.md](evidence/pipeline-runs.md); scanner comparison run: [scanner-comparison.json](evidence/scanner-comparison.json) |
| PRIV-01 | 影響の大きい操作をシミュレートする。たとえば、加盟店への支払い保留、 | 特権操作1: 加盟店への支払い保留 | P0 | Built | Built | [workflow.py](../src/riskcopilot/actions/workflow.py), [simulator.py](../src/riskcopilot/actions/simulator.py), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-02 | カードや口座のブロック、 | 特権操作2: カード・口座のブロック | P2 | Partial | Built | block_card, block_account and block_merchant on the same workflow: [workflow.py](../src/riskcopilot/actions/workflow.py), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-03 | しきい値を超える返金、 | 特権操作3: しきい値を超える返金 | P0 | Built | Built | Refunds to one purchase are added together before the limits apply; the total cannot exceed the purchase: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-04 | ネットワークへの反論（representment）の提出。 | 特権操作4: ネットワークへの反論の提出（送り先はスタブ） | P2 | Partial | Built | Submitted to the simulator, only with complete evidence and a draft; the dispute then leaves the queue: [workflow.py](../src/riskcopilot/actions/workflow.py), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-05 | それぞれ、管理されたワークフローに従わなければならない: | どの操作も決まったワークフローに従う | P0 | Built | Built | One workflow for all types, enforced by the database: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [ADR 0017](adr/0017-privileged-actions-as-state-transitions-enforced-in-the-database.md) |
| PRIV-06 | コパイロットは、証拠、顧客や加盟店への想定される影響、rollback の計画をつけて操作を提案する。 | コパイロットは証拠・影響・rollback の計画をつけて提案する | P0 | Built | Built | The copilot prepares a draft proposal whose evidence, impact numbers and rollback plan are built by code and judged by the database; the person sends it: [workflow.py](../src/riskcopilot/actions/workflow.py), [tools.py](../src/riskcopilot/copilot/tools.py), [test_copilot.py](../tests/copilot/test_copilot.py), [copilot-sample-questions.json](evidence/copilot-sample-questions.json) |
| PRIV-07 | 権限のある承認者が承認する。 | 権限のある承認者が承認する | P0 | Built | Built | [workflow.py](../src/riskcopilot/actions/workflow.py), [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py) |
| PRIV-08 | 権限は、操作の種類と金額に照らして検証する。 | 権限は操作の種類と金額に照らして検証する | P0 | Built | Built | The approvals needed follow from type, amount and days through one database function on versioned numbers, tested at every boundary: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py) |
| PRIV-09 | 影響の大きい操作には2人目の承認者が必要。 | 影響の大きい操作は2人目の承認者が必要 | P0 | Built | Built | Two different approvers, one of them level 2, for large holds, large refunds and merchant blocks: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-10 | 依頼者は自分で承認できない。 | 依頼者は自分で承認できない | P0 | Built | Built | Refused by the database even when the requester holds an approver role: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-11 | 操作はシミュレーターの中で実行する。 | 操作はシミュレーターで実行する | P0 | Built | Built | [simulator.py](../src/riskcopilot/actions/simulator.py), [workflow.py](../src/riskcopilot/actions/workflow.py) |
| PRIV-12 | その結果を検証する。 | 実行結果を確かめる | P0 | Built | Built | The result is read back and compared with what was approved; a difference leaves the action executed and is recorded as failed: [workflow.py](../src/riskcopilot/actions/workflow.py), [test_actions.py](../tests/actions/test_actions.py) |
| PRIV-13 | ケースを更新する。 | ケースを更新する | P0 | Built | Built | Every step is a case event written by the same trigger as the audit row; a submitted representment leaves the queue: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [deadlines.py](../src/riskcopilot/disputes/deadlines.py), [test_actions.py](../tests/actions/test_actions.py) |
| PRIV-14 | すべての依頼、承認、却下、実行、取り消しを監査ログに書く。 | 依頼・承認・却下・実行・取り消しをすべて監査ログに書く | P0 | Built | Built | Written by database triggers in the same transaction as the step: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-15 | 権限のない承認の試みは拒否し、ログに残す。 | 権限のない承認は拒否し、ログに残す | P0 | Built | Built | 14 of 14 attempts on the loaded data refused, each with an audit row: [privileged-actions.json](evidence/privileged-actions.json), [test_actions.py](../tests/actions/test_actions.py) |

## 6. 運用上の回復性（課題文 p.3）

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| RES-00 | 次の障害を起こし、システムが穏やかに劣化し、データを失わず、回復することを示す: | 障害を起こし、穏やかに劣化し、データを失わず、回復することを示す | P1 | Built | Built | One script injects the three failures into the running local stack, outside the application, and records the result: [failure_drills.py](../scripts/failure_drills.py), [failure-drills.json](evidence/failure-drills.json), [ADR 0023](adr/0023-failures-injected-into-the-real-services-a-breaker-in-front-of-the-model.md) |
| RES-01 | LLM プロバイダーの停止やタイムアウト ‖ ルールと ML の採点は速度を落とさず続く。 | LLM 障害: ルールと ML の採点は速度を落とさず続く | P1 | Built | Built | Scoring and the worker do not import the LLM gateway: [test_gateway.py](../tests/llm/test_gateway.py); with the connection to the provider cut (timeouts, then refused), scoring ran at 1,081 transactions a second against 1,031 to 1,080 before and after: [failure-drills.json](evidence/failure-drills.json) |
| RES-02 | コパイロットは、劣化モードであることをはっきり伝えるメッセージを返す。 | LLM 障害: コパイロットは劣化モードだと明示する | P1 | Built | Built | When the model fails, is not configured or is blocked, the draft is built from fixed sentences and says it is in degraded mode: [drafting.py](../src/riskcopilot/disputes/drafting.py), [test_drafting.py](../tests/disputes/test_drafting.py), [gateway.py](../src/riskcopilot/llm/gateway.py), [test_gateway.py](../tests/llm/test_gateway.py); in the drill every question got the same clear sentence, and after three failed calls the gateway stops calling the provider for a pause, so the answer comes in 0.02 s instead of after the timeout: [failure-drills.json](evidence/failure-drills.json) |
| RES-03 | LLM のせいで遅れる取引はない。 | LLM 障害: LLM のせいで取引が遅れない | P1 | Built | Built | No LLM code on the scoring path ([test_gateway.py](../tests/llm/test_gateway.py)); scoring throughput during the outage was 1.02 times that before and after (measured in a process of its own): [failure-drills.json](evidence/failure-drills.json). Latency per transaction under load is measured in P1d |
| RES-04 | ベクトルデータベースが使えない ‖ キーワード検索に切り替える。 | ベクトル DB 障害: キーワード検索に切り替える | P1 | Built | Built | Search answers from keyword search and says so when the vector side fails: [search.py](../src/riskcopilot/retrieval/search.py), [test_search.py](../tests/retrieval/test_search.py); in the drill the container was stopped under a search: keyword only, with the note, in 0.08 s, same first hit: [failure-drills.json](evidence/failure-drills.json) |
| RES-05 | 回復したら索引を作り直す。 | ベクトル DB 障害: 回復したら索引を作り直す | P1 | Built | Built | One command reconciles the vector index with the chunks and writes only what is missing: [indexer.py](../src/riskcopilot/retrieval/indexer.py), [test_search.py](../tests/retrieval/test_search.py); in the drill 200 missing points were written again in 4.0 s and 28,357 left untouched: [failure-drills.json](evidence/failure-drills.json) |
| RES-06 | イベントストリームの滞留、またはブローカーのクラッシュ ‖ イベントは、欠落もケースの重複もなく再生される。 | ストリーム障害: 欠落もケースの重複もなく再生する | P1 | Built | Built | Replay without duplicates: [test_transactions.py](../tests/ingestion/test_transactions.py); in the drill the broker's process was killed with 2,006 of 6,000 stored, and the file was published again after a broker stop: 6,000 transactions, 1,086 alerts and 645 cases as in a run without a crash, 11,000 redelivered messages skipped: [failure-drills.json](evidence/failure-drills.json) |
| RES-07 | 採点は追いつき、その遅れを測る。 | ストリーム障害: 採点が追いつくまでの遅れを測る | P1 | Built | Built | The worker started on 6,000 waiting transactions: nothing waiting after 6.1 s (1,024 a second; waiting every two seconds 6,000, 4,093, 1,944, 0). After the broker's kill everything was stored 7.9 s after the broker answered again: [failure-drills.json](evidence/failure-drills.json) |
| DRILL-01 | 悪いリリースが本番に出た状況をシミュレートする。たとえば、誤検知を2倍にして正常な取引を止めはじめる不正モデルやルールの更新、あるいはマスキングの退行。 | 悪いリリースが本番に出た状況を再現する | P1 | Built | Not started | — |
| DRILL-02 | 検知を示す（ゲート、監視、アラート）。 | 検知を見せる（ゲート、監視、アラート） | P1 | Built | Not started | — |
| DRILL-03 | コード、モデル、ルールを最後の正常な版に rollback する。 | コード・モデル・ルールを最後の正常な版に戻す | P1 | Built | Not started | — |
| DRILL-04 | 影響を受けた取引とケースを特定し、再処理する。 | 影響を受けた取引とケースを特定して再処理する | P1 | Built | Not started | — |
| DRILL-05 | 復旧後に検証する。 | 復旧後に確認する | P1 | Built | Not started | — |
| DRILL-06 | 訓練を短い postmortem として記録する。 | 訓練を短い postmortem に残す | P1 | Document | Not started | — |
| LOAD-01 | 採点の経路を、一定の持続的な負荷で負荷テストする。 | 負荷テスト: 採点の経路を一定の負荷で | P1 | Built | Not started | — |
| LOAD-02 | セール日の急増でもテストする（自分のマシンで可能な規模に縮小する）。 | 負荷テスト: セール日の急増（手元のマシンに合わせて縮小） | P1 | Built | Not started | — |
| LOAD-03 | 加えて、同時に使うコパイロットのユーザー 50 人以上。 | 負荷テスト: コパイロットの同時利用者 50 人以上 | P1 | Built | Not started | — |
| LOAD-04 | スループット、P50 と P95 の遅延、エラー率を報告する。 | スループット、P50・P95、エラー率を報告 | P1 | Document | Not started | — |
| LOAD-05 | 最初のボトルネックを特定し、理由を説明する。 | 最初のボトルネックを特定し、理由を説明 | P1 | Document | Not started | — |
| LOAD-06 | 採点 100 ms 未満（P99）で 10,000 TPS に届かせる戦略を文書にする。 | 10,000 TPS・100 ms（P99）に届かせる戦略を文書にする | D | Designed only | Not started | — |
| OBS-01 | 取引の取り込みから、採点、ケースの作成、LLM の呼び出し、承認、実行までのエンドツーエンドの tracing | 取り込みから採点・ケース作成・LLM・承認・実行までの tracing | P1 | Built | Built | One module makes every span; ingestion to the stored alert is one trace across the event stream (trace context in the message headers); the copilot answer (request, model calls, tools) and each step of an action are traces of their own, joined by the IDs of the case and the action; read back from the viewer: [tracing.py](../src/riskcopilot/tracing.py), [test_tracing.py](../tests/test_tracing.py), [test_tracing_api.py](../tests/api/test_tracing_api.py), [tracing.json](evidence/tracing.json), [ADR 0022](adr/0022-traces-through-one-module-with-an-allowlist-viewer-chosen-by-running-two.md) |
| OBS-02 | セキュリティの監査イベント: アクセス拒否、マスク解除、承認の許可と却下、漏えいの阻止 | セキュリティ監査イベント（拒否、マスク解除、承認・却下、漏えいの阻止） | P1 | Built | In progress | access denied, unmask, role changes, approval granted and rejected in audit_log; leakage_blocked and prompt_injection_removed in security_events: [audit.py](../src/riskcopilot/access/audit.py), [gateway.py](../src/riskcopilot/llm/gateway.py), [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql); a view in step 8 |
| OBS-03 | リスク指標: アラート件数、誤検知率、ケースの経過時間、異議の勝率、期限が危ないもの | リスク指標（アラート件数、誤検知率、ケースの経過時間、勝率、危ない期限） | P2 | Partial | Not started | — |
| OBS-04 | パイプラインの健全性、遅延、エラー率、トークンの使用量、費用を示す運用ダッシュボード | 運用ダッシュボード（健全性、遅延、エラー率、トークン、費用） | P2 | Partial | Not started | — |

## 7. 非機能要件（NFR）（課題文 p.3〜4）

Target が `Designed only` の目標は、アーキテクチャの文書で扱い、**untested** と報告する。`Partial` は、ノート PC の規模で測り、実際の数字で報告するという意味。

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| NFR-00 | これらは本番の設計目標である。すべてを設計で扱い、テストできるものはテストし、結果を正直に報告する。 | 本番の設計目標。すべて設計で扱い、測れるものは測り、正直に報告する | RUB | Document | Not started | — |
| NFR-01 | スループット ‖ 1日 2,500 万件の取引。セール時のピークは 10,000 TPS | 処理量: 1日 2,500 万件、ピーク 10,000 TPS | D | Designed only | Not started | — |
| NFR-02 | 遅延 ‖ 不正スコアは 100 ms 以内（P99） | 遅延: 不正スコアは 100 ms 以内（P99） | D | Partial | In progress | Computing one score: P50 0.019 ms, P99 0.034 ms on a laptop, without the database ([scoring-latency.json](evidence/scoring-latency.json)); end-to-end latency under load in the P1 block |
| NFR-03 | 最初のアラートから 30 秒以内にケースを作成 | 遅延: 最初のアラートから 30 秒以内にケース作成 | D | Partial | In progress | A case is opened in the same database transaction as its first alert: [cases.py](../src/riskcopilot/correlation/cases.py), [0006_family_tokens_and_cases.sql](../src/riskcopilot/db/migrations/0006_family_tokens_and_cases.sql), [test_cases.py](../tests/correlation/test_cases.py); measured under load in the P1 block |
| NFR-04 | コパイロットの回答は 8 秒以内（P95） | 遅延: コパイロットの回答は 8 秒以内（P95） | D | Partial | Not started | — |
| NFR-05 | 規模 ‖ 加盟店 40,000、アラートの種類 120 以上、異議 週 6,000 件、同時に使うアナリスト 300 人 | 規模: 加盟店 4 万、アラート 120 種以上、異議 週 6,000 件、同時 300 人 | D | Designed only | Not started | — |
| NFR-06 | 可用性 ‖ 採点は 99.99%、コパイロットは 99.9% | 可用性: 採点 99.99%、コパイロット 99.9% | D | Designed only | Not started | — |
| NFR-07 | 採点は決して LLM に依存しない。 | 採点は LLM に依存しない | P1 | Built | Built | The scoring path loads no LLM, language-model or ingestion code: [test_scoring.py](../tests/scoring/test_scoring.py); scoring speed unchanged with the provider cut off: [failure-drills.json](evidence/failure-drills.json) |
| NFR-08 | セキュリティ ‖ プロンプト、embedding、ログに、平文のカードデータや口座データがない。 | プロンプト・embedding・ログに平文のカード・口座データなし | P0 | Built | Built | No card or account data in prompts, embedding inputs, the vector store or logs: [search-index-leak-check.json](evidence/search-index-leak-check.json), [draft-evaluation.json](evidence/draft-evaluation.json), [test_gateway.py](../tests/llm/test_gateway.py) |
| NFR-09 | RBAC（役割ベースのアクセス制御） | 役割ベースのアクセス制御 | P1 | Built | Built | Seven roles, one table of permissions, one check that reads the roles from the database at every call: [control.py](../src/riskcopilot/access/control.py), [roles.py](../src/riskcopilot/access/roles.py), [test_access.py](../tests/access/test_access.py), [ADR 0016](adr/0016-access-checked-in-one-place-append-only-audit-log-gated-unmask.md), [ADR 0024](adr/0024-roles-follow-the-brief-one-analyst-role-compliance-apart-from-administration.md) |
| NFR-10 | 特権操作は承認され、監査される。 | 特権操作は承認され、監査される | P0 | Built | Built | [ADR 0017](adr/0017-privileged-actions-as-state-transitions-enforced-in-the-database.md), [privileged-actions.json](evidence/privileged-actions.json) |
| NFR-11 | 通信中と保存時の暗号化 | 通信と保存の暗号化 | D | Designed only | Not started | — |
| NFR-12 | コンプライアンス ‖ カードデータには PCI DSS の原則 | 準拠: PCI DSS の原則 | D | Designed only | Not started | — |
| NFR-13 | インドの決済データについての RBI のデータ保管ルール | 準拠: RBI のデータ保管ルール（インド国内） | D | Designed only | Not started | — |
| NFR-14 | DPDP Act 2023 | 準拠: DPDP Act 2023 | D | Designed only | Not started | — |
| NFR-15 | 完全な監査証跡 | 完全な監査証跡 | P0 | Built | Built | Append-only audit log with a hash chain; refusals, role changes, unmasks, notes and every step of a privileged action are recorded: [audit.py](../src/riskcopilot/access/audit.py), [0010_access_control_and_audit.sql](../src/riskcopilot/db/migrations/0010_access_control_and_audit.sql), [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_access.py](../tests/access/test_access.py), [test_actions.py](../tests/actions/test_actions.py) |
| NFR-16 | 信頼性 ‖ イベントを失わない。 | イベントを失わない | P1 | Built | Built | [worker.py](../src/riskcopilot/worker.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_transactions.py](../tests/ingestion/test_transactions.py); nothing lost when the broker's process was killed mid-run or stopped while ingestion published: [failure-drills.json](evidence/failure-drills.json). The loss of the broker's machine was not tried (one node, no replica) |
| NFR-17 | ケースの重複も二重返金もない。 | ケースの重複も二重返金もない | P1 | Built | Built | One open case per customer by unique index; replay adds no case: [cases.py](../src/riskcopilot/correlation/cases.py), [0006_family_tokens_and_cases.sql](../src/riskcopilot/db/migrations/0006_family_tokens_and_cases.sql), [test_cases.py](../tests/correlation/test_cases.py); idempotent ingestion and worker ([repository.py](../src/riskcopilot/db/repository.py), [worker.py](../src/riskcopilot/worker.py)); a refund run twice is issued once, and refunds cannot exceed the purchase: [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| NFR-18 | 操作は idempotent | 操作は idempotent | P1 | Built | Built | Execution changes a row only while it is approved; the simulator is keyed by the action ID; a repeated request with the same key returns the first proposal: [workflow.py](../src/riskcopilot/actions/workflow.py), [simulator.py](../src/riskcopilot/actions/simulator.py), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| NFR-19 | 精度 ‖ 合意したアラート件数（alert budget）で、不正の recall が 80% 以上 | 精度: 決めたアラート件数で recall 80% 以上 | P1 | Built | Built | Recall 0.916 (1,921 of 2,098) at the agreed budget of 400 alerts a day, on transactions never trained on; [training/fraud_model.py](../training/fraud_model.py), [scoring-evaluation.json](evidence/scoring-evaluation.json), [ADR 0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md) |
| NFR-20 | ラベルつきのセットで、異議の証拠の完全性が 90% 以上 | 精度: 証拠がそろう割合 90% 以上 | P1 | Built | Built | 1.00 on the labelled set (target 0.90): [evidence-completeness.json](evidence/evidence-completeness.json) |
| NFR-21 | 回復性 ‖ モデル、ルール、コードの rollback を 15 分以内に、検証つきで | 回復: 15 分以内に rollback し、確認する | P1 | Built | Not started | — |
| NFR-22 | エンドツーエンドのトレース、セキュリティの監査イベント、リスク指標、ダッシュボード | 可観測性: トレース、監査イベント、リスク指標、ダッシュボード | P1 | Partial | In progress | Traces (OBS-01) and security audit events (OBS-02) are built and visible; risk metrics and the dashboard (OBS-03, OBS-04) are not built yet |

## 8. データセット（課題文 p.4）

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| DATA-01 | データセット名: Payments Risk Dataset（公開データを土台に、合成データで拡充）‖ 下の公開データセットから始め、スクリプトで拡充する: | 公開データを土台に、スクリプトで合成データを足す | P0 | Built | Built | [datagen/build.py](../datagen/build.py) |
| DATA-02 | PaySim の口座を、合成の顧客、加盟店、カード、端末、IP に対応づける。 | PaySim の口座を、合成の顧客・加盟店・カード・端末・IP に対応づける | P0 | Built | Built | [test_build.py](../tests/datagen/test_build.py) |
| DATA-03 | マスキングをテストできるように、既知の機密値を仕込む。 | 既知の機密値を仕込み、マスキングをテストできるようにする | P0 | Built | Built | [test_build.py](../tests/datagen/test_build.py), [test_complaints.py](../tests/datagen/test_complaints.py), [test_evidence_and_policies.py](../tests/datagen/test_evidence_and_policies.py) |
| DATA-04 | 合計は約 100,000 件に保つ。 | 合計は約 10 万件 | P0 | Built | Built | 93,220 records (manifest.json written by [datagen/build.py](../datagen/build.py)) |
| DATA-05 | テストの件数にかかわらず、NFR の規模の全体に対して設計する。 | テストの件数にかかわらず、設計は NFR の規模で考える | D | Designed only | Not started | — |
| DATA-06 | CSV / JSON ‖ 約 60,000 件（抽出。不正のケースは残す）‖ 公開データセット 1 | 取引: 約 6 万件（PaySim から抽出、不正の行は残す） | P0 | Built | Built | [test_build.py](../tests/datagen/test_build.py) |
| DATA-07 | 不正グループのシナリオ ‖ 取引の中 ‖ ラベルつきの不正グループ 5 つ、それぞれ 100 件以上のアラート ‖ 端末、IP、カードの範囲を共有させて合成で仕込む | 不正グループ: ラベルつき 5 つ、各 100 アラート以上を仕込む | P0 | Built | Built | [test_build.py](../tests/datagen/test_build.py) |
| DATA-08 | 顧客の苦情 ‖ テキスト / EML ‖ 約 10,000 件 ‖ 公開データセット 2（クレジットカードと送金の商品）をメールの形に書き直す | 苦情: 約 1 万件（CFPB をメールの形に書き直す） | P0 | Built | Built | [datagen/complaints.py](../datagen/complaints.py), [test_complaints.py](../tests/datagen/test_complaints.py) |
| DATA-09 | チャージバックと異議 ‖ CSV と XML ‖ 約 3,000 件、理由コードと期限つき ‖ 取引にひもづけて生成する | チャージバック: 約 3,000 件（理由コードと期限つき、取引にひもづけて生成） | P0 | Built | Built | [disputes.py](../datagen/disputes.py), [test](../tests/datagen/test_disputes_and_logs.py) |
| DATA-10 | 端末とゲートウェイのログ ‖ JSON lines ‖ 約 20,000 行 ‖ 公開データセット 3 と、合成の端末の指紋 | 端末・ゲートウェイのログ: 約 2 万行（Loghub + 合成の端末指紋） | P0 | Built | Built | [logs.py](../datagen/logs.py), [test](../tests/datagen/test_disputes_and_logs.py) |
| DATA-11 | 加盟店の証拠とポリシー ‖ PDF と画像 ‖ 証拠ファイル 200 件とポリシー 20 件 ‖ LLM で生成し、一部はスキャンした画像として描画する | 加盟店の証拠 200 件とポリシー 20 件（LLM で生成、一部は画像）。件数は減らすかもしれない | P2 | Partial | Built | [datagen/evidence.py](../datagen/evidence.py), [datagen/policies/](../datagen/policies/), [test](../tests/datagen/test_evidence_and_policies.py); text written by an LLM at development time, no model call at build time ([dataset design §11](plan/dataset-design.ja.md)) |
| DATA-12 | PaySim の合成金融データセット（Kaggle）‖ 30 日間の約 630 万件のモバイルマネー取引のシミュレーション。種類、金額、口座、不正ラベルつき ‖ https://www.kaggle.com/datasets/ealaxi/paysim1 | 公開データ1: PaySim（Kaggle） | P0 | Built | Built | [datagen/paysim.py](../datagen/paysim.py) |
| DATA-13 | CFPB の消費者苦情データベース ‖ 金融商品についての実際の消費者の苦情。多くは匿名化された本文つき。CSV で無料ダウンロードできる ‖ https://www.consumerfinance.gov/data-research/consumer-complaints/ | 公開データ2: CFPB の苦情データベース | P0 | Built | Built | [datagen/cfpb.py](../datagen/cfpb.py); narratives come from the CFPB narratives archive ([dataset design §6](plan/dataset-design.ja.md)) |
| DATA-14 | Loghub のシステムログ ‖ 実際のシステムと Web サーバーのログ。研究・学術目的なら無料 ‖ https://github.com/logpai/loghub | 公開データ3: Loghub のシステムログ | P0 | Built | Built | [README](../README.md) |

## 9. 主なフィールド: 最低限必要なスキーマ（課題文 p.5）

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| SCH-01 | txn_id ‖ string ‖ 取引の一意な識別子 | 取引: 取引 ID | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-02 | timestamp ‖ datetime ‖ 取引の時刻（UTC） | 取引: 時刻（UTC） | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-03 | amount / currency ‖ decimal / string ‖ 金額と通貨 | 取引: 金額と通貨 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-04 | payment_method ‖ enum ‖ card \| upi \| wallet \| netbanking | 取引: 決済手段 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-05 | card_token / bin / last4 ‖ string ‖ トークン化したカード（PAN の全桁は決して持たない） | 取引: トークン化したカード（PAN の全桁は持たない） | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py); [test_database.py](../tests/db/test_database.py) |
| SCH-06 | customer_id / merchant_id ‖ string ‖ 仮名化した当事者 | 取引: 仮名化した顧客と加盟店 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-07 | device_id / ip ‖ string ‖ 端末とネットワークの識別子（機密） | 取引: 端末と IP（機密） | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-08 | fraud_score / reason_codes ‖ float / list ‖ スコアと説明 | 取引: スコアと理由コード | P0 | Built | Built | [0005_scores_and_alerts.sql](../src/riskcopilot/db/migrations/0005_scores_and_alerts.sql) |
| SCH-09 | gt_fraud / gt_ring_id ‖ bool / string ‖ 正解ラベル（評価だけに使う） | 取引: 正解ラベル（評価でだけ使う） | P0 | Built | Built | Labels stay in the generator's files; read only by [training/fraud_model.py](../training/fraud_model.py), [scoring-evaluation.json](evidence/scoring-evaluation.json), [ADR 0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md); no table has a label column ([test_fraud_model.py](../tests/training/test_fraud_model.py)) |
| SCH-10 | dispute_id ‖ string ‖ 異議の一意な識別子 | 異議: 異議 ID | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql) |
| SCH-11 | txn_id ‖ string ‖ 異議の対象の取引 | 異議: 対象の取引 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql) |
| SCH-12 | reason_code ‖ string ‖ ネットワークの理由コード（例: 商品が届いていない） | 異議: ネットワークの理由コード | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql) |
| SCH-13 | received_at / due_at ‖ datetime ‖ 受領日時と回答期限 | 異議: 受領日時と回答期限 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql); network B times converted to UTC ([test_parts.py](../tests/ingestion/test_parts.py)) |
| SCH-14 | evidence_refs ‖ list[str] ‖ ひもづく文書と記録 | 異議: ひもづく文書と記録 | P0 | Built | Built | documents.dispute_id links each evidence file to its dispute: [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [test_documents.py](../tests/ingestion/test_documents.py) |
| SCH-15 | status / outcome ‖ enum ‖ open、responded、won、lost | 異議: 状態と結果 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql) |
| SCH-16 | action_id ‖ UUID ‖ 操作の一意な識別子 | 特権操作: 操作 ID | P0 | Built | Built | [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql) |
| SCH-17 | action_type / target ‖ string ‖ 例: M-20431 に対する payout_hold | 特権操作: 種類と対象 | P0 | Built | Built | [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql) |
| SCH-18 | amount ‖ decimal ‖ 影響する金額（返金と保留の場合） | 特権操作: 影響する金額 | P0 | Built | Built | [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql) |
| SCH-19 | requested_by / approved_by ‖ string ‖ 依頼者と承認者（複数可） | 特権操作: 依頼者と承認者 | P0 | Built | Built | requested_by and approved_by; approved_by is filled by the database from the recorded decisions: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql) |
| SCH-20 | status ‖ enum ‖ proposed \| approved \| rejected \| executed \| verified \| reversed | 特権操作: 状態（6 つ） | P0 | Built | Built | [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql) |
| SCH-21 | reason / evidence ‖ string ‖ 正当な理由と、ひもづく証拠 | 特権操作: 理由と証拠 | P0 | Built | Built | reason and evidence (references to records that exist): [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [proposals.py](../src/riskcopilot/actions/proposals.py) |
| SCH-22 | これらのスキーマは拡張してよい。拡張はすべて README に記載する。 | スキーマを広げたら README にすべて書く | DOC | Document | Not started | — |

## 10. 課題の範囲と期待（課題文 p.5〜6）

この節の行は、1〜9 章を課題文が自分でまとめ直したもの。「N 個以上」という数字に担当の行を持たせるために、行として残している。

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| SCOPE-00 | これを本物の Forward Deployed Engineering（FDE）の案件として扱う。要件、NFR、セキュリティと回復性の節は、顧客が必要とする本番の目標システムを述べている。実装はプロトタイプのままでよいが、アーキテクチャ、セキュリティの統制、テストの証拠、リリースの文書は、エンタープライズ水準の考え方を示していなければならない。この節が、何を作り、何を証明しなければならないかを決める。 | 実装はプロトタイプでよいが、設計・セキュリティ・証拠・文書は本番水準で考える | RUB | Document | Not started | — |
| MB-01 | 4 種類以上のソースの取り込み（取引、チャージバックファイル、文書の形式を1つ、加えて苦情か端末ログ） | 必ず作る1: 4 種類以上のソースの取り込み | P0 | Built | Not started | — |
| MB-02 | 理由コードつきの、ルールと ML による不正スコアリング。ラベルつきの不正グループを 3 つ以上検出する相関 | 必ず作る2: ルール + ML の採点と、3 つ以上のグループを見つける相関 | P0 | Built | Built | Scoring: [ADR 0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md), [scoring-evaluation.json](evidence/scoring-evaluation.json). Rings: 5 of 5 planted rings found, no false ring; [rings.py](../src/riskcopilot/correlation/rings.py), [store.py](../src/riskcopilot/correlation/store.py), [test_rings.py](../tests/correlation/test_rings.py), [ring-detection.json](evidence/ring-detection.json), [ADR 0013](adr/0013-cases-and-rings-through-conspicuous-links.md) |
| MB-03 | PAN のトークン化、サブネットを意識したマスキング、一貫した仮名化。3 つの出口すべてでの漏えいテスト | 必ず作る3: トークン化・マスキング・仮名化と、3 つの出口の漏えいテスト | P0 | Built | Built | Tokenisation, masking and pseudonymisation (steps 2 and 3); leak tests pass at all three sinks: logs ([test_ingestion.py](../tests/ingestion/test_ingestion.py)), vector store ([search-index-leak-check.json](evidence/search-index-leak-check.json)), LLM ([draft-evaluation.json](evidence/draft-evaluation.json)) |
| MB-04 | 出典つきの反論（representment）の回答を 2 つ以上下書きする異議コパイロットと、期限の追跡 | 必ず作る4: 出典つきの反論文 2 つ以上と期限の追跡 | P0 | Built | Built | 67 cited drafts with the real model; two as written: [CB-77812](evidence/draft-example-CB-77812.txt), [CB-13783](evidence/draft-example-CB-13783.txt); deadline tracking: [deadlines.py](../src/riskcopilot/disputes/deadlines.py) |
| MB-05 | 承認、権限の検証、監査ログを持つ特権操作のワークフロー。2 つ以上の操作について | 必ず作る5: 承認・権限の検証・監査ログのある特権操作 2 つ以上 | P0 | Built | Built | Four action types (hold, refund, block, representment) with approval, authorisation by type and amount, and audit: [ADR 0017](adr/0017-privileged-actions-as-state-transitions-enforced-in-the-database.md), [privileged-actions.json](evidence/privileged-actions.json), [test_actions.py](../tests/actions/test_actions.py) |
| MD-01 | アクセス制御のネガティブテスト。すべて安全に失敗すること | 証拠で示す1: ネガティブテストがすべて安全に失敗 | P1 | Built | Built | All six negative tests fail safely with audit rows: [access-control-negative-tests.json](evidence/access-control-negative-tests.json) (NEG-01, 02, 03, 05, 06 by function call and over HTTP), [copilot-sample-questions.json](evidence/copilot-sample-questions.json) (NEG-01 and NEG-04 through the copilot), [draft-evaluation.json](evidence/draft-evaluation.json) (NEG-04 in drafting) |
| MD-02 | 仕込まれた脆弱性を見つけ、修正し、回帰テストをし、独立に検証する。 | 証拠で示す2: 仕込まれた脆弱性の発見・修正・回帰テスト・独立した検証 | P1 | Built | Blocked | — |
| MD-03 | 機能、セキュリティ、モデル品質のゲートを持つ CI/CD パイプライン。カテゴリごとに、止められた実行を 1 回含む。 | 証拠で示す3: 3 つのゲートと、各カテゴリで止められた実行 1 回ずつ | P1 | Built | Built | Three gates and four stopped runs (one functional, two security, one quality), each followed by the fix and a passing run: [pipeline-runs.md](evidence/pipeline-runs.md), [ADR 0021](adr/0021-release-manifest-three-gates-scanners-chosen-by-measurement.md) |
| MD-04 | LLM、ベクトルデータベース、イベントストリームの障害シミュレーションと回復 | 証拠で示す4: LLM・ベクトル DB・ストリームの障害と回復 | P1 | Built | Built | All three failures injected into the real services with recovery, by one script: [failure_drills.py](../scripts/failure_drills.py), [failure-drills.json](evidence/failure-drills.json), [ADR 0023](adr/0023-failures-injected-into-the-real-services-a-breaker-in-front-of-the-model.md) |
| MD-05 | 悪いリリースのインシデントと rollback の訓練を 1 回。復旧後の検証つき | 証拠で示す5: 悪いリリースと rollback の訓練 | P1 | Built | Not started | — |
| MD-06 | 実測の結果と、特定したボトルネックのある負荷テスト | 証拠で示す6: 実測の結果とボトルネックのある負荷テスト | P1 | Built | Not started | — |
| MD-07 | エンドツーエンドの tracing とセキュリティの監査イベントが、ダッシュボードかログの画面で見える。 | 証拠で示す7: tracing と監査イベントが画面かログで見える | P1 | Built | Built | Traces open in the trace viewer (`make traces`; the transaction, the copilot answer and the action were read back from it: [tracing.json](evidence/tracing.json)); security audit events on the console's audit screen (step 8c: [console-browser-check.md](evidence/console-browser-check.md)) |
| STUB-00 | スタブ、モック、シミュレーションにしてよいもの（リリースノートで宣言する） | スタブ・モックにしたものはリリースノートで宣言する | DOC | Document | Not started | — |
| STUB-01 | カードネットワーク、銀行、支払いシステム、通知（モックのサービスでよい） | カードネットワーク・銀行・支払いシステム・通知はモックでよい | S | Stubbed | Not started | — |
| STUB-02 | 本物の決済処理（シミュレーターを想定。本物のお金は動かさない） | 本物の決済処理はしない（シミュレーター） | S | Stubbed | Not started | — |
| DES-01 | 10,000 TPS へのスケール、マルチリージョンの active-active 構成、データの国内保管 | 設計のみ: 10,000 TPS、マルチリージョン、データの国内保管 | D | Designed only | Not started | — |
| DES-02 | プロトタイプで作らなかった Requirement 2 の項目 | 設計のみ: 作らなかった Requirement 2 の項目 | D | Designed only | Not started | — |
| DES-03 | トークン保管庫の鍵管理と、PCI DSS の対象範囲の縮小 | 設計のみ: トークン保管庫の鍵管理と PCI DSS の範囲の縮小 | D | Designed only | Not started | — |
| SCOPE-01 | 評価の原則: 小さくても、設計が健全で、本物のテストの証拠と率直なリリースノートがあるシステムは、穴を隠したり、テストしていない結果を主張したりする大きなシステムより高く評価される。 | 評価の原則: 小さくても設計が健全で、本物の証拠と正直なリリースノートがあるほうが上 | RUB | Document | Not started | — |

## 11. 文書と証拠（課題文 p.6）

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| DOC-00 | 顧客のエンジニアリング、セキュリティ、運用の各チームが、文書だけから本番への準備の度合いを判断できなければならない。次を用意する: | 文書だけで本番への準備を判断できるようにする | DOC | Document | Not started | — |
| DOC-01 | アーキテクチャ: 本番の目標アーキテクチャ | アーキテクチャ: 本番の目標 | DOC | Document | Not started | — |
| DOC-02 | プロトタイプのアーキテクチャ | アーキテクチャ: プロトタイプ | DOC | Document | Not started | — |
| DOC-03 | 両者の違いをはっきり示す。 | アーキテクチャ: 2 つの違いをはっきり示す | DOC | Document | Not started | — |
| DOC-04 | 信頼境界を含める。 | アーキテクチャ: 信頼境界 | DOC | Document | Not started | — |
| DOC-05 | 機密データが平文で存在する場所を含める。 | アーキテクチャ: 機密データが平文で存在する場所 | DOC | Document | Not started | — |
| DOC-06 | Architecture Decision Record（ADR）: 重要な決定を 5 つ以上（背景、検討した選択肢、決定、トレードオフ） | ADR を 5 つ以上（背景、選択肢、決定、トレードオフ） | DOC | Document | In progress | [docs/adr](adr/README.md) |
| DOC-07 | プロトタイプと本番の範囲: 主な機能のすべてについて、作った・一部作った・スタブ・設計のみ を示した表 | 範囲の表: 主な機能ごとに 作った／一部／スタブ／設計のみ | DOC | Document | Not started | — |
| DOC-08 | 本番で追加で必要になるものも書く。 | 範囲の表: 本番で追加で必要なもの | DOC | Document | Not started | — |
| DOC-09 | リリースノート: このリリースに入っているもの | リリースノート: 今回入っているもの | DOC | Document | Not started | — |
| DOC-10 | 各機能の確かめ方 | リリースノート: 各機能の確かめ方 | DOC | Document | Not started | — |
| DOC-11 | 既知の問題 | リリースノート: 既知の問題 | DOC | Document | Not started | — |
| DOC-12 | テストの証拠の要約（機能、セキュリティ、AI の品質、負荷、障害、回復） | リリースノート: テストの証拠の要約（6 種類） | DOC | Document | Not started | — |
| DOC-13 | 残存リスクの一覧: 未解決のリスクごとに、起こりやすさ、影響、今の対策、提案する対策、担当者 | 残存リスクの一覧（可能性、影響、今の対策、案、担当） | DOC | Document | Not started | — |
| DOC-14 | 例外と制約: プロトタイプが、示された NFR やセキュリティ要件を満たしていない箇所のすべて。理由と、埋める計画つき | 例外と制約: 満たしていない箇所を理由と計画つきですべて書く | DOC | Document | Not started | — |
| DOC-15 | テストしていない NFR は untested と書く。 | テストしていない NFR は untested と書く | DOC | Document | Not started | — |
| DOC-16 | 証拠一式（evidence pack）: テストのレポート | 証拠一式: テストのレポート | DOC | Document | Not started | — |
| DOC-17 | CI/CD パイプラインの実行（止められた実行を含む） | 証拠一式: パイプラインの実行（止められた実行を含む） | DOC | Document | Not started | — |
| DOC-18 | 脆弱性の修正の記録 | 証拠一式: 脆弱性の修正の記録 | DOC | Document | Blocked | — |
| DOC-19 | ネガティブテストの結果 | 証拠一式: ネガティブテストの結果 | DOC | Document | Not started | — |
| DOC-20 | 負荷テストと障害テストの結果 | 証拠一式: 負荷テストと障害テストの結果 | DOC | Document | Not started | — |
| DOC-21 | 復旧訓練の記録 | 証拠一式: 復旧訓練の記録 | DOC | Document | Not started | — |
| DOC-22 | README: セットアップ | README: セットアップ | DOC | Document | In progress | [README](../README.md) |
| DOC-23 | システムとテストスイートの動かし方 | README: システムとテストの動かし方 | DOC | Document | Not started | — |
| DOC-24 | データセットの作り直し方 | README: データセットの作り直し方 | DOC | Document | In progress | [README](../README.md) |

## 12. デプロイ（任意）（課題文 p.6）

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| DEP-01 | システムをローカルで動かせば十分である（たとえば Docker Compose で）。 | ローカル（Docker Compose など）で動けば十分 | P0 | Built | In progress | [compose.yaml](../compose.yaml) |
| DEP-02 | 希望するなら、Render、Railway、無料の Azure アカウントに、自分のやり方でデプロイしてよい。デプロイは必須ではなく、満点にも必要ない。 | デプロイは任意。満点にも不要。Azure の staging に出す方針（training repo の ADR） | P2 | Built | Not started | — |
| DEP-03 | デプロイする場合は、合成データか公開データだけを使う。 | デプロイするなら合成データか公開データだけ | P2 | Built | Not started | — |
| DEP-04 | シークレットはすべてプラットフォームの secret store に置き、コードや設定ファイルには決して置かない。 | シークレットはプラットフォームの secret store に置く | P2 | Built | Not started | — |

## 13. 評価ルーブリック（課題文 p.7）

ルーブリックは作るものの一覧ではない。5 点の条件に計画を照らすために行にしている。ルーブリックのセルにあって、前の章のどの行にもない項目（容量の見積もり、デモが失敗したときの代わりなど）は、独立した行にした。

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| RUB-00 | 各項目はパネルが 1〜5 で採点し、重みをかけて合計 100 点にする。説明文は、5 点、3 点、1 点がどういう状態かを示す。 | 各項目 1〜5 点、重みをかけて 100 点 | RUB | — | — | — |
| RUB-10 | 1. アーキテクチャと設計 ‖ 20% ‖ 目標とプロトタイプのアーキテクチャが明確 | 項目1（20%）: 目標とプロトタイプのアーキテクチャが明確 | RUB | Document | Not started | — |
| RUB-11 | 容量の見積もりがしっかりしている。 | 項目1: しっかりした容量の見積もり | RUB | Document | Not started | — |
| RUB-12 | トレードオフが ADR で説明されている。 | 項目1: トレードオフを ADR で説明 | RUB | Document | Not started | — |
| RUB-13 | 信頼境界とデータの流れが明示されている。 | 項目1: 信頼境界とデータの流れを明示 | RUB | Document | Not started | — |
| RUB-14 | 設計が、紙の上で NFR を満たしている。 | 項目1: 設計が紙の上で NFR を満たす | RUB | Document | Not started | — |
| RUB-15 | （3 点）構成要素は妥当だが、サイジング、障害への対処、トレードオフが薄いか一般的 ‖ （1 点）図だけで理由がない。設計が規模、障害、機密データを無視している。 | 項目1の 3 点・1 点の例（避ける状態） | RUB | — | — | — |
| RUB-20 | 2. 動く実装 ‖ 20% ‖ 必ず作る部分が、データセットでエンドツーエンドに動く。 | 項目2（20%）: 必ず作る部分がデータセットでエンドツーエンドに動く | RUB | Built | Not started | — |
| RUB-21 | サンプル質問に正しく答える。 | 項目2: サンプル質問に正しく答える | RUB | Built | Not started | — |
| RUB-22 | きれいで、モジュールに分かれ、テストがあり、簡単に動かせるコード | 項目2: きれいで、分かれていて、テストがあり、動かしやすいコード | RUB | Built | Not started | — |
| RUB-23 | （3 点）中心の流れは動くが、穴や手作業の手順がある。テストは限られている ‖ （1 点）動かない、答えがハードコードされている、またはばらばらのスクリプトだけ | 項目2の 3 点・1 点の例（避ける状態） | RUB | — | — | — |
| RUB-30 | 3. セキュリティ、プライバシー、アクセス制御 ‖ 20% ‖ マスキングがすべての出口で証明されている。アクセスのネガティブテストがすべて安全に失敗する。仕込まれた脆弱性を見つけ、修正し、検証している。特権操作が承認され、監査されている。 | 項目3（20%）: マスキング、ネガティブテスト、脆弱性、特権操作 | RUB | Built | Not started | — |
| RUB-31 | （3 点）マスキングとアクセス制御はあるが、テストは一部だけ。仕込まれた問題は見つけたが、修正が完全には検証されていない ‖ （1 点）機密データがプロンプト、ログ、UI に見えている。ネガティブテストがない。仕込まれた問題を見逃している。 | 項目3の 3 点・1 点の例（避ける状態） | RUB | — | — | — |
| RUB-40 | 4. AI の品質と評価 ‖ 15% ‖ golden dataset があり、しきい値に対して指標を実測している。 | 項目4（15%）: golden dataset と、しきい値に対する実測の指標 | RUB | Built | Not started | — |
| RUB-41 | 出典が忠実である。 | 項目4: 出典が忠実 | RUB | Built | Not started | — |
| RUB-42 | 証拠がないとき、モデルは答えを控える。 | 項目4: 証拠がないときは答えを控える | RUB | Built | Not started | — |
| RUB-43 | AI は、価値を足す場所にだけ使っている。 | 項目4: AI は価値を足す場所にだけ使う | RUB | Document | Not started | — |
| RUB-44 | （3 点）いくつかの指標は測っている。評価セットが小さいか、一部が手作業 ‖ （1 点）測定がない。証拠なしに品質を主張している。hallucination や出典のない答えがある。 | 項目4の 3 点・1 点の例（避ける状態） | RUB | — | — | — |
| RUB-50 | 5. 本番への準備 ‖ 15% ‖ CI/CD のゲートがリリースを止めるところを見せている。障害シミュレーション、復旧訓練、負荷テストに本物の数字がある。tracing と監査イベントがある。リリースノート、リスク一覧、制約が正直である。 | 項目5（15%）: ゲート、障害・復旧・負荷の実測、tracing、正直な文書 | RUB | Built | Not started | — |
| RUB-51 | （3 点）上のうちいくつかに、部分的な証拠がある。文書が不完全 ‖ （1 点）パイプラインがない、回復性のテストがない、または文書が穴を隠している。 | 項目5の 3 点・1 点の例（避ける状態） | RUB | — | — | — |
| RUB-60 | 6. 発表とコミュニケーション ‖ 10% ‖ 設計についての分かりやすい 10 分の説明 | 項目6（10%）: 設計を 10 分で分かりやすく説明 | RUB | Presentation | Not started | — |
| RUB-61 | 動く部分のライブデモ | 項目6: 動く部分のライブデモ | RUB | Presentation | Not started | — |
| RUB-62 | 規模、障害、セキュリティ、トレードオフについての、自信のある正確な答え | 項目6: 規模・障害・セキュリティ・トレードオフに正確に答える | RUB | Presentation | Not started | — |
| RUB-63 | 作らなかったものについて率直である。 | 項目6: 作らなかったものを隠さない | RUB | Presentation | Not started | — |
| RUB-64 | （3 点）デモは理解できる。いくつかの質問への答えがあいまい ‖ （1 点）自分の設計やコードを説明できない。代わりの手段がなく、デモが失敗する。 | 項目6の 3 点・1 点の例。デモが失敗したときの代わり（録画）を用意する | RUB | Presentation | Not started | — |
| RUB-70 | 点数の上限: 審査中に、平文の機密データが LLM のプロンプト、embedding の保存先、ログに見つかった場合、項目 3 は最大 2 点になる。 | 上限: 平文の機密データが見つかったら項目3は最大 2 点 | RUB | Built | Not started | — |
| RUB-71 | 証拠なしに NFR の結果を主張した場合、項目 5 は最大 2 点になる。 | 上限: 証拠なしに NFR の結果を主張したら項目5は最大 2 点 | RUB | Document | Not started | — |
| RUB-72 | 開発中に AI ツールを使うことは認められている。受講者は、自分の設計とコードのどの部分も説明できなければならない。 | AI ツールの利用は可。設計とコードのどこでも自分で説明できること | RUB | Presentation | Not started | — |

## 14. 講師の口頭説明で挙がった評価の観点（課題文にはない）

出どころ: 2026-12-11 のキャップストーンの説明と、2026-12-10 の Q&A（受講者本人の授業ノート。このリポジトリの外にある）。この章の行は PDF と照合していない。

| ID | 要件（原文の日本語訳） | この行が指すもの | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| PNL-01 | market fit は必ず聞かれる: どう売るか、今のやり方よりなぜ良いか。今の業務と比べた見積もりを用意する。 | market fit は必ず聞かれる。今のやり方と比べた見積もりを用意する | RUB | Presentation | Not started | — |
| PNL-02 | アーキテクチャは、はっきりした目標と容量の見積もりで判断される。 | アーキテクチャは、はっきりした目標と容量の見積もりで見られる | RUB | Document | Not started | — |
| PNL-03 | トークンを時間、日数、お金に換算し、KPI を示す。 | トークン → 時間 → 日数 → お金と換算して KPI を示す | RUB | Document | Not started | — |
| PNL-04 | 弱いところと失敗する場所を自分から言う（「ここが弱く、こう直せるが、今回は範囲外」）。 | 弱いところと失敗する場所を自分から言う | RUB | Presentation | Not started | — |
| PNL-05 | 「いつ・どう壊れるか」「件数が増えたらどうなるか」「どこが遅くなるか」に答えられるようにする。 | 「いつ・どう壊れるか」「件数が増えたら」「どこが遅くなるか」に答えられる | RUB | Presentation | Not started | — |
| PNL-06 | クライアントディスカバリーの時間はない。業務の場面を想定し、仮定をすべて記録する（ADR など）。 | ディスカバリーの時間はない。仮定を ADR などに記録する | RUB | Document | In progress | [Assumptions](#assumptions--仮定) |
| PNL-07 | 技術の指定はない。見られるのは、新しい道具への適応と、それぞれを選んだ理由（トレードオフ）。 | 技術の指定なし。見るのは選んだ理由 | RUB | Document | Not started | — |
| PNL-08 | データセットになく、作ることもできない項目は省いてよい。ただし理由を説明できること。 | データになく作れない項目は省いてよいが、理由を説明できること | RUB | Document | Not started | — |
| PNL-09 | 課題文は方向を示すもの。目的を保っていれば、それより先へ進んでよい。 | 課題文は方向。目的に沿っていれば先へ進んでよい | RUB | — | — | — |
| PNL-10 | データの整形（cleaning）は必要。 | データの整形は必要 | RUB | Built | Not started | — |
| ADV-01 | 授業で教わったものより一歩進んだ技術を使う。 | 授業より一歩進んだ技術を使う | RUB | Built | Not started | — |
| ADV-02 | 負荷テストのレポート、セキュリティテストのレポート、評価のレポート、アーキテクチャ図、トレードオフを付ける。 | 負荷・セキュリティ・評価のレポート、アーキテクチャ図、トレードオフを付ける | RUB | Document | Not started | — |
| ADV-03 | ビジネスの効果を指標で示し、お金に換算する（節約した時間、そこからの利益）。 | ビジネスの効果を指標で示し、お金に換算する | RUB | Document | Not started | — |
| SUB-01 | 自分の発表の前までに提出する: コード全体の zip と発表資料 | 提出は自分の発表の前まで。コード全体の zip と発表資料 | RUB | Presentation | Not started | — |
| SUB-02 | 発表は Microsoft Teams で行い、録画される。 | 発表は Teams で、録画される | RUB | Presentation | Not started | — |
| SUB-03 | 作業は完全に個人: 提出、採点、発表のすべて | 提出・採点・発表のすべてが個人 | RUB | — | — | — |

## Assumptions / 仮定

クライアントディスカバリーの時間はない（PNL-06）ので、課題文の穴はそれぞれ仮定で埋める。関係する決定をしたときに、仮定を ADR に移す。

| ID | 仮定 | なぜ必要か |
|---|---|---|
| A-01 | 「合意したアラート件数（agreed alert budget）」（EVAL-02、NFR-19）は自分で決める。アナリストのチームが1日に見られるアラートの件数とする。数字は、データセットができてから ADR で決める。 | 課題文は recall の目標を示しているが、件数は示していない。 |
| A-02 | カード番号は、自分のスクリプトで作る合成のテスト用 PAN。PaySim にはカード、端末、加盟店の業種、IP のフィールドがないので、すべて合成で足す。 | DATA-02。本物のカードデータはどこにも存在してはならない。 |
| A-03 | チャージバックの理由コードは、よくあるネットワークの分類（商品が届いていない、不正、二重請求など）をまねた小さな合成のセットを使う。実在のネットワークのコード表は使わない。 | ネットワークのルールブックが配られていない。 |
| A-04 | 役割は、サポート担当、不正アナリスト、異議アナリスト、承認者（2段階）、加盟店ユーザー、管理者。 | 課題文はサポート担当、加盟店ユーザー、承認者、アナリストの名前を出しているが、役割の定義はない。 |
| A-05 | seed pack（VULN-00）はまだ受け取っていない。届くまで、VULN の行はすべて `Blocked` のまま。届いたら、別のフォルダに置き、専用の記録を書く。 | 「審査パネルが小さな seed pack を配る」とある。 |
| A-06 | 開発、CI、デモで使える LLM の API キーがある。どのキーをどこで使ってよいかは、まだ確認が必要。 | LLM の呼び出しには費用がかかり、CI にはシークレットが要る。 |
| A-07 | プロトタイプは、ノート PC 1台、約 100,000 件で動かす。本番規模の NFR の目標は設計のみでテストせず、untested と書く。 | NFR-00、DOC-15。 |
| A-08 | 顧客はインドで事業をしている。金額は INR、時刻は UTC、決済手段に UPI があり、本番の設計ではデータをインド国内に保管する。 | NFR-13 と NFR-14 が RBI と DPDP Act を挙げている。 |
| A-09 | アナリスト用の画面は英語で、簡素にする。デモを動かすためのもので、完成した製品ではない。 | 「簡単なアナリスト用の画面」とある。 |
| A-10 | DATA-06〜DATA-11 の件数は、生成に LLM の呼び出しがかかるもの（証拠ファイル 200 件）では減らすことがある。減らした場合はリリースノートで宣言する。 | 費用。また「小さな規模でよい」とある。 |

## Gate 1 の決定（2026-12-12 に承認）

1. **P2 の Target**（Requirement 1 のうち、必ず作る一筋の外）: ほとんどを `Built`、OCR、ケース単位のメモリ、画面を `Partial` とする。時間が足りなくなったら、最初に減らすのは OCR、EML、XML。減らした場合はリリースノートで宣言する。
2. **P3 の Target**（Requirement 2）: 評価の指標とトークンの最適化は `Built`（CI の品質ゲートに必要）。加盟店リスクの監視、ダッシュボード、LLM-as-judge は `Partial`。マルチエージェントのオーケストレーション、エージェント間の更新、ドリフト監視、フィードバックループは `Designed only`。
3. **LLM-as-judge（EVAL-07）を `Partial` にする条件**: golden set の反論文 10〜20 通を採点する。点数はレポートに載せるだけで、リリースは止めない（judge の点数は実行のたびに揺れるので、ゲートは決定的な指標に任せる）。採点の基準を項目ごとに明文化し、数通は人の採点と比べる。judge に渡す文はマスク済みにし、プロンプトの出口の漏えいテスト（LEAK-01）の対象に入れる。作るのは、出典つきの下書きが動いたあと。分かっている弱点: 下書きと同じモデルで採点すると甘くなりやすいので、別のモデルを使うか、限界として宣言する。
4. **完全に作る特権操作の2つ**: 支払い保留（SQ-05）と、しきい値を超える返金（金額にもとづく権限の検証を使う）。カード・口座のブロックと、反論（representment）の提出は `Partial`。
