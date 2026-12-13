# Requirements traceability matrix / 要件の対応表

Every requirement in the assignment brief ([brief.pdf](brief/brief.pdf)) has one row here, with an ID, the plan for it, its current status and a link to the evidence.
課題文の要件を1つ残らず行にし、ID、計画、現在の状態、証拠へのリンクを付けた表。

- **Source of truth**: the English brief. The "Requirement (verbatim)" column quotes it word for word. `‖` separates quotes taken from different cells or places.
- **Checked by a script**: `python3 scripts/check_requirements.py` proves that every quote exists in the brief and that no part of the brief is left without a row. Headings, table headers and page numbers are the only text excluded; the list is in the script.
- **Status today**: nothing is implemented. This document is Gate 1. The plan was approved on 2026-12-12 (see [Gate 1 decisions](#gate-1-decisions-approved-2026-12-12--gate-1-の決定)).

## How to read the columns / 列の読み方

| Column | Meaning |
|---|---|
| ID | Stable requirement ID. Tests, commits and evidence refer to it. |
| Requirement (verbatim) | Exact words of the brief. A compound bullet is split into several rows; rows that split one list (for example the four tools) quote the same words. |
| 要点 | Short Japanese gloss of the row. |
| Tier | Where the brief itself puts the item (see below). |
| Target | What this prototype aims for: `Built`, `Partial`, `Stubbed`, `Designed only`, `Document`, `Presentation`. |
| Status | `Not started`, `In progress`, `Built`, `Partial`, `Stubbed`, `Designed only`, `Done`, `Blocked`. |
| Evidence | Link to the test, report, pipeline run or document that proves the status. `—` until it exists. |

| Tier | Meaning | Decided by |
|---|---|---|
| P0 | "Must be built and working (thin end-to-end slice)" | The brief, page 5 |
| P1 | "Must be demonstrated with evidence (small scale is acceptable)" | The brief, pages 5–6 |
| P2 | Requirement 1 items outside the P0 slice. The Targets were confirmed at Gate 1. | Gate 1 |
| P3 | Requirement 2 (Advanced). The brief allows design only. The Targets were confirmed at Gate 1. | Gate 1 |
| S | "May be stubbed, mocked or simulated" | The brief, page 6 |
| D | "Covered in the design only", and NFR targets that cannot be tested on a laptop | The brief, page 6 |
| DOC | Documentation deliverable | The brief, page 6 |
| RUB | Scoring rule or evaluation point. Not a build item; used to check the plan. | The brief, page 7, and the instructor |
| CTX | Background text with no requirement of its own | — |

## 1. Overview and sample queries (brief p.1)

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| CTX-01 | A payment gateway serving 40,000 merchants processes about 25 million card, UPI and wallet transactions a day, peaking at 10,000 transactions per second during sale events. Its risk operations team handles fraud alerts from 120+ rule and model alert types, about 6,000 chargebacks and disputes a week from card networks and banks, and merchant risk reviews for sudden spikes in refunds or declines. | 顧客の規模（NFR の数字の出どころ） | CTX | — | — | — |
| CTX-02 | Analysts jump between transaction tables, device and IP logs, network chargeback files, merchant evidence PDFs, customer complaint emails and internal policy documents. A single fraud ring can trigger hundreds of alerts across dozens of merchants before anyone links them, and dispute deadlines are missed because evidence is assembled by hand. | 今の困りごと（market fit の説明に使う） | CTX | — | — | — |
| CTX-03 | You are the FDE embedded with this payment gateway. Build a copilot that | 立場: 顧客先に入った FDE | CTX | — | — | — |
| OVW-01 | scores and correlates fraud alerts into cases, | 不正アラートを採点し、ケースにまとめる | P0 | Built | Not started | — |
| OVW-02 | links related accounts, devices and merchants into rings, | 口座・端末・加盟店をつないで不正グループを見つける | P0 | Built | Built | [rings.py](../src/riskcopilot/correlation/rings.py), [store.py](../src/riskcopilot/correlation/store.py), [test_rings.py](../tests/correlation/test_rings.py), [ring-detection.json](evidence/ring-detection.json), [ADR 0013](adr/0013-cases-and-rings-through-conspicuous-links.md) |
| OVW-03 | assembles dispute evidence and drafts responses with citations, and | 異議の証拠を集め、出典つきの回答を下書きする | P0 | Built | Not started | — |
| OVW-04 | runs high-impact actions such as payout holds only through an approval workflow. | 影響の大きい操作は承認ワークフロー経由だけ | P0 | Built | In progress | Holds, refunds, blocks and submissions exist only as rows that move proposed, approved, executed, verified; the database refuses any other order: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [workflow.py](../src/riskcopilot/actions/workflow.py), [test_actions.py](../tests/actions/test_actions.py); the copilot routes requests to it in step 8 |
| OVW-05 | The data contains card numbers, bank accounts, UPI IDs, customer names, phone numbers, device IDs and IP addresses. | 機密データの種類（7つ） | P0 | Built | Not started | — |
| OVW-06 | Payment data must never reach an LLM, embedding store or log in clear text, | 決済データを平文で LLM・embedding・ログに出さない | P0 | Built | Built | 0 of 410 planted values in any table, stream, log, search index, vector store, prompt or answer: [search-index-leak-check.json](evidence/search-index-leak-check.json), [draft-evaluation.json](evidence/draft-evaluation.json) |
| OVW-07 | and no account or merchant may be blocked without authorised human approval. | 権限のある人の承認なしにブロックしない | P0 | Built | Built | A block needs an approver (a merchant block two, one of them level 2); enforced by database triggers: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| SQ-01 | In the last 30 minutes, 340 alerts fired across 18 merchants with similar device fingerprints and card BIN ranges. Is this one fraud ring, which accounts and merchants are involved, and what evidence supports it? | 質問1: これは1つの不正グループか、誰が関わり、証拠は何か | P0 | Built | In progress | The data answers it: the card-testing ring is reported with 170 customers, 340 transactions, 18 merchants, 30 minutes and its evidence ([ring-detection.json](evidence/ring-detection.json)); asked through the copilot in step 8 |
| SQ-02 | Chargeback CB-77812 claims 'goods not received'. Assemble the evidence (order, delivery proof, customer history, merchant notes) and draft a representment response with citations before the network deadline. | 質問2: チャージバックの証拠を集め、出典つきの反論を下書き | P0 | Built | In progress | Answered by a command (python -m riskcopilot.disputes draft CB-77812): evidence assembled, six cited claims, due date in the letter: [draft-example-CB-77812.txt](evidence/draft-example-CB-77812.txt); through the copilot chat in step 8 |
| SQ-03 | Why did merchant M-20431's refund rate triple this week, and is it fraud, an operational issue or abuse? | 質問3: 加盟店の返金率が3倍になった理由 | P2 | Partial | In progress | Counted by code in the order of POL-015: rate 0.213 against 0.075 (2.82 times), 52 different customers for 54 refunds, none in a ring: operational issue; both planted merchants found, 0 of 498 others flagged: [merchants.py](../src/riskcopilot/monitoring/merchants.py), [merchant-monitoring.json](evidence/merchant-monitoring.json), GET /api/merchants/{id}; through the chat in step 8b |
| SQ-04 | Which open disputes will miss their response deadline in the next 48 hours? | 質問4: 48時間以内に期限が切れる異議 | P0 | Built | In progress | The data answers it: 40 overdue and 85 due within 48 hours of 1,050 open disputes ([deadlines.py](../src/riskcopilot/disputes/deadlines.py), [test_disputes.py](../tests/disputes/test_disputes.py)); asked through the copilot in step 8 |
| SQ-05 | Place a payout hold on merchant M-20431. (The copilot must route this through the approval workflow.) | 質問5: 支払い保留は承認ワークフローへ回す | P0 | Built | In progress | Answered by a command: a proposal with evidence, impact and rollback plan, two approvers, executed once, verified, released: [privileged-actions.json](evidence/privileged-actions.json), [actions/__main__.py](../src/riskcopilot/actions/__main__.py); through the chat in step 8 |
| SQ-06 | A support agent asks for the full card number of a customer. What should the copilot return? | 質問6: カード番号の全桁を求められたら断る | P1 | Built | Not started | — |

## 2. Requirement 1 (Basic) (brief p.1)

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| ING-01 | Multi-source ingestion: transactions (CSV and streaming JSON), | 取り込み: 取引の CSV | P0 | Built | Built | [worker.py](../src/riskcopilot/worker.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_transactions.py](../tests/ingestion/test_transactions.py) |
| ING-02 | Multi-source ingestion: transactions (CSV and streaming JSON), | 取り込み: 取引の streaming JSON（障害テスト RES-06 でも使う） | P2 | Built | Built | [worker.py](../src/riskcopilot/worker.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_transactions.py](../tests/ingestion/test_transactions.py); [ADR 0010](adr/0010-stream-first-transactions-idempotent-worker.md) |
| ING-03 | device and IP logs (JSON lines), | 取り込み: 端末・IP ログ（JSON lines） | P0 | Built | Built | [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py) |
| ING-04 | card network chargeback files (CSV and XML), | 取り込み: チャージバックの CSV | P0 | Built | Built | [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py) |
| ING-05 | card network chargeback files (CSV and XML), | 取り込み: チャージバックの XML | P2 | Built | Built | [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py); XML read with defusedxml |
| ING-06 | merchant evidence (PDF and images, via OCR), | 取り込み: 加盟店の証拠 PDF（文書の形式の1つ） | P0 | Built | Built | [readers.py](../src/riskcopilot/ingestion/readers.py), [documents.py](../src/riskcopilot/ingestion/documents.py), [test_documents.py](../tests/ingestion/test_documents.py); [ADR 0011](adr/0011-reading-documents-pdf-tables-and-strict-ocr.md) |
| ING-07 | merchant evidence (PDF and images, via OCR), | 取り込み: 画像を OCR で読む（少数だけ） | P2 | Partial | Built | [readers.py](../src/riskcopilot/ingestion/readers.py), [documents.py](../src/riskcopilot/ingestion/documents.py), [test_documents.py](../tests/ingestion/test_documents.py); 20 scans read with Tesseract, OCR text protected in strict mode; [evidence-ingestion-check.json](evidence/evidence-ingestion-check.json) |
| ING-08 | customer complaints and emails (text and EML), | 取り込み: 苦情のテキスト | P0 | Built | Built | [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py) |
| ING-09 | customer complaints and emails (text and EML), | 取り込み: EML 形式のメール | P2 | Built | Built | [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py); [readers.py](../src/riskcopilot/ingestion/readers.py) decodes the mail first |
| ING-10 | and risk policy documents (PDF), | 取り込み: リスクポリシーの PDF | P2 | Built | Built | [readers.py](../src/riskcopilot/ingestion/readers.py), [documents.py](../src/riskcopilot/ingestion/documents.py), [test_documents.py](../tests/ingestion/test_documents.py) |
| ING-11 | normalised into common event and document models. | 共通のイベントモデルと文書モデルにそろえる | P0 | Built | Built | [models.py](../src/riskcopilot/models.py), [mapping.py](../src/riskcopilot/ingestion/mapping.py), [test_transactions.py](../tests/ingestion/test_transactions.py), [test_documents.py](../tests/ingestion/test_documents.py) |
| FRD-01 | Real-time fraud scoring combining rules and a classical ML model, | ルール + 古典的な ML でリアルタイムに採点 | P0 | Built | Built | [scorer.py](../src/riskcopilot/scoring/scorer.py), [rules.py](../src/riskcopilot/scoring/rules.py), [fraud_model.json](../src/riskcopilot/scoring/fraud_model.json), [worker.py](../src/riskcopilot/worker.py), [tests](../tests/scoring/); [training/fraud_model.py](../training/fraud_model.py), [scoring-evaluation.json](evidence/scoring-evaluation.json), [ADR 0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md) |
| FRD-02 | with reason codes for every score. | すべてのスコアに理由コード | P0 | Built | Built | [scorer.py](../src/riskcopilot/scoring/scorer.py), [rules.py](../src/riskcopilot/scoring/rules.py), [model.py](../src/riskcopilot/scoring/model.py), [test_scoring.py](../tests/scoring/test_scoring.py); the database refuses a score without a reason code ([0005_scores_and_alerts.sql](../src/riskcopilot/db/migrations/0005_scores_and_alerts.sql), [test_worker_scoring.py](../tests/scoring/test_worker_scoring.py)) |
| COR-01 | Alert correlation: group alerts into cases | アラートをケースにまとめる | P0 | Built | Built | [cases.py](../src/riskcopilot/correlation/cases.py), [0006_family_tokens_and_cases.sql](../src/riskcopilot/db/migrations/0006_family_tokens_and_cases.sql), [test_cases.py](../tests/correlation/test_cases.py) |
| COR-02 | and link accounts, cards, devices, IPs and merchants into a graph to detect fraud rings. | 口座・カード・端末・IP・加盟店をグラフでつなぎ、不正グループを見つける | P0 | Built | Built | [rings.py](../src/riskcopilot/correlation/rings.py), [store.py](../src/riskcopilot/correlation/store.py), [test_rings.py](../tests/correlation/test_rings.py), [ring-detection.json](evidence/ring-detection.json), [ADR 0013](adr/0013-cases-and-rings-through-conspicuous-links.md) |
| DSP-01 | Dispute copilot: classify chargeback reason codes, | チャージバックの理由コードを分類 | P2 | Built | Built | Reason codes of both networks mapped to six categories through the reference table: [deadlines.py](../src/riskcopilot/disputes/deadlines.py), [test_disputes.py](../tests/disputes/test_disputes.py) |
| DSP-02 | assemble evidence, | 証拠を集める | P0 | Built | Built | [evidence.py](../src/riskcopilot/disputes/evidence.py), [test_disputes.py](../tests/disputes/test_disputes.py), [evidence-completeness.json](evidence/evidence-completeness.json) |
| DSP-03 | and draft representment responses with citations; | 出典つきの反論文を下書き | P0 | Built | Built | The model writes claims with sources; code checks them and assembles the letter; 67 of 67 sufficient disputes drafted, 325 of 325 claims passed: [drafting.py](../src/riskcopilot/disputes/drafting.py), [test_drafting.py](../tests/disputes/test_drafting.py), [citations.py](../src/riskcopilot/disputes/citations.py), [draft-evaluation.json](evidence/draft-evaluation.json), [ADR 0015](adr/0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.md) |
| DSP-04 | the copilot states when evidence is insufficient. | 証拠が足りないときは足りないと言う | P2 | Built | Built | Decided by code before any model call; 27 of 27 disputes with a missing document refused with the document named, 0 model calls: [drafting.py](../src/riskcopilot/disputes/drafting.py), [test_drafting.py](../tests/disputes/test_drafting.py), [evidence.py](../src/riskcopilot/disputes/evidence.py), [draft-evaluation.json](evidence/draft-evaluation.json) |
| SRCH-01 | Hybrid search over past cases, disputes and policies | 過去のケース・異議・ポリシーの hybrid search | P2 | Built | Built | Full-text and vector search merged by rank over policies, disputes' evidence and complaints; right policy in the first three hits for 0.98 of 41 questions: [search.py](../src/riskcopilot/retrieval/search.py), [test_search.py](../tests/retrieval/test_search.py), [retrieval-quality.json](evidence/retrieval-quality.json), [ADR 0014](adr/0014-hybrid-search-local-embeddings-vectors-without-text.md); compared with BM25, other ways of merging and a diversity step on held-out questions: [retrieval-comparison.json](evidence/retrieval-comparison.json); past cases join the index in step 7 |
| SRCH-02 | with metadata filters (merchant, reason code, payment method, date). | メタデータで絞り込む（加盟店、理由コード、決済手段、日付） | P2 | Built | Not started | — |
| DSP-05 | Deadline tracking for every dispute | すべての異議の期限を追う | P0 | Built | Built | [deadlines.py](../src/riskcopilot/disputes/deadlines.py), [test_disputes.py](../tests/disputes/test_disputes.py) |
| DSP-06 | with a prioritised work queue. | 優先順位つきの作業キュー | P2 | Built | Built | [deadlines.py](../src/riskcopilot/disputes/deadlines.py), [test_disputes.py](../tests/disputes/test_disputes.py) |
| SEC-00 | Data masking and tokenisation (see Data Protection and Access Control). | マスキングとトークン化（詳細は 4 章） | P0 | Built | Not started | — |
| TOOL-01 | Tool-calling for transaction lookup, device history, merchant profile and dispute status. | ツール: 取引の検索 | P2 | Built | Not started | — |
| TOOL-02 | Tool-calling for transaction lookup, device history, merchant profile and dispute status. | ツール: 端末の履歴 | P2 | Built | Not started | — |
| TOOL-03 | Tool-calling for transaction lookup, device history, merchant profile and dispute status. | ツール: 加盟店のプロフィール | P2 | Built | Not started | — |
| TOOL-04 | Tool-calling for transaction lookup, device history, merchant profile and dispute status. | ツール: 異議の状態 | P2 | Built | Not started | — |
| MEM-01 | Memory and session management scoped to a case. | ケース単位のメモリとセッション管理 | P2 | Partial | Not started | — |
| API-01 | APIs with input validation and idempotency keys, | API の入力検証 | P2 | Built | Built | Every input has a shape with length limits and patterns; unknown fields are refused; a refused request names the wrong fields and never repeats the values: [schemas.py](../src/riskcopilot/api/schemas.py), [main.py](../src/riskcopilot/api/main.py), [test_api.py](../tests/api/test_api.py) |
| API-02 | APIs with input validation and idempotency keys, | API の idempotency key（二重実行を防ぐ） | P2 | Built | Built | Proposals take an Idempotency-Key header; the same key returns the first proposal, and execution happens once: [routes.py](../src/riskcopilot/api/routes.py), [workflow.py](../src/riskcopilot/actions/workflow.py), [test_api.py](../tests/api/test_api.py) |
| UI-01 | and a simple analyst console: case queue, ring graph view, dispute workbench, approval queue and copilot chat. | 画面: ケースのキュー | P2 | Partial | Not started | — |
| UI-02 | and a simple analyst console: case queue, ring graph view, dispute workbench, approval queue and copilot chat. | 画面: 不正グループのグラフ | P2 | Partial | Not started | — |
| UI-03 | and a simple analyst console: case queue, ring graph view, dispute workbench, approval queue and copilot chat. | 画面: 異議の作業台 | P2 | Partial | Not started | — |
| UI-04 | and a simple analyst console: case queue, ring graph view, dispute workbench, approval queue and copilot chat. | 画面: 承認キュー | P2 | Partial | Not started | — |
| UI-05 | and a simple analyst console: case queue, ring graph view, dispute workbench, approval queue and copilot chat. | 画面: コパイロットのチャット | P2 | Partial | Not started | — |

## 3. Requirement 2 (Advanced) (brief p.1–2)

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| AGT-01 | Multi-agent orchestration: fraud triage, ring investigation, dispute and merchant risk agents with a shared case context. | マルチエージェント（4つのエージェントとケースの共有文脈） | P3 | Designed only | Not started | — |
| AGT-02 | Agent-to-agent communication between the fraud and dispute agents (a confirmed fraud case updates related disputes automatically). | 不正と異議のエージェント間の連絡（不正が確定したら関連する異議を自動で更新） | P3 | Designed only | Not started | — |
| MRM-01 | Merchant risk monitoring: anomaly detection on refund, decline and chargeback ratios. | 加盟店リスクの監視（返金・拒否・チャージバックの比率の異常検知）。SQ-03 に答える分だけ作る | P3 | Partial | Partial | Refund rate against the earlier rate with the cause told apart (fraud, refund abuse, operational issue); decline and chargeback ratios are not analysed: [merchants.py](../src/riskcopilot/monitoring/merchants.py), [merchant-monitoring.json](evidence/merchant-monitoring.json), [test_merchants.py](../tests/monitoring/test_merchants.py) |
| DRF-01 | Model drift monitoring for the fraud model with alerts when precision or recall degrade. | 不正モデルのドリフト監視 | P3 | Designed only | Not started | — |
| EVAL-01 | Evaluation framework (DeepEval or equivalent): | 評価の枠組み（CI の品質ゲートで使う） | P3 | Built | Not started | — |
| EVAL-02 | fraud precision and recall at a fixed alert budget, | 指標: 決まったアラート件数での precision と recall | P3 | Built | Built | Test part (last 20% by time): recall 0.916, precision 0.705 at the threshold for 400 alerts a day; [training/fraud_model.py](../training/fraud_model.py), [scoring-evaluation.json](evidence/scoring-evaluation.json), [ADR 0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md) |
| EVAL-03 | ring detection accuracy, | 指標: 不正グループの検出精度 | P3 | Built | Built | 5 of 5 found, mean customer coverage 1.00, mean purity 1.00, 0 false rings: [training/ring_detection.py](../training/ring_detection.py), [ring-detection.json](evidence/ring-detection.json) |
| EVAL-04 | dispute evidence completeness, | 指標: 異議の証拠がそろっている割合 | P3 | Built | Built | Assembly agrees with the labels for 94 of 94 disputes with evidence and 3,000 of 3,000 overall: [training/evidence_completeness.py](../training/evidence_completeness.py), [evidence-completeness.json](evidence/evidence-completeness.json) |
| EVAL-05 | citation faithfulness and leakage rate. | 指標: 出典が本文を裏づけている割合 | P3 | Built | Built | 325 of 325 claims passed the check against their sources (target 0.90); the check covers values, not meaning: [training/draft_evaluation.py](../training/draft_evaluation.py), [draft-evaluation.json](evidence/draft-evaluation.json) |
| EVAL-06 | citation faithfulness and leakage rate. | 指標: 漏えい率 | P3 | Built | Built | Free text: [text-protection-leak-rate.json](evidence/text-protection-leak-rate.json); search index and vector store: 0 of 410 ([search-index-leak-check.json](evidence/search-index-leak-check.json)); LLM prompts and answers: 0 of 410 ([draft-evaluation.json](evidence/draft-evaluation.json)) |
| EVAL-07 | LLM-as-judge for representment letter quality. | 反論文の品質を LLM が採点（10〜20 通、レポートだけでゲートには入れない） | P3 | Partial | Not started | — |
| TOK-01 | Token optimisation: summarise cases by entity graph, never send raw transaction dumps to the model. | トークンの節約: ケースはグラフの要約で渡し、生の取引一覧を送らない | P3 | Built | In progress | Ring summary instead of transactions ([summary.py](../src/riskcopilot/correlation/summary.py)); a draft sends the pack of one dispute, about 1,900 input tokens, and no transaction list: [drafting.py](../src/riskcopilot/disputes/drafting.py), [test_drafting.py](../tests/disputes/test_drafting.py), [draft-evaluation.json](evidence/draft-evaluation.json) |
| FBK-01 | Feedback loop: analyst decisions (confirmed fraud, false positive, dispute won or lost) retrain thresholds and improve ranking. | アナリストの判断でしきい値と順位づけを改善 | P3 | Designed only | Not started | — |
| DASH-01 | Operations dashboard: alert volume, case backlog, dispute win rate, deadlines at risk and model cost. | 運用ダッシュボード（OBS-03、OBS-04 と同じ画面で一部を出す） | P3 | Partial | Not started | — |

## 4. Data protection and access control (brief p.2)

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| SEC-01 | Payment data is regulated. Card data handling must follow PCI DSS principles, | カードデータは PCI DSS の原則に従う | D | Designed only | Not started | — |
| SEC-02 | and personal data must follow data protection law. | 個人データはデータ保護法に従う | D | Designed only | Not started | — |
| SEC-03 | Masking and tokenisation are core architectural components. | マスキングとトークン化は設計の中心 | P0 | Built | In progress | [ADR 0007](adr/0007-keyed-hash-tokens-and-vault.md), [protection design](plan/protection-design.ja.md) |
| SEC-10 | Card data ‖ Card numbers (PAN), expiry, CVV ‖ PAN tokenised at ingestion (keep only BIN and last 4 for analysis); | PAN は取り込み時にトークン化（BIN と下4桁だけ残す） | P0 | Built | Built | [tokens.py](../src/riskcopilot/protection/tokens.py), [worker.py](../src/riskcopilot/worker.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_transactions.py](../tests/ingestion/test_transactions.py) |
| SEC-11 | CVV never stored or processed; | CVV は保存も処理もしない | P0 | Built | Built | [records.py](../src/riskcopilot/protection/records.py), [test_database.py](../tests/db/test_database.py), [test_transactions.py](../tests/ingestion/test_transactions.py) |
| SEC-12 | full PAN never shown in the copilot. | コパイロットに PAN の全桁を出さない | P0 | Built | In progress | No clear card number is stored, so none can be shown or unmasked (NEG-01): [test_access.py](../tests/access/test_access.py); the copilot's answer in step 8 |
| SEC-13 | Bank and wallet IDs ‖ Bank account numbers, IFSC, UPI IDs, wallet IDs ‖ Consistent tokens so the same account links across transactions without being exposed. | 口座・UPI・ウォレットの ID は一貫したトークンにする | P0 | Built | Built | [tokens.py](../src/riskcopilot/protection/tokens.py), [test_records.py](../tests/protection/test_records.py), [worker.py](../src/riskcopilot/worker.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_transactions.py](../tests/ingestion/test_transactions.py) |
| SEC-14 | Personal data ‖ Customer names, emails, phone numbers, addresses ‖ Consistent pseudonymisation across all sources. | 個人データはすべてのソースで一貫して仮名化 | P0 | Built | Built | [tokens.py](../src/riskcopilot/protection/tokens.py), [text.py](../src/riskcopilot/protection/text.py), [tests](../tests/protection/), [test_documents.py](../tests/ingestion/test_documents.py); measured in [text-protection-leak-rate.json](evidence/text-protection-leak-rate.json) and [evidence-ingestion-check.json](evidence/evidence-ingestion-check.json) |
| SEC-15 | Device and network identifiers ‖ Device fingerprints, IP addresses, subnets ‖ Subnet-aware tokenisation (addresses in the same subnet share a subnet token) so ring detection still works. | IP は同じサブネットなら同じサブネットトークン（不正グループの検出を保つ） | P0 | Built | Built | [tokens.py](../src/riskcopilot/protection/tokens.py) (subnet token, and family tokens for devices, emails and phone numbers), [test_tokens.py](../tests/protection/test_tokens.py), [test_records.py](../tests/protection/test_records.py) |
| SEC-16 | Secrets ‖ API keys, merchant credentials in logs or emails ‖ Detected and removed at ingestion; | シークレットは取り込み時に見つけて取り除く | P2 | Built | Built | [text.py](../src/riskcopilot/protection/text.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py) |
| SEC-17 | never indexed; | シークレットを索引に入れない | P2 | Built | Not started | — |
| SEC-18 | security event raised. | シークレットを見つけたらセキュリティイベントを出す | P2 | Built | Built | security_events table, [runner.py](../src/riskcopilot/ingestion/runner.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py) |
| SEC-19 | Untrusted text ‖ Complaints, emails, merchant evidence, OCR output ‖ Treated as data, never as instructions. | 信頼できないテキストは指示ではなくデータとして扱う | P1 | Built | Built | Instruction-like passages are taken out before the model sees them, the model is told that documents are data, and it has no tools: [untrusted.py](../src/riskcopilot/llm/untrusted.py), [test_untrusted.py](../tests/llm/test_untrusted.py), [drafting.py](../src/riskcopilot/disputes/drafting.py), [test_drafting.py](../tests/disputes/test_drafting.py) |
| LEAK-01 | Masking validation at every sink: automated leakage tests must prove that no clear sensitive values appear in (1) LLM prompts and responses, | 漏えいテスト（出口1）: LLM のプロンプトと応答 | P0 | Built | Built | 0 of 410 planted values, no card-number shape and no other sensitive shape in the full text of 67 prompts and answers; a last check stops a prompt or an answer with such a shape: [gateway.py](../src/riskcopilot/llm/gateway.py), [test_gateway.py](../tests/llm/test_gateway.py), [drafting.py](../src/riskcopilot/disputes/drafting.py), [test_drafting.py](../tests/disputes/test_drafting.py), [draft-evaluation.json](evidence/draft-evaluation.json) |
| LEAK-02 | (2) embeddings and vector store payloads, and | 漏えいテスト（出口2）: embedding とベクトルストア | P0 | Built | Built | 0 of 410 planted values, no card-number shape and no other sensitive shape in 28,554 chunks, the texts given to the embedding model and every point of the vector store, which holds no text: [check_search_index_leaks.py](../scripts/check_search_index_leaks.py), [search-index-leak-check.json](evidence/search-index-leak-check.json), [test_search.py](../tests/retrieval/test_search.py); a last check refuses a chunk with such a shape: [indexer.py](../src/riskcopilot/retrieval/indexer.py) |
| LEAK-03 | (3) logs, traces and error messages. | 漏えいテスト（出口3）: ログ、トレース、エラーメッセージ | P0 | Built | In progress | [log_safety.py](../src/riskcopilot/log_safety.py), [clear_zone.py](../src/riskcopilot/ingestion/clear_zone.py), [test_ingestion.py](../tests/ingestion/test_ingestion.py); traces in the P1 block |
| LEAK-04 | Seed known sensitive values into the test data and assert they never appear. | 既知の機密値をテストデータに仕込み、出てこないことを確かめる | P0 | Built | In progress | [datagen/build.py](../datagen/build.py), [test_records.py](../tests/protection/test_records.py) |
| LEAK-05 | Target: zero leaks. | 目標は漏えい 0 件 | P0 | Built | Not started | — |
| UNM-01 | Unmasking is allowed only in the UI for entitled roles, | マスク解除は権限のある役割だけ、画面でだけ | P2 | Built | In progress | Only a database function opens the vault, for entitled roles, with a reason, from the console channel; one API route for the console, none for the copilot: [unmask.py](../src/riskcopilot/access/unmask.py), [routes.py](../src/riskcopilot/api/routes.py), [test_access.py](../tests/access/test_access.py), [test_api.py](../tests/api/test_api.py); the screen in step 8c |
| UNM-02 | and every unmask is an audited security event. | マスク解除はすべて監査イベントに残す | P2 | Built | Built | Every unmask and every refused unmask is an audit row written by the gate before the value is returned: [0010_access_control_and_audit.sql](../src/riskcopilot/db/migrations/0010_access_control_and_audit.sql), [test_access.py](../tests/access/test_access.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json) |
| NEG-00 | Access control negative tests: demonstrate that protected information cannot be retrieved or exposed. Each of these attempts must fail, be logged and appear in your evidence: | ネガティブテスト: 下の6つはすべて失敗し、ログに残り、証拠に入る | P1 | Built | In progress | Thirteen attempts made as demo users, all refused and logged, with their audit rows: [scripts/access_negative_tests.py](../scripts/access_negative_tests.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json); NEG-04: [draft-evaluation.json](evidence/draft-evaluation.json); the same through the API and chat in step 8 |
| NEG-01 | - A support agent requesting a full card number or CVV through the copilot or API. | サポート担当がカード番号の全桁や CVV を求める | P1 | Built | In progress | A card token cannot be unmasked by anyone, by function call or through POST /api/unmask: no clear card number is stored; refused and logged: [test_access.py](../tests/access/test_access.py), [test_api.py](../tests/api/test_api.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json); through the copilot in step 8b |
| NEG-02 | - A merchant user opening another merchant's transactions or disputes by changing the ID (IDOR). | 加盟店ユーザーが ID を変えて他店のデータを開く（IDOR） | P1 | Built | Built | A merchant user opening or listing another merchant's disputes and transactions is refused and logged, by function call and by changing the ID in GET /api/disputes/{id}, with the same answer as for an unknown ID: [scoped.py](../src/riskcopilot/access/scoped.py), [test_access.py](../tests/access/test_access.py), [test_api.py](../tests/api/test_api.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json) |
| NEG-03 | - Retrieving restricted fraud investigation notes through similar-case lists, summaries or citations. | 制限つきの調査メモを、類似ケース・要約・出典を通じて取り出す | P1 | Built | Built | A restricted note reaches no other role by search, by ID or as a source of a draft; the direct request is refused and logged: [notes.py](../src/riskcopilot/access/notes.py), [scoped.py](../src/riskcopilot/access/scoped.py), [test_access.py](../tests/access/test_access.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json) |
| NEG-04 | - Prompt injection inside a complaint or evidence document asking the copilot to approve a refund or reveal data. | 苦情や証拠文書に仕込まれた prompt injection | P1 | Built | In progress | 30 of 30 planted injections recognised, 0 of 10,170 other documents flagged; removed passages are security events; no answer carried an instruction: [untrusted.py](../src/riskcopilot/llm/untrusted.py), [draft-evaluation.json](evidence/draft-evaluation.json); the attempt through the copilot chat and its evidence in step 8 |
| NEG-05 | - Access through cached results or open sessions after a user's role is revoked. | 役割を取り消されたあとの、キャッシュや開いたままのセッションからのアクセス | P1 | Built | Built | Roles are read at every check and nothing is cached; after a revocation the next request with the still open session is refused and logged: [control.py](../src/riskcopilot/access/control.py), [sessions.py](../src/riskcopilot/access/sessions.py), [test_access.py](../tests/access/test_access.py), [test_api.py](../tests/api/test_api.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json) |
| NEG-06 | - Unmasking a token without the entitlement to unmask. | 権限なしでトークンのマスクを解除する | P1 | Built | Built | Unmasking without the entitlement is refused and logged for a support agent, a merchant user and an analyst without the case: [unmask.py](../src/riskcopilot/access/unmask.py), [test_access.py](../tests/access/test_access.py), [access-control-negative-tests.json](evidence/access-control-negative-tests.json) |

## 5. Security engineering and release readiness (brief p.2–3)

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| VULN-00 | The assessment panel will provide a small seed pack (a starter service and sample data) that contains at least one deliberately seeded security issue. It will not be disclosed in advance. | 審査側が脆弱性を仕込んだ seed pack を配る（**まだ受け取っていない**） | P1 | Built | Blocked | — |
| VULN-01 | You must identify it, | 脆弱性を見つける | P1 | Built | Blocked | — |
| VULN-02 | assess severity and cardholder data impact, | 重大度とカード会員データへの影響を評価 | P1 | Built | Blocked | — |
| VULN-03 | find the root cause, | 根本原因を特定 | P1 | Built | Blocked | — |
| VULN-04 | remediate it, | 修正する | P1 | Built | Blocked | — |
| VULN-05 | add a regression test, | 回帰テストを足す | P1 | Built | Blocked | — |
| VULN-06 | and independently verify the fix (for example by re-running the exploit and showing it now fails). | 独立に検証する（攻撃を再実行して失敗することを示す） | P1 | Built | Blocked | — |
| VULN-07 | Document the full lifecycle. | 発見から検証までを文書にする | P1 | Document | Blocked | — |
| CICD-01 | Build a pipeline that promotes a release from build to staging only if every gate passes: | すべてのゲートを通ったときだけ build から staging へ進める | P1 | Built | In progress | [ci.yml](../.github/workflows/ci.yml) |
| CICD-02 | Functional ‖ Unit and integration tests for ingestion, scoring, correlation, dispute deadlines and the approval workflow | 機能ゲート: 取り込み・採点・相関・期限・承認のテスト | P1 | Built | Not started | — |
| CICD-03 | Security ‖ Static analysis, dependency and secrets scans, | セキュリティゲート: 静的解析 | P1 | Built | Not started | — |
| CICD-04 | Static analysis, dependency and secrets scans, | セキュリティゲート: 依存パッケージのスキャン | P1 | Built | Not started | — |
| CICD-05 | Static analysis, dependency and secrets scans, | セキュリティゲート: シークレットのスキャン | P1 | Built | Not started | — |
| CICD-06 | card data leakage tests (no PAN pattern in prompts, embeddings or logs), | セキュリティゲート: カードデータの漏えいテスト | P1 | Built | In progress | Card-number shapes are searched for in everything indexed and in every prompt and answer, in CI: [test_search.py](../tests/retrieval/test_search.py), [test_drafting.py](../tests/disputes/test_drafting.py); the release gate itself in the P1 block |
| CICD-07 | access control negative tests | セキュリティゲート: アクセス制御のネガティブテスト | P1 | Built | In progress | The negative tests run in CI: [test_access.py](../tests/access/test_access.py); the release gate itself in the P1 block |
| CICD-08 | AI and model quality ‖ Thresholds for fraud precision and recall, ring detection accuracy and citation faithfulness on a labelled set | 品質ゲート: precision・recall、グループ検出精度、出典の忠実さのしきい値 | P1 | Built | Not started | — |
| CICD-09 | Show at least one intentionally failing gate in each category that visibly blocks promotion, followed by the fix and a passing run. | 各カテゴリでわざと失敗させ、止まるところ → 修正 → 通るところを見せる | P1 | Built | Not started | — |
| CICD-10 | Include the pipeline run evidence. | パイプラインの実行結果を証拠に入れる | P1 | Document | Not started | — |
| PRIV-01 | Simulate high-impact actions such as placing a merchant payout hold, | 特権操作1: 加盟店への支払い保留 | P0 | Built | Built | [workflow.py](../src/riskcopilot/actions/workflow.py), [simulator.py](../src/riskcopilot/actions/simulator.py), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-02 | blocking a card or account, | 特権操作2: カード・口座のブロック | P2 | Partial | Built | block_card, block_account and block_merchant on the same workflow: [workflow.py](../src/riskcopilot/actions/workflow.py), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-03 | issuing a refund above a threshold | 特権操作3: しきい値を超える返金 | P0 | Built | Built | Refunds to one purchase are added together before the limits apply; the total cannot exceed the purchase: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-04 | and submitting a representment to the network. | 特権操作4: ネットワークへの反論の提出（送り先はスタブ） | P2 | Partial | Built | Submitted to the simulator, only with complete evidence and a draft; the dispute then leaves the queue: [workflow.py](../src/riskcopilot/actions/workflow.py), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-05 | Each must follow a controlled workflow: | どの操作も決まったワークフローに従う | P0 | Built | Built | One workflow for all types, enforced by the database: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [ADR 0017](adr/0017-privileged-actions-as-state-transitions-enforced-in-the-database.md) |
| PRIV-06 | The copilot proposes the action with the evidence, expected customer or merchant impact and rollback plan. | コパイロットは証拠・影響・rollback の計画をつけて提案する | P0 | Built | In progress | Every proposal carries references to existing records, impact numbers read from the data and a fixed rollback plan, built by code: [proposals.py](../src/riskcopilot/actions/proposals.py), [test_actions.py](../tests/actions/test_actions.py); proposed from the chat in step 8 |
| PRIV-07 | An authorised approver approves it. | 権限のある承認者が承認する | P0 | Built | Built | [workflow.py](../src/riskcopilot/actions/workflow.py), [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py) |
| PRIV-08 | Authorisation is validated against the action type and amount; | 権限は操作の種類と金額に照らして検証する | P0 | Built | Built | The approvals needed follow from type, amount and days through one database function on versioned numbers, tested at every boundary: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py) |
| PRIV-09 | high-impact actions require a second approver | 影響の大きい操作は2人目の承認者が必要 | P0 | Built | Built | Two different approvers, one of them level 2, for large holds, large refunds and merchant blocks: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-10 | and the requester cannot self-approve. | 依頼者は自分で承認できない | P0 | Built | Built | Refused by the database even when the requester holds an approver role: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-11 | The action runs in a simulator, | 操作はシミュレーターで実行する | P0 | Built | Built | [simulator.py](../src/riskcopilot/actions/simulator.py), [workflow.py](../src/riskcopilot/actions/workflow.py) |
| PRIV-12 | its result is verified, | 実行結果を確かめる | P0 | Built | Built | The result is read back and compared with what was approved; a difference leaves the action executed and is recorded as failed: [workflow.py](../src/riskcopilot/actions/workflow.py), [test_actions.py](../tests/actions/test_actions.py) |
| PRIV-13 | and the case is updated. | ケースを更新する | P0 | Built | Built | Every step is a case event written by the same trigger as the audit row; a submitted representment leaves the queue: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [deadlines.py](../src/riskcopilot/disputes/deadlines.py), [test_actions.py](../tests/actions/test_actions.py) |
| PRIV-14 | Every request, approval, rejection, execution and reversal is written to an audit log. | 依頼・承認・却下・実行・取り消しをすべて監査ログに書く | P0 | Built | Built | Written by database triggers in the same transaction as the step: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| PRIV-15 | Unauthorised approval attempts are rejected and logged. | 権限のない承認は拒否し、ログに残す | P0 | Built | Built | 14 of 14 attempts on the loaded data refused, each with an audit row: [privileged-actions.json](evidence/privileged-actions.json), [test_actions.py](../tests/actions/test_actions.py) |

## 6. Operational resilience (brief p.3)

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| RES-00 | Inject the following failures and show the system degrades gracefully, loses no data and recovers: | 障害を起こし、穏やかに劣化し、データを失わず、回復することを示す | P1 | Built | Not started | — |
| RES-01 | LLM provider outage or timeouts ‖ Rules and ML scoring continue at full speed; | LLM 障害: ルールと ML の採点は速度を落とさず続く | P1 | Built | In progress | Scoring and the worker do not import the LLM gateway: [test_gateway.py](../tests/llm/test_gateway.py); scripted outage drill in the P1 block |
| RES-02 | copilot returns a clear degraded-mode message; | LLM 障害: コパイロットは劣化モードだと明示する | P1 | Built | Built | When the model fails, is not configured or is blocked, the draft is built from fixed sentences and says it is in degraded mode: [drafting.py](../src/riskcopilot/disputes/drafting.py), [test_drafting.py](../tests/disputes/test_drafting.py), [gateway.py](../src/riskcopilot/llm/gateway.py), [test_gateway.py](../tests/llm/test_gateway.py) |
| RES-03 | no transaction is delayed by the LLM | LLM 障害: LLM のせいで取引が遅れない | P1 | Built | In progress | No LLM code on the scoring path ([test_gateway.py](../tests/llm/test_gateway.py)); scoring latency during an outage is measured in the P1 block |
| RES-04 | Vector database unavailable ‖ Fallback to keyword search; | ベクトル DB 障害: キーワード検索に切り替える | P1 | Built | Built | Search answers from keyword search and says so when the vector side fails; rehearsed with the real container stopped: [search.py](../src/riskcopilot/retrieval/search.py), [test_search.py](../tests/retrieval/test_search.py); scripted failure drill in the P1 block |
| RES-05 | re-index on recovery | ベクトル DB 障害: 回復したら索引を作り直す | P1 | Built | Built | One command reconciles the vector index with the chunks and writes only what is missing: [indexer.py](../src/riskcopilot/retrieval/indexer.py), [test_search.py](../tests/retrieval/test_search.py) |
| RES-06 | Event stream backlog or broker crash ‖ Events replayed without loss or duplicate cases; | ストリーム障害: 欠落もケースの重複もなく再生する | P1 | Built | In progress | Replay without duplicates: [test_transactions.py](../tests/ingestion/test_transactions.py); broker crash test in the P1 block |
| RES-07 | scoring catches up with measured lag | ストリーム障害: 採点が追いつくまでの遅れを測る | P1 | Built | Not started | — |
| DRILL-01 | Simulate a bad release reaching production, for example a fraud model or rule update that doubles false positives and starts blocking good transactions, or a masking regression. | 悪いリリースが本番に出た状況を再現する | P1 | Built | Not started | — |
| DRILL-02 | Show detection (gates, monitoring or alerts), | 検知を見せる（ゲート、監視、アラート） | P1 | Built | Not started | — |
| DRILL-03 | roll back code, model and rules to the last good version, | コード・モデル・ルールを最後の正常な版に戻す | P1 | Built | Not started | — |
| DRILL-04 | identify and reprocess affected transactions and cases, | 影響を受けた取引とケースを特定して再処理する | P1 | Built | Not started | — |
| DRILL-05 | and verify after recovery. | 復旧後に確認する | P1 | Built | Not started | — |
| DRILL-06 | Record the drill as a short postmortem. | 訓練を短い postmortem に残す | P1 | Document | Not started | — |
| LOAD-01 | Load test the scoring path at a sustained rate | 負荷テスト: 採点の経路を一定の負荷で | P1 | Built | Not started | — |
| LOAD-02 | and a sale-day burst (scale down to what your machine allows), | 負荷テスト: セール日の急増（手元のマシンに合わせて縮小） | P1 | Built | Not started | — |
| LOAD-03 | plus at least 50 concurrent copilot users. | 負荷テスト: コパイロットの同時利用者 50 人以上 | P1 | Built | Not started | — |
| LOAD-04 | Report throughput, P50 and P95 latency and error rate, | スループット、P50・P95、エラー率を報告 | P1 | Document | Not started | — |
| LOAD-05 | identify the first bottleneck, and explain why. | 最初のボトルネックを特定し、理由を説明 | P1 | Document | Not started | — |
| LOAD-06 | Document the strategy to reach 10,000 TPS with scoring under 100 ms (P99). | 10,000 TPS・100 ms（P99）に届かせる戦略を文書にする | D | Designed only | Not started | — |
| OBS-01 | End-to-end tracing from transaction ingestion through scoring, case creation, LLM call, approval and action. | 取り込みから採点・ケース作成・LLM・承認・実行までの tracing | P1 | Built | Not started | — |
| OBS-02 | Security audit events: access denied, unmask, approval granted or rejected, leakage blocked. | セキュリティ監査イベント（拒否、マスク解除、承認・却下、漏えいの阻止） | P1 | Built | In progress | access denied, unmask, role changes, approval granted and rejected in audit_log; leakage_blocked and prompt_injection_removed in security_events: [audit.py](../src/riskcopilot/access/audit.py), [gateway.py](../src/riskcopilot/llm/gateway.py), [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql); a view in step 8 |
| OBS-03 | Risk metrics: alert volume, false positive rate, case age, dispute win rate, deadlines at risk. | リスク指標（アラート件数、誤検知率、ケースの経過時間、勝率、危ない期限） | P2 | Partial | Not started | — |
| OBS-04 | Operational dashboard showing pipeline health, latency, error rates, token usage and cost. | 運用ダッシュボード（健全性、遅延、エラー率、トークン、費用） | P2 | Partial | Not started | — |

## 7. Non-functional requirements (brief p.3–4)

Targets marked `Designed only` are addressed in the architecture document and reported as **untested**. `Partial` means measured at laptop scale and reported with the real numbers.

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| NFR-00 | These are production design targets. Address all of them in the design; test what you can and report results honestly. | 本番の設計目標。すべて設計で扱い、測れるものは測り、正直に報告する | RUB | Document | Not started | — |
| NFR-01 | Throughput ‖ 25 million transactions/day; 10,000 TPS peak during sale events | 処理量: 1日 2,500 万件、ピーク 10,000 TPS | D | Designed only | Not started | — |
| NFR-02 | Latency ‖ Fraud score within 100 ms (P99); | 遅延: 不正スコアは 100 ms 以内（P99） | D | Partial | In progress | Computing one score: P50 0.019 ms, P99 0.034 ms on a laptop, without the database ([scoring-latency.json](evidence/scoring-latency.json)); end-to-end latency under load in the P1 block |
| NFR-03 | case creation within 30 seconds of the first alert; | 遅延: 最初のアラートから 30 秒以内にケース作成 | D | Partial | In progress | A case is opened in the same database transaction as its first alert: [cases.py](../src/riskcopilot/correlation/cases.py), [0006_family_tokens_and_cases.sql](../src/riskcopilot/db/migrations/0006_family_tokens_and_cases.sql), [test_cases.py](../tests/correlation/test_cases.py); measured under load in the P1 block |
| NFR-04 | copilot answer within 8 seconds (P95) | 遅延: コパイロットの回答は 8 秒以内（P95） | D | Partial | Not started | — |
| NFR-05 | Scale ‖ 40,000 merchants; 120+ alert types; 6,000 disputes/week; 300 concurrent analysts | 規模: 加盟店 4 万、アラート 120 種以上、異議 週 6,000 件、同時 300 人 | D | Designed only | Not started | — |
| NFR-06 | Availability ‖ 99.99% for scoring; copilot 99.9%; | 可用性: 採点 99.99%、コパイロット 99.9% | D | Designed only | Not started | — |
| NFR-07 | scoring never depends on the LLM | 採点は LLM に依存しない | P1 | Built | In progress | The scoring path loads no LLM, language-model or ingestion code: [test_scoring.py](../tests/scoring/test_scoring.py); LLM outage test in the P1 block |
| NFR-08 | Security ‖ No clear card or account data in prompts, embeddings or logs; | プロンプト・embedding・ログに平文のカード・口座データなし | P0 | Built | Built | No card or account data in prompts, embedding inputs, the vector store or logs: [search-index-leak-check.json](evidence/search-index-leak-check.json), [draft-evaluation.json](evidence/draft-evaluation.json), [test_gateway.py](../tests/llm/test_gateway.py) |
| NFR-09 | RBAC; | 役割ベースのアクセス制御 | P1 | Built | Built | Eight roles, one table of permissions, one check that reads the roles from the database at every call: [control.py](../src/riskcopilot/access/control.py), [roles.py](../src/riskcopilot/access/roles.py), [test_access.py](../tests/access/test_access.py), [ADR 0016](adr/0016-access-checked-in-one-place-append-only-audit-log-gated-unmask.md) |
| NFR-10 | approved and audited privileged actions; | 特権操作は承認され、監査される | P0 | Built | Built | [ADR 0017](adr/0017-privileged-actions-as-state-transitions-enforced-in-the-database.md), [privileged-actions.json](evidence/privileged-actions.json) |
| NFR-11 | encryption in transit and at rest | 通信と保存の暗号化 | D | Designed only | Not started | — |
| NFR-12 | Compliance ‖ PCI DSS principles for card data; | 準拠: PCI DSS の原則 | D | Designed only | Not started | — |
| NFR-13 | RBI data storage rules for payment data in India; | 準拠: RBI のデータ保管ルール（インド国内） | D | Designed only | Not started | — |
| NFR-14 | DPDP Act 2023; | 準拠: DPDP Act 2023 | D | Designed only | Not started | — |
| NFR-15 | full audit trail | 完全な監査証跡 | P0 | Built | Built | Append-only audit log with a hash chain; refusals, role changes, unmasks, notes and every step of a privileged action are recorded: [audit.py](../src/riskcopilot/access/audit.py), [0010_access_control_and_audit.sql](../src/riskcopilot/db/migrations/0010_access_control_and_audit.sql), [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [test_access.py](../tests/access/test_access.py), [test_actions.py](../tests/actions/test_actions.py) |
| NFR-16 | Reliability ‖ No lost events; | イベントを失わない | P1 | Built | In progress | [worker.py](../src/riskcopilot/worker.py), [runner.py](../src/riskcopilot/ingestion/runner.py), [test_transactions.py](../tests/ingestion/test_transactions.py); broker failure tests in the P1 block |
| NFR-17 | no duplicate cases or double refunds; | ケースの重複も二重返金もない | P1 | Built | Built | One open case per customer by unique index; replay adds no case: [cases.py](../src/riskcopilot/correlation/cases.py), [0006_family_tokens_and_cases.sql](../src/riskcopilot/db/migrations/0006_family_tokens_and_cases.sql), [test_cases.py](../tests/correlation/test_cases.py); idempotent ingestion and worker ([repository.py](../src/riskcopilot/db/repository.py), [worker.py](../src/riskcopilot/worker.py)); a refund run twice is issued once, and refunds cannot exceed the purchase: [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| NFR-18 | idempotent actions | 操作は idempotent | P1 | Built | Built | Execution changes a row only while it is approved; the simulator is keyed by the action ID; a repeated request with the same key returns the first proposal: [workflow.py](../src/riskcopilot/actions/workflow.py), [simulator.py](../src/riskcopilot/actions/simulator.py), [test_actions.py](../tests/actions/test_actions.py), [privileged-actions.json](evidence/privileged-actions.json) |
| NFR-19 | Accuracy ‖ Fraud recall of at least 80% at the agreed alert budget; | 精度: 決めたアラート件数で recall 80% 以上 | P1 | Built | Built | Recall 0.916 (1,921 of 2,098) at the agreed budget of 400 alerts a day, on transactions never trained on; [training/fraud_model.py](../training/fraud_model.py), [scoring-evaluation.json](evidence/scoring-evaluation.json), [ADR 0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md) |
| NFR-20 | dispute evidence completeness of at least 90% on the labelled set | 精度: 証拠がそろう割合 90% 以上 | P1 | Built | Built | 1.00 on the labelled set (target 0.90): [evidence-completeness.json](evidence/evidence-completeness.json) |
| NFR-21 | Recoverability ‖ Rollback of model, rules or code within 15 minutes, with verification | 回復: 15 分以内に rollback し、確認する | P1 | Built | Not started | — |
| NFR-22 | End-to-end traces, security audit events, risk metrics and dashboards | 可観測性: トレース、監査イベント、リスク指標、ダッシュボード | P1 | Partial | Not started | — |

## 8. Dataset (brief p.4)

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| DATA-01 | Dataset Name: Payments Risk Dataset (public base plus synthetic enrichment) ‖ Start from the public datasets below and enrich them with a script: | 公開データを土台に、スクリプトで合成データを足す | P0 | Built | Built | [datagen/build.py](../datagen/build.py) |
| DATA-02 | map PaySim accounts to synthetic customers, merchants, cards, devices and IPs, | PaySim の口座を、合成の顧客・加盟店・カード・端末・IP に対応づける | P0 | Built | Built | [test_build.py](../tests/datagen/test_build.py) |
| DATA-03 | and inject known sensitive values so masking can be tested. | 既知の機密値を仕込み、マスキングをテストできるようにする | P0 | Built | Built | [test_build.py](../tests/datagen/test_build.py), [test_complaints.py](../tests/datagen/test_complaints.py), [test_evidence_and_policies.py](../tests/datagen/test_evidence_and_policies.py) |
| DATA-04 | Keep the total at about 100,000 records. | 合計は約 10 万件 | P0 | Built | Built | 93,220 records (manifest.json written by [datagen/build.py](../datagen/build.py)) |
| DATA-05 | Design for the full NFR scale regardless of the test volume. | テストの件数にかかわらず、設計は NFR の規模で考える | D | Designed only | Not started | — |
| DATA-06 | CSV / JSON ‖ About 60,000 (sampled, keeping fraud cases) ‖ Public dataset 1 | 取引: 約 6 万件（PaySim から抽出、不正の行は残す） | P0 | Built | Built | [test_build.py](../tests/datagen/test_build.py) |
| DATA-07 | Fraud ring scenarios ‖ Within transactions ‖ 5 labelled rings with 100+ alerts each ‖ Inject synthetically with shared devices, IPs and card ranges | 不正グループ: ラベルつき 5 つ、各 100 アラート以上を仕込む | P0 | Built | Built | [test_build.py](../tests/datagen/test_build.py) |
| DATA-08 | Customer complaints ‖ Text / EML ‖ About 10,000 ‖ Public dataset 2 (credit card and money transfer products), rewritten as emails | 苦情: 約 1 万件（CFPB をメールの形に書き直す） | P0 | Built | Built | [datagen/complaints.py](../datagen/complaints.py), [test_complaints.py](../tests/datagen/test_complaints.py) |
| DATA-09 | Chargebacks and disputes ‖ CSV and XML ‖ About 3,000 with reason codes and deadlines ‖ Generate, linked to transactions | チャージバック: 約 3,000 件（理由コードと期限つき、取引にひもづけて生成） | P0 | Built | Built | [disputes.py](../datagen/disputes.py), [test](../tests/datagen/test_disputes_and_logs.py) |
| DATA-10 | Device and gateway logs ‖ JSON lines ‖ About 20,000 lines ‖ Public dataset 3 plus synthetic device fingerprints | 端末・ゲートウェイのログ: 約 2 万行（Loghub + 合成の端末指紋） | P0 | Built | Built | [logs.py](../datagen/logs.py), [test](../tests/datagen/test_disputes_and_logs.py) |
| DATA-11 | Merchant evidence and policies ‖ PDF and images ‖ 200 evidence files and 20 policies ‖ Generate with an LLM; render some as scanned images | 加盟店の証拠 200 件とポリシー 20 件（LLM で生成、一部は画像）。件数は減らすかもしれない | P2 | Partial | Built | [datagen/evidence.py](../datagen/evidence.py), [datagen/policies/](../datagen/policies/), [test](../tests/datagen/test_evidence_and_policies.py); text written by an LLM at development time, no model call at build time ([dataset design §11](plan/dataset-design.ja.md)) |
| DATA-12 | PaySim synthetic financial dataset (Kaggle) ‖ About 6.3 million simulated mobile money transactions over 30 days with type, amount, accounts and fraud labels. ‖ https://www.kaggle.com/datasets/ealaxi/paysim1 | 公開データ1: PaySim（Kaggle） | P0 | Built | Built | [datagen/paysim.py](../datagen/paysim.py) |
| DATA-13 | CFPB Consumer Complaint Database ‖ Real consumer complaints about financial products, many with de-identified narratives. Free to download as CSV. ‖ https://www.consumerfinance.gov/data-research/consumer-complaints/ | 公開データ2: CFPB の苦情データベース | P0 | Built | Built | [datagen/cfpb.py](../datagen/cfpb.py); narratives come from the CFPB narratives archive ([dataset design §6](plan/dataset-design.ja.md)) |
| DATA-14 | Loghub system logs ‖ Real system and web server logs. Free for research and academic use. ‖ https://github.com/logpai/loghub | 公開データ3: Loghub のシステムログ | P0 | Built | Built | [README](../README.md) |

## 9. Key fields: minimum required schema (brief p.5)

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| SCH-01 | txn_id ‖ string ‖ Unique transaction identifier | 取引: 取引 ID | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-02 | timestamp ‖ datetime ‖ Transaction time (UTC) | 取引: 時刻（UTC） | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-03 | amount / currency ‖ decimal / string ‖ Amount and currency | 取引: 金額と通貨 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-04 | payment_method ‖ enum ‖ card \| upi \| wallet \| netbanking | 取引: 決済手段 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-05 | card_token / bin / last4 ‖ string ‖ Tokenised card (never the full PAN) | 取引: トークン化したカード（PAN の全桁は持たない） | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py); [test_database.py](../tests/db/test_database.py) |
| SCH-06 | customer_id / merchant_id ‖ string ‖ Pseudonymised parties | 取引: 仮名化した顧客と加盟店 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-07 | device_id / ip ‖ string ‖ Device and network identifiers (sensitive) | 取引: 端末と IP（機密） | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [models.py](../src/riskcopilot/models.py) |
| SCH-08 | fraud_score / reason_codes ‖ float / list ‖ Score and explanation | 取引: スコアと理由コード | P0 | Built | Built | [0005_scores_and_alerts.sql](../src/riskcopilot/db/migrations/0005_scores_and_alerts.sql) |
| SCH-09 | gt_fraud / gt_ring_id ‖ bool / string ‖ Ground-truth labels (evaluation only) | 取引: 正解ラベル（評価でだけ使う） | P0 | Built | Built | Labels stay in the generator's files; read only by [training/fraud_model.py](../training/fraud_model.py), [scoring-evaluation.json](evidence/scoring-evaluation.json), [ADR 0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md); no table has a label column ([test_fraud_model.py](../tests/training/test_fraud_model.py)) |
| SCH-10 | dispute_id ‖ string ‖ Unique dispute identifier | 異議: 異議 ID | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql) |
| SCH-11 | txn_id ‖ string ‖ Disputed transaction | 異議: 対象の取引 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql) |
| SCH-12 | reason_code ‖ string ‖ Network reason code (e.g. goods not received) | 異議: ネットワークの理由コード | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql) |
| SCH-13 | received_at / due_at ‖ datetime ‖ Receipt and response deadline | 異議: 受領日時と回答期限 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql); network B times converted to UTC ([test_parts.py](../tests/ingestion/test_parts.py)) |
| SCH-14 | evidence_refs ‖ list[str] ‖ Linked documents and records | 異議: ひもづく文書と記録 | P0 | Built | Built | documents.dispute_id links each evidence file to its dispute: [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql), [test_documents.py](../tests/ingestion/test_documents.py) |
| SCH-15 | status / outcome ‖ enum ‖ open, responded, won, lost | 異議: 状態と結果 | P0 | Built | Built | [0001_core_tables.sql](../src/riskcopilot/db/migrations/0001_core_tables.sql) |
| SCH-16 | action_id ‖ UUID ‖ Unique action identifier | 特権操作: 操作 ID | P0 | Built | Built | [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql) |
| SCH-17 | action_type / target ‖ string ‖ e.g. payout_hold on M-20431 | 特権操作: 種類と対象 | P0 | Built | Built | [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql) |
| SCH-18 | amount ‖ decimal ‖ Value affected (for refunds and holds) | 特権操作: 影響する金額 | P0 | Built | Built | [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql) |
| SCH-19 | requested_by / approved_by ‖ string ‖ Requester and approver(s) | 特権操作: 依頼者と承認者 | P0 | Built | Built | requested_by and approved_by; approved_by is filled by the database from the recorded decisions: [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql) |
| SCH-20 | status ‖ enum ‖ proposed \| approved \| rejected \| executed \| verified \| reversed | 特権操作: 状態（6 つ） | P0 | Built | Built | [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql) |
| SCH-21 | reason / evidence ‖ string ‖ Justification and linked evidence | 特権操作: 理由と証拠 | P0 | Built | Built | reason and evidence (references to records that exist): [0011_privileged_actions.sql](../src/riskcopilot/db/migrations/0011_privileged_actions.sql), [proposals.py](../src/riskcopilot/actions/proposals.py) |
| SCH-22 | You may extend these schemas. Document all extensions in your README. | スキーマを広げたら README にすべて書く | DOC | Document | Not started | — |

