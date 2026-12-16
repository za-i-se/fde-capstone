# Prototype versus production: what is built, partly built, stubbed, and designed only

Every major capability, its state today, and what a production system would need in addition. The states are the brief's four:

- **Built**: it runs, it has tests, and there is evidence.
- **Partially built**: part of what the brief asks for runs; the missing part is named.
- **Stubbed**: a stand-in takes the place of the real thing.
- **Designed only**: written down, not built.

Where the prototype falls short of a stated requirement, the reason and the plan are in [exceptions.md](exceptions.md). The architecture behind the right-hand column is in [architecture.md](architecture.md) and [production-design.md](more/production-design.md).

## Data coming in

| Capability | State | What is there | What production needs in addition |
|---|---|---|---|
| Ingestion of six kinds of sources: transactions (CSV and streaming JSON), device and IP logs (JSON Lines), chargeback files of two networks (CSV and XML), merchant evidence (PDF and scanned images, read with OCR), customer complaints (text and e-mail), policy documents | **Built** | Each field of each source has a declared rule; a record that breaks a rule is set aside with its reason; running ingestion twice adds nothing ([evidence-ingestion-check.json](evidence/evidence-ingestion-check.json)) | Connections to live feeds in place of files in a folder; a registry of source formats and their versions; replay tooling for a day that has to be taken in again |
| Transactions through the event stream to the worker | **Built** | Nothing lost and nothing twice with the broker killed and with a crash between the two commits ([failure-drills.json](evidence/failure-drills.json), [load-test.json](evidence/load-test.json)) | Three brokers, partitions, a worker per partition ([evidence-pack.md](evidence-pack.md)) |
| A merchant user submits evidence from the console; an analyst attaches a file to a case | **Built** | The API takes the file unopened; a separate process reads, protects and deletes it; limits on size, format and rate. Of a case file only the protected text is kept | Malware scanning before the intake reads a file; object storage in place of a folder |
| An administrator hands source files over in the console | **Built** | Taken unopened and inspected by content before anything is admitted: a dangerous file is refused whole, a row is stopped with its reason, a card number in clear is tokenised on the way in. Transactions, chargebacks, logs, complaints and policies are told apart by content, taken in, and scored or made searchable in the same round; the file is deleted ([ADR 0037](adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md), [ADR 0040](adr/0040-an-administrator-hands-source-files-over-in-the-console.md)) | The same inspection in front of the live feeds; malware scanning |
| Card networks, banks, notifications | **Stubbed** | Chargeback files are read from a folder; no response, payment or message is sent anywhere | The networks' and banks' interfaces; delivery of notices to merchants and customers |

## Protection of sensitive data

| Capability | State | What is there | What production needs in addition |
|---|---|---|---|
| Card numbers tokenised at ingestion, BIN and last four kept; CVV and expiry dropped; names, contacts, accounts as tokens with their values encrypted in a vault; IP addresses as a token and a subnet token | **Built** | The same value gives the same token in every source; nothing behind ingestion holds a clear value ([architecture.md](architecture.md#3-trust-boundaries-and-where-sensitive-data-exists-in-clear)) | Tokenisation at the gateway's edge; keys in a hardware security module; rotation ([production-design.md](more/production-design.md#key-management-and-the-scope-of-card-data-rules)) |
| Free text (complaints, evidence, notes) protected by rules and name detection | **Built** | Of 10,000 names planted in complaints and 188 in merchant evidence none is left, whole or in part; no e-mail address, phone number, account or card number is left ([text-protection-leak-rate.json](evidence/text-protection-leak-rate.json)). In merchant evidence, none of 970 planted values is left, in PDF text or in OCR text ([evidence-ingestion-check.json](evidence/evidence-ingestion-check.json)) | Name detection for more languages than English; review of what the detector removes that was not a name |
| Leak tests at every exit: the stream and the tables, the search index and the vectors, prompts and answers, logs, traces, the chat | **Built** | Known values are planted in the test data and searched for at each exit; none found; the tests run in the security gate | The same tests against production-like volumes of real formats |
| Unmasking one value | **Built** | Through a database gate that checks the role and records the request before it returns anything; the screen clears itself | Approval by a second person for some kinds of value; alerts on unusual numbers of unmasks |

## Fraud

| Capability | State | What is there | What production needs in addition |
|---|---|---|---|
| Scoring by rules and a model, with reason codes, at an agreed number of alerts a day | **Built** | Recall 0.916 on transactions never trained on ([scoring-evaluation.json](evidence/scoring-evaluation.json)); one score in 0.02 ms | Retraining on the client's data; the shared history for several workers |
| The breadth of alert types (the brief speaks of 120 and more) | **Partially built** | 22 reason codes: four rules and eighteen reasons of the model, which names its strongest features | The client's existing rule set carried over; each rule with its own test and its place in the manifest |
| One case for a customer; alerts gathered into it | **Built** | Opened in the same database transaction as the first alert; never two open cases for one customer. Its assignee closes it as fraud or as a false alarm, and a closed case does not change afterwards ([ADR 0031](adr/0031-a-case-is-closed-with-an-outcome-and-what-was-judged-stays.md)) | Opening a closed case again; outcomes given by analysts instead of the simulated ones of the demo data |
| Rings: customers linked through a shared device or receiving account | **Built** | Five of five planted rings found, none invented ([ring-detection.json](evidence/ring-detection.json)) | Links beyond the two kinds; a limit on the size of the graph looked at for one alert |
| Merchant risk monitoring | **Partially built** | A merchant's refund rate against its earlier rate, with the cause told apart (fraud, refund abuse, operational issue) by counting ([merchant-monitoring.json](evidence/merchant-monitoring.json)). Decline and chargeback ratios are not analysed | The same analysis for declines and chargebacks; a schedule and a notice in place of a question |

## Disputes

| Capability | State | What is there | What production needs in addition |
|---|---|---|---|
| Deadlines tracked in the network's own time | **Built** | Due within 48 hours and overdue are listed; the copilot answers the question from the same numbers | Notices before a deadline; the networks' calendars and holidays |
| Evidence gathered and judged complete or not for the reason code | **Built** | Agrees with the labels for 3,000 of 3,000 disputes ([evidence-completeness.json](evidence/evidence-completeness.json)) | The networks' real reason codes and evidence rules in place of the modelled set |
| A response drafted with citations | **Built** | 67 letters; every one of 325 claims found in the source it cites ([draft-evaluation.json](evidence/draft-evaluation.json)) | A person's sign-off recorded; the letter in the network's own format |
| Sending the response | **Stubbed** | Nothing is sent | Submission to the network and tracking of its answer |

## Search and the copilot

| Capability | State | What is there | What production needs in addition |
|---|---|---|---|
| Hybrid search over policies, evidence and complaints | **Built** | The right policy among the first three hits for 0.98 of 41 questions ([retrieval-quality.json](evidence/retrieval-quality.json)); the vector store holds no text | A replicated vector store |
| Metadata filters on search | **Built** | By merchant, reason code, payment method and the days a document was received, and by dispute and by what the person may see; both the full-text side and the vector side are filtered. Evidence carries all four; a complaint carries only its day ([ADR 0030](adr/0030-search-filters-are-labels-on-the-chunk-applied-to-both-sides.md)) | The link from a complaint to its dispute as a field, so that complaints can be filtered by merchant and reason code too |
| The copilot: questions answered from the records through read-only tools | **Built** | The brief's six sample questions pass in three runs of three ([copilot-sample-questions.json](evidence/copilot-sample-questions.json)); a sentence that the tool results do not support is dropped. The tools a question plainly needs run before the model is asked: P95 5.3 seconds in 20 answers with the real model ([ADR 0041](adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)). The database connection is given back while the model thinks ([ADR 0042](adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)) | The answer shown as it is written; the same measurement on more answers |
| Memory of a conversation, tied to a case | **Partially built** | Conversations are kept per person and per case or dispute; the last four exchanges go to the model. No summary of longer conversations, no memory shared between people on a case | A summary for long conversations; a decision on whether a case's conversation is shared |
| Several agents working together; one agent handing work to another | **Partially built** | The fraud side tells a separate dispute agent over A2A when a case is closed as fraud: a signed agent card, a token, IDs only. The agent records a finding on the customer's open disputes, stops a representment of a fraud dispute, and judges the others with the model, each claim checked against its sources ([ADR 0039](adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)). Triage, ring investigation and merchant risk are tools of the one copilot | Agents with narrow tool sets for long work that nobody waits for ([production-design.md](more/production-design.md#several-agents-working-together)) |

## Access and privileged actions

| Capability | State | What is there | What production needs in addition |
|---|---|---|---|
| Seven roles; one access check that reads the roles at every call; a merchant user sees only their own merchant | **Built** | Every role tried against what it must not do: all refused, all recorded ([access-control-negative-tests.json](evidence/access-control-negative-tests.json)) | Sign-in through the client's single sign-on; roles from its directory |
| An audit log that cannot be changed unnoticed | **Built** | Append-only, each row hashed with the one before; a changed row is found | The newest hash written to a store this system cannot change |
| Privileged actions: propose, approve (one or two people by amount), execute, reverse | **Built** | The rules are enforced by the database; the proposer cannot approve; a repeated request does nothing ([privileged-actions.json](evidence/privileged-actions.json)) | The client's real limits and approval chains |
| Carrying out an action (a payout hold, a refund, a block) | **Stubbed** | A simulator records what would have been done; no money moves | The gateway's payout, refund and merchant services |
| The analyst console | **Built** | One static page in English or Japanese ([ADR 0038](adr/0038-the-console-speaks-two-languages-from-one-table-and-the-records-stay-as-stored.md)): an Overview of the risk numbers, cases, every scored transaction, rings as graphs, disputes with their drafts, approvals, source files, users and roles, the audit view, and the copilot as a panel over any screen. The numbers follow the server every five seconds. Which screens a person gets follows from their roles | Accessibility and usability work with real analysts |

## Release, operation and proof

| Capability | State | What is there | What production needs in addition |
|---|---|---|---|
| A pipeline with functional, security and quality gates, and a release built only behind all three | **Built** | One blocked run for each gate, then the fix and a passing run ([pipeline-runs.md](evidence/pipeline-runs.md)); a release is a manifest that every process checks at start | Staging and production stages behind the gates |
| A deployment that other people can use | **Built** | A staging environment on Azure that anybody with the demo password can open over HTTPS. The pipeline pushes every release that passed the three gates to its registry and starts it there, logging in without a stored password; secrets are in a key vault; the data is the full synthetic dataset, protected, scored and indexed inside the environment, and shows the same numbers as a laptop. The intake, the event stream, the scoring worker and the dispute agent run beside the API, reachable from inside the environment only; the dashboards are open over HTTPS behind a login ([ADR 0036](adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md), [ADR 0043](adr/0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.md)) | A managed database and a managed stream |
| Remediation of a vulnerability, from finding it to verifying the fix | **Built** | No seed pack is handed out, so a pack of 14 hostile files is made at every run and handed to the system as an administrator (`make attack-pack`). Its first run found three weaknesses: a card number written in an unusual way stayed in clear, one file stopped the intake, a Japanese instruction passed the filter. Each was fixed, given regression tests and verified by the same pack: [report.md](vuln/report.md), [attack-pack.json](evidence/attack-pack.json). The pack runs in the security gate at every push | Planted values written in more ways in every leak measurement |
| Failures injected: the event stream, the model provider, the vector store | **Built** | What each failure did and how the system recovered ([failure-drills.json](evidence/failure-drills.json)) | The same drills on a schedule, in an environment like production |
| A bad release found, rolled back and repaired | **Built** | 16.6 seconds from detection to verified, on 8,000 transactions ([bad-release-drill.json](evidence/bad-release-drill.json), [postmortem](postmortems/2026-12-15-rule-change-alerts-on-good-customers-on-a-sale-day.md)) | The health check on a schedule with a page; a small share of traffic first; repair from a saved state |
| A load test with a bottleneck found | **Built** | Two bottlenecks found and fixed, one found and not fixed ([evidence-pack.md](evidence-pack.md)) | The same test at the brief's peak, on several machines |
| Traces from ingestion to the copilot; security audit events | **Built** | Spans carry listed attributes only; none of 4,307 spans held a planted value ([tracing.json](evidence/tracing.json)) | The spans sent to the observability stack |
| Risk metrics and dashboards | **Built** | The console's Overview shows the risk numbers to the people who work on cases ([ADR 0034](adr/0034-risk-numbers-are-shown-in-the-console-and-grafana-is-for-running-the-service.md)). For running the service: two Grafana dashboards, Risk and Operations, and four alert rules, all set from files; business numbers from the database through views a read-only role sees, live numbers from Prometheus ([ADR 0032](adr/0032-monitoring-numbers-come-from-two-places-and-a-dashboard-reads-through-views.md), [ADR 0033](adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)); 15% false positives over 1,500 closed cases | A contact point for the alert rules; outcomes given by analysts |
| An evaluation framework for the fraud model, the rings, evidence, citations and leaks | **Built** | Measures of our own, with thresholds that stop a release in the quality gate | The client's labelled data |
| Watching the model for drift | **Built** | Precision by week from the outcomes cases are closed with (94.9% and 90.3% in the two newest weeks), recall from fraud a chargeback confirmed (81.5% of 314), and the spread of scores against the first weeks; shown in the console, on the Grafana dashboard with an alert rule, and as a check that fails when the model degrades ([ADR 0035](adr/0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md)) | The same per feature; a scheduled run that opens a task to retrain |
| A model as a judge of dispute letters | **Partially built** | A second model marks each letter on three points and is tested first with letters made worse on purpose. It gave the original the higher mark in 100%, 97%, 90% and 89% of the pairs of the four kinds; the rule asks 90% in each, so it is measured but not yet used in the gate ([draft-judge.json](evidence/draft-judge.json)) | A judge that passes its own test, checked against letters that people marked |
| Analysts' decisions back into training | **Designed only** | Outcomes are recorded when a case is closed; nothing is retrained from them ([production-design.md](more/production-design.md#analysts-decisions-back-into-training)) | As designed |

## Qualities of the whole system

| Capability | State | What is there | What production needs in addition |
|---|---|---|---|
| 10,000 transactions a second; a score in 100 ms | **Designed only** | 289 a second held for three minutes with P99 at 49 ms on one laptop; by an estimate from that point, 24 partitions and workers keep the P99 at about 87 ms at the peak ([evidence-pack.md](evidence-pack.md#estimate-the-p99-at-the-production-peak-not-measured)) | Steps 1 to 7 of the strategy, measured |
| 300 analysts at once | **Partially built** | 300 people on one API process with 40 database connections and a stand-in model: none of 17,085 requests failed ([ADR 0042](adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)) | The same with the real model; several processes |
| Two regions; data stored in India | **Designed only** | One machine | [production-design.md](more/production-design.md#two-regions-and-where-the-data-lives) |
| Encryption in transit; encryption of disks and backups | **Designed only** | The vault's values are encrypted | TLS everywhere; managed encryption at rest |
| Key management | **Designed only** | Two keys in a local file | A key management service with a hardware security module |