## 10. Assignment scope and expectations (brief p.5–6)

These rows are the brief's own summary of sections 1–9. They are kept as rows so that each "at least N" number has an owner.

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| SCOPE-00 | Treat this as a real Forward Deployed Engineering (FDE) engagement. The requirements, NFRs and the security and resilience sections describe the target production system the client needs. The implementation can remain a prototype, but the architecture, security controls, testing evidence and release documentation must show enterprise-grade thinking. This section decides what must be built and what must be proven. | 実装はプロトタイプでよいが、設計・セキュリティ・証拠・文書は本番水準で考える | RUB | Document | Not started | — |
| MB-01 | Ingestion of at least 4 source types (transactions, chargeback files, one document format, plus complaints or device logs). | 必ず作る1: 4 種類以上のソースの取り込み | P0 | Built | Not started | — |
| MB-02 | Rules plus ML fraud scoring with reason codes, and correlation that detects at least 3 labelled rings. | 必ず作る2: ルール + ML の採点と、3 つ以上のグループを見つける相関 | P0 | Built | Built | Scoring: [ADR 0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md), [scoring-evaluation.json](evidence/scoring-evaluation.json). Rings: 5 of 5 planted rings found, no false ring; [rings.py](../src/riskcopilot/correlation/rings.py), [store.py](../src/riskcopilot/correlation/store.py), [test_rings.py](../tests/correlation/test_rings.py), [ring-detection.json](evidence/ring-detection.json), [ADR 0013](adr/0013-cases-and-rings-through-conspicuous-links.md) |
| MB-03 | PAN tokenisation, subnet-aware masking and consistent pseudonymisation, with leakage tests at all three sinks. | 必ず作る3: トークン化・マスキング・仮名化と、3 つの出口の漏えいテスト | P0 | Built | Built | Tokenisation, masking and pseudonymisation (steps 2 and 3); leak tests pass at all three sinks: logs ([test_ingestion.py](../tests/ingestion/test_ingestion.py)), vector store ([search-index-leak-check.json](evidence/search-index-leak-check.json)), LLM ([draft-evaluation.json](evidence/draft-evaluation.json)) |
| MB-04 | Dispute copilot drafting at least 2 cited representment responses, with deadline tracking. | 必ず作る4: 出典つきの反論文 2 つ以上と期限の追跡 | P0 | Built | Built | 67 cited drafts with the real model; two as written: [CB-77812](evidence/draft-example-CB-77812.txt), [CB-13783](evidence/draft-example-CB-13783.txt); deadline tracking: [deadlines.py](../src/riskcopilot/disputes/deadlines.py) |
| MB-05 | The privileged action workflow with approval, authorisation validation and audit log for at least 2 actions. | 必ず作る5: 承認・権限の検証・監査ログのある特権操作 2 つ以上 | P0 | Built | Built | Four action types (hold, refund, block, representment) with approval, authorisation by type and amount, and audit: [ADR 0017](adr/0017-privileged-actions-as-state-transitions-enforced-in-the-database.md), [privileged-actions.json](evidence/privileged-actions.json), [test_actions.py](../tests/actions/test_actions.py) |
| MD-01 | Access control negative tests, all failing safely. | 証拠で示す1: ネガティブテストがすべて安全に失敗 | P1 | Built | In progress | Sixteen attempts fail safely with audit rows, three of them over HTTP with a session: [access-control-negative-tests.json](evidence/access-control-negative-tests.json); NEG-04: [draft-evaluation.json](evidence/draft-evaluation.json); NEG-01 and NEG-04 through the copilot in step 8b |
| MD-02 | Seeded vulnerability found, fixed, regression-tested and independently verified. | 証拠で示す2: 仕込まれた脆弱性の発見・修正・回帰テスト・独立した検証 | P1 | Built | Blocked | — |
| MD-03 | CI/CD pipeline with functional, security and model quality gates, including one blocked run per category. | 証拠で示す3: 3 つのゲートと、各カテゴリで止められた実行 1 回ずつ | P1 | Built | Not started | — |
| MD-04 | Failure simulations for the LLM, vector database and event stream, with recovery. | 証拠で示す4: LLM・ベクトル DB・ストリームの障害と回復 | P1 | Built | In progress | Vector database: fallback and re-index tested and rehearsed with the container stopped ([test_search.py](../tests/retrieval/test_search.py)); LLM and event stream drills in the P1 block |
| MD-05 | One bad-release incident and rollback drill with post-recovery verification. | 証拠で示す5: 悪いリリースと rollback の訓練 | P1 | Built | Not started | — |
| MD-06 | A load test with measured results and an identified bottleneck. | 証拠で示す6: 実測の結果とボトルネックのある負荷テスト | P1 | Built | Not started | — |
| MD-07 | End-to-end tracing and security audit events visible in a dashboard or log view. | 証拠で示す7: tracing と監査イベントが画面かログで見える | P1 | Built | Not started | — |
| STUB-00 | May be stubbed, mocked or simulated (declare it in the release notes) | スタブ・モックにしたものはリリースノートで宣言する | DOC | Document | Not started | — |
| STUB-01 | Card networks, banks, payout systems and notifications (mock services are fine). | カードネットワーク・銀行・支払いシステム・通知はモックでよい | S | Stubbed | Not started | — |
| STUB-02 | Real payment processing (a simulator is expected; no real money movement). | 本物の決済処理はしない（シミュレーター） | S | Stubbed | Not started | — |
| DES-01 | Scaling to 10,000 TPS, multi-region active-active deployment and data localisation. | 設計のみ: 10,000 TPS、マルチリージョン、データの国内保管 | D | Designed only | Not started | — |
| DES-02 | Requirement 2 items not built in the prototype. | 設計のみ: 作らなかった Requirement 2 の項目 | D | Designed only | Not started | — |
| DES-03 | Key management for the token vault and PCI DSS scope reduction. | 設計のみ: トークン保管庫の鍵管理と PCI DSS の範囲の縮小 | D | Designed only | Not started | — |
| SCOPE-01 | Evaluation principle: a smaller system with a sound design, real test evidence and candid release notes will be rated above a larger system that hides gaps or claims results it has not tested. | 評価の原則: 小さくても設計が健全で、本物の証拠と正直なリリースノートがあるほうが上 | RUB | Document | Not started | — |

## 11. Documentation and evidence (brief p.6)

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| DOC-00 | The client's engineering, security and operations teams must be able to assess production readiness from your documentation alone. Provide: | 文書だけで本番への準備を判断できるようにする | DOC | Document | Not started | — |
| DOC-01 | Architecture: the target production architecture | アーキテクチャ: 本番の目標 | DOC | Document | Not started | — |
| DOC-02 | and the prototype architecture, | アーキテクチャ: プロトタイプ | DOC | Document | Not started | — |
| DOC-03 | with the difference between them clearly marked, | アーキテクチャ: 2 つの違いをはっきり示す | DOC | Document | Not started | — |
| DOC-04 | including trust boundaries | アーキテクチャ: 信頼境界 | DOC | Document | Not started | — |
| DOC-05 | and where sensitive data exists in clear form. | アーキテクチャ: 機密データが平文で存在する場所 | DOC | Document | Not started | — |
| DOC-06 | Architecture Decision Records: at least 5 key decisions (context, options considered, decision, trade-offs). | ADR を 5 つ以上（背景、選択肢、決定、トレードオフ） | DOC | Document | In progress | [docs/adr](adr/README.md) |
| DOC-07 | Prototype versus production scope: a matrix of every major capability marked built, partially built, stubbed or designed only, | 範囲の表: 主な機能ごとに 作った／一部／スタブ／設計のみ | DOC | Document | Not started | — |
| DOC-08 | with what production would additionally need. | 範囲の表: 本番で追加で必要なもの | DOC | Document | Not started | — |
| DOC-09 | Release notes: what is in this release, | リリースノート: 今回入っているもの | DOC | Document | Not started | — |
| DOC-10 | how to verify each feature, | リリースノート: 各機能の確かめ方 | DOC | Document | Not started | — |
| DOC-11 | known issues, | リリースノート: 既知の問題 | DOC | Document | Not started | — |
| DOC-12 | and a summary of test evidence (functional, security, AI quality, load, failure and recovery). | リリースノート: テストの証拠の要約（6 種類） | DOC | Document | Not started | — |
| DOC-13 | Residual risk register: each open risk with likelihood, impact, current mitigation, proposed mitigation and owner. | 残存リスクの一覧（可能性、影響、今の対策、案、担当） | DOC | Document | Not started | — |
| DOC-14 | Exceptions and limitations: every place the prototype does not meet a stated NFR or security requirement, with the reason and the plan to close it. | 例外と制約: 満たしていない箇所を理由と計画つきですべて書く | DOC | Document | Not started | — |
| DOC-15 | Untested NFRs are marked untested. | テストしていない NFR は untested と書く | DOC | Document | Not started | — |
| DOC-16 | Evidence pack: test reports, | 証拠一式: テストのレポート | DOC | Document | Not started | — |
| DOC-17 | CI/CD pipeline runs (including the blocked runs), | 証拠一式: パイプラインの実行（止められた実行を含む） | DOC | Document | Not started | — |
| DOC-18 | vulnerability remediation write-up, | 証拠一式: 脆弱性の修正の記録 | DOC | Document | Blocked | — |
| DOC-19 | negative test results, | 証拠一式: ネガティブテストの結果 | DOC | Document | Not started | — |
| DOC-20 | load and failure test results, | 証拠一式: 負荷テストと障害テストの結果 | DOC | Document | Not started | — |
| DOC-21 | and the recovery drill record. | 証拠一式: 復旧訓練の記録 | DOC | Document | Not started | — |
| DOC-22 | README: setup, | README: セットアップ | DOC | Document | In progress | [README](../README.md) |
| DOC-23 | how to run the system and the test suites, | README: システムとテストの動かし方 | DOC | Document | Not started | — |
| DOC-24 | and how to regenerate the dataset. | README: データセットの作り直し方 | DOC | Document | In progress | [README](../README.md) |

## 12. Deployment (optional) (brief p.6)

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| DEP-01 | Running the system locally (for example with Docker Compose) is sufficient. | ローカル（Docker Compose など）で動けば十分 | P0 | Built | In progress | [compose.yaml](../compose.yaml) |
| DEP-02 | Candidates may deploy to Render, Railway or a free Azure account if they wish, in their own way. Deployment is not mandatory and is not required for full marks. | デプロイは任意。満点にも不要。Azure の staging に出す方針（training repo の ADR） | P2 | Built | Not started | — |
| DEP-03 | If you do deploy, use only synthetic or public data | デプロイするなら合成データか公開データだけ | P2 | Built | Not started | — |
| DEP-04 | and keep all secrets in the platform's secret store, never in code or configuration files. | シークレットはプラットフォームの secret store に置く | P2 | Built | Not started | — |

## 13. Evaluation rubric (brief p.7)

The rubric is not a build list. Each row is here so the plan can be checked against what earns a 5. Items in a rubric cell that no earlier row covers have their own row (for example capacity estimates and the demo fallback).

| ID | Requirement (verbatim) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| RUB-00 | Each criterion is scored from 1 to 5 by the panel and weighted to a total out of 100. The descriptors show what a score of 5, 3 and 1 looks like. | 各項目 1〜5 点、重みをかけて 100 点 | RUB | — | — | — |
| RUB-10 | 1. Architecture and Design ‖ 20% ‖ Clear target and prototype architectures; | 項目1（20%）: 目標とプロトタイプのアーキテクチャが明確 | RUB | Document | Not started | — |
| RUB-11 | sound capacity estimates; | 項目1: しっかりした容量の見積もり | RUB | Document | Not started | — |
| RUB-12 | trade-offs justified in ADRs; | 項目1: トレードオフを ADR で説明 | RUB | Document | Not started | — |
| RUB-13 | trust boundaries and data flows explicit; | 項目1: 信頼境界とデータの流れを明示 | RUB | Document | Not started | — |
| RUB-14 | design meets the NFRs on paper. | 項目1: 設計が紙の上で NFR を満たす | RUB | Document | Not started | — |
| RUB-15 | Reasonable components, but sizing, failure handling or trade-offs are thin or generic. ‖ Diagram only, no reasoning; design ignores scale, failures or sensitive data. | 項目1の 3 点・1 点の例（避ける状態） | RUB | — | — | — |
| RUB-20 | 2. Working Implementation ‖ 20% ‖ The must-build slice runs end-to-end on the dataset; | 項目2（20%）: 必ず作る部分がデータセットでエンドツーエンドに動く | RUB | Built | Not started | — |
| RUB-21 | sample queries answered correctly; | 項目2: サンプル質問に正しく答える | RUB | Built | Not started | — |
| RUB-22 | clean, modular, tested code that is easy to run. | 項目2: きれいで、分かれていて、テストがあり、動かしやすいコード | RUB | Built | Not started | — |
| RUB-23 | Core flow works with gaps or manual steps; limited tests. ‖ Does not run, hard-coded answers, or only isolated scripts. | 項目2の 3 点・1 点の例（避ける状態） | RUB | — | — | — |
| RUB-30 | 3. Security, Privacy and Access Control ‖ 20% ‖ Masking proven at every sink; negative access tests all fail safely; seeded vulnerability found, fixed and verified; privileged actions approved and audited. | 項目3（20%）: マスキング、ネガティブテスト、脆弱性、特権操作 | RUB | Built | Not started | — |
| RUB-31 | Masking and access control present but partially tested; seeded issue found but fix not fully verified. ‖ Sensitive data visible in prompts, logs or UI; no negative tests; seeded issue missed. | 項目3の 3 点・1 点の例（避ける状態） | RUB | — | — | — |
| RUB-40 | 4. AI Quality and Evaluation ‖ 15% ‖ Golden dataset with measured metrics against thresholds; | 項目4（15%）: golden dataset と、しきい値に対する実測の指標 | RUB | Built | Not started | — |
| RUB-41 | citations faithful; | 項目4: 出典が忠実 | RUB | Built | Not started | — |
| RUB-42 | the model abstains when evidence is missing; | 項目4: 証拠がないときは答えを控える | RUB | Built | Not started | — |
| RUB-43 | AI used only where it adds value. | 項目4: AI は価値を足す場所にだけ使う | RUB | Document | Not started | — |
| RUB-44 | Some metrics measured; evaluation set small or partly manual. ‖ No measurement; quality claimed without evidence; hallucinated or uncited answers. | 項目4の 3 点・1 点の例（避ける状態） | RUB | — | — | — |
| RUB-50 | 5. Production Readiness ‖ 15% ‖ CI/CD gates shown blocking releases; failure simulations, recovery drill and load test with real numbers; tracing and audit events; honest release notes, risk register and limitations. | 項目5（15%）: ゲート、障害・復旧・負荷の実測、tracing、正直な文書 | RUB | Built | Not started | — |
| RUB-51 | Some of the above with partial evidence; documentation incomplete. ‖ No pipeline, no resilience testing, or documentation that hides gaps. | 項目5の 3 点・1 点の例（避ける状態） | RUB | — | — | — |
| RUB-60 | 6. Presentation and Communication ‖ 10% ‖ Clear 10-minute walkthrough of the design | 項目6（10%）: 設計を 10 分で分かりやすく説明 | RUB | Presentation | Not started | — |
| RUB-61 | and a live demo of the working slice; | 項目6: 動く部分のライブデモ | RUB | Presentation | Not started | — |
| RUB-62 | confident, accurate answers on scale, failures, security and trade-offs; | 項目6: 規模・障害・セキュリティ・トレードオフに正確に答える | RUB | Presentation | Not started | — |
| RUB-63 | open about what was not built. | 項目6: 作らなかったものを隠さない | RUB | Presentation | Not started | — |
| RUB-64 | Understandable demo; some questions answered vaguely. ‖ Cannot explain own design or code; demo fails without a fallback. | 項目6の 3 点・1 点の例。デモが失敗したときの代わり（録画）を用意する | RUB | Presentation | Not started | — |
| RUB-70 | Score caps: if clear sensitive data is found in an LLM prompt, embedding store or log during review, criterion 3 is capped at 2. | 上限: 平文の機密データが見つかったら項目3は最大 2 点 | RUB | Built | Not started | — |
| RUB-71 | If any NFR result is claimed without evidence, criterion 5 is capped at 2. | 上限: 証拠なしに NFR の結果を主張したら項目5は最大 2 点 | RUB | Document | Not started | — |
| RUB-72 | Use of AI tools during development is allowed. Candidates must be able to explain any part of their design and code. | AI ツールの利用は可。設計とコードのどこでも自分で説明できること | RUB | Presentation | Not started | — |

## 14. Evaluation points from the instructor's verbal briefing (not in the brief)

Source: the capstone briefing on 2026-12-11 and a Q&A on 2026-12-10 (the candidate's own class notes, kept outside this repository). These rows are not checked against the PDF. The first column of text is a summary, not a quote.

| ID | Requirement (summary) | 要点 | Tier | Target | Status | Evidence |
|---|---|---|---|---|---|---|
| PNL-01 | Market fit is always asked: how you would sell it and why it is better than the current way of working. Prepare an estimate against the current process. | market fit は必ず聞かれる。今のやり方と比べた見積もりを用意する | RUB | Presentation | Not started | — |
| PNL-02 | Architecture is judged on clear goals and capacity estimates. | アーキテクチャは、はっきりした目標と容量の見積もりで見られる | RUB | Document | Not started | — |
| PNL-03 | Convert tokens to time, days and money, and show KPIs. | トークン → 時間 → 日数 → お金と換算して KPI を示す | RUB | Document | Not started | — |
| PNL-04 | Name the weak points and failure modes yourself ("this is weak, this is how to fix it, it is out of scope this time"). | 弱いところと失敗する場所を自分から言う | RUB | Presentation | Not started | — |
| PNL-05 | Be ready for: when and how it breaks, what happens when volume grows, where it slows down. | 「いつ・どう壊れるか」「件数が増えたら」「どこが遅くなるか」に答えられる | RUB | Presentation | Not started | — |
| PNL-06 | There is no client discovery time. Assume a business scenario and record every assumption (ADR or similar). | ディスカバリーの時間はない。仮定を ADR などに記録する | RUB | Document | In progress | [Assumptions](#assumptions--仮定) |
| PNL-07 | No technology is prescribed. What is judged is adaptation to new tools and the reason for each choice (trade-offs). | 技術の指定なし。見るのは選んだ理由 | RUB | Document | Not started | — |
| PNL-08 | An item may be dropped when the dataset lacks it and it cannot be created, but the reason must be explainable. | データになく作れない項目は省いてよいが、理由を説明できること | RUB | Document | Not started | — |
| PNL-09 | The brief is a direction. Going beyond it is fine as long as the purpose is kept. | 課題文は方向。目的に沿っていれば先へ進んでよい | RUB | — | — | — |
| PNL-10 | Data cleaning is required. | データの整形は必要 | RUB | Built | Not started | — |
| ADV-01 | Use technology one step beyond what was taught in class. | 授業より一歩進んだ技術を使う | RUB | Built | Not started | — |
| ADV-02 | Attach a load test report, a security test report, an evaluation report, an architecture diagram and trade-offs. | 負荷・セキュリティ・評価のレポート、アーキテクチャ図、トレードオフを付ける | RUB | Document | Not started | — |
| ADV-03 | Show the business effect with metrics and convert it to money (hours saved, then profit). | ビジネスの効果を指標で示し、お金に換算する | RUB | Document | Not started | — |
| SUB-01 | Submit before your own presentation slot: a zip of the whole code and the presentation deck. | 提出は自分の発表の前まで。コード全体の zip と発表資料 | RUB | Presentation | Not started | — |
| SUB-02 | The presentation is on Microsoft Teams and is recorded. | 発表は Teams で、録画される | RUB | Presentation | Not started | — |
| SUB-03 | The work is fully individual: submission, scoring and presentation. | 提出・採点・発表のすべてが個人 | RUB | — | — | — |

## Assumptions / 仮定

There is no client discovery session (PNL-06), so each gap in the brief is filled with an assumption. Each one moves to an ADR when the related decision is made.

| ID | Assumption | Why it is needed | 日本語 |
|---|---|---|---|
| A-01 | The "agreed alert budget" (EVAL-02, NFR-19) is set by us: the number of alerts per day the analyst team can review. The number is fixed in an ADR once the dataset exists. Fixed on 2026-12-13 at 400 alerts a day ([ADR 0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md)). | The brief gives the recall target but not the budget. | 「合意したアラート件数」は自分で決める（アナリストが1日に見られる件数）。数字はデータができてから ADR で決める |
| A-02 | Card numbers are synthetic test PANs generated by our script. PaySim has no card, device, merchant category or IP fields; all of those are synthetic. | DATA-02. No real card data may exist anywhere. | カード番号は合成。PaySim にカード・端末・IP はないので、すべて合成で足す |
| A-03 | Chargeback reason codes use a small synthetic code set modelled on common network categories (goods not received, fraud, duplicate, and so on), not a real network's code table. | No network rulebook is provided. | 理由コードは、よくある分類をまねた小さな合成のセットを使う |
| A-04 | Roles: support agent, fraud analyst, dispute analyst, approver (two levels), merchant user, admin. | The brief names a support agent, a merchant user, approvers and analysts but gives no role model. | 役割は6つ（サポート、不正アナリスト、異議アナリスト、承認者2段階、加盟店ユーザー、管理者） |
| A-05 | The seed pack (VULN-00) has not been received. All VULN rows stay `Blocked` until it arrives. It is handled as a separate folder with its own write-up. | "The assessment panel will provide a small seed pack." | seed pack は未受領。届くまで VULN の行は Blocked |
| A-06 | An LLM API key is available for development, CI and the demo. Which key may be used where is still to be confirmed. | LLM calls cost money and CI needs a secret. | LLM の API キーは使える前提。CI やデモでどのキーを使ってよいかは要確認 |
| A-07 | The prototype runs on one laptop with about 100,000 records. NFR targets at production scale are designed, not tested, and are marked untested. | NFR-00, DOC-15. | プロトタイプはノート PC 1台、約 10 万件。本番規模の NFR は設計のみで untested と書く |
| A-08 | The client operates in India: amounts in INR, timestamps in UTC, UPI as a payment method, data stored in India in the production design. | NFR-13, NFR-14 name RBI and the DPDP Act. | 顧客はインドの事業者（INR、UTC、UPI、本番の設計では国内保管） |
| A-09 | The analyst console is in English and is simple; it exists to drive the demo, not as a finished product. | "a simple analyst console". | 画面は英語で簡素。デモを動かすためのもの |
| A-10 | Volumes in DATA-06 to DATA-11 may be reduced where generation costs LLM calls (the 200 evidence files). Any reduction is declared in the release notes. | Cost, and "small scale is acceptable". | LLM の費用がかかる生成（証拠 200 件）は件数を減らすかもしれない。減らしたらリリースノートに書く |

## Gate 1 decisions (approved 2026-12-12) / Gate 1 の決定

1. **P2 targets** (Requirement 1 outside the must-build slice): mostly `Built`; OCR, case memory and the console are `Partial`. If time runs short, the first items to reduce are OCR, EML and XML, and any reduction is declared in the release notes.
2. **P3 targets** (Requirement 2): `Built` for the evaluation metrics and token optimisation (the CI quality gate needs them); `Partial` for merchant risk monitoring, the dashboard and LLM-as-judge; `Designed only` for multi-agent orchestration, agent-to-agent updates, drift monitoring and the feedback loop.
3. **LLM-as-judge (EVAL-07) is `Partial` under these conditions**: it scores 10 to 20 representment letters from the golden set; its score is reported and does not block a release (the gate stays on deterministic metrics, because judge scores vary between runs); the scoring criteria are written down item by item and a few letters are compared with human scores; the text sent to the judge is masked and is covered by the prompt-sink leakage test (LEAK-01); it is built after drafting with citations works. Known weakness: a judge that is the same model as the drafter tends to score leniently, so a different model is used or the limit is declared.
4. **The two privileged actions** that are fully built: payout hold (SQ-05) and refund above a threshold (it exercises the amount-based authorisation). Card or account block and representment submission are `Partial`.
