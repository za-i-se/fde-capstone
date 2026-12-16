# Architecture: the prototype, the production target, and the difference

For the client's engineering, security and operations teams. It says what is built and runs today, what a production system would look like, and where the two differ. Every measured number links to its evidence; every design choice links to its decision record ([docs/adr](adr/README.md)). Designs that were not built are in [production-design.md](more/production-design.md).

## 1. What the system does

A payment gateway's risk operations team works on fraud alerts, card-network disputes and merchant risk across six kinds of sources. The system takes those sources in, protects every sensitive value at the door, scores each transaction, gathers alerts into cases and cases into rings, tracks dispute deadlines and evidence, drafts dispute responses with citations, and answers analysts' questions from the records. People propose and approve privileged actions (hold a payout, refund, block a merchant); the system never takes one by itself.

Four rules shape everything else:

1. **Sensitive values are protected once, at ingestion, and nothing behind that point holds them in clear** ([ADR 0007](adr/0007-keyed-hash-tokens-and-vault.md)).
2. **Scoring never waits for, or even loads, a language model** ([ADR 0002](adr/0002-modular-monolith-two-processes.md)).
3. **A model writes claims; code checks them and decides** what is shown, and no model can change a record ([ADR 0015](adr/0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.md), [ADR 0019](adr/0019-copilot-tools-inside-the-gateway-statements-checked-drafts-only.md)).
4. **Access is checked in one place, and what the database can enforce, the database enforces** ([ADR 0016](adr/0016-access-checked-in-one-place-append-only-audit-log-gated-unmask.md), [ADR 0017](adr/0017-privileged-actions-as-state-transitions-enforced-in-the-database.md)).

## 2. The prototype as built

![The prototype as built](images/architecture-prototype.svg)

One codebase, a handful of processes, three stores, all on one machine under Docker Compose ([ADR 0006](adr/0006-docker-compose-local-stack.md)). The same parts also run as a staging environment on Azure, where the pipeline deploys every release that passed its gates ([ADR 0036](adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md)): the API with the console, the intake, the event stream, the scoring worker, the dispute agent, the two stores, and the dashboards behind a login ([ADR 0043](adr/0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.md)).

| Part | What it does | Code | Decision |
|---|---|---|---|
| Ingestion | Reads CSV, XML, JSON Lines, e-mail, PDF and scanned images; protects every field by a declared rule; publishes transactions to the stream and writes the rest to the database. Running it twice adds nothing | [ingestion/](../src/riskcopilot/ingestion/), [protection/](../src/riskcopilot/protection/) | [0007](adr/0007-keyed-hash-tokens-and-vault.md), [0008](adr/0008-presidio-for-names-rules-for-the-rest.md), [0009](adr/0009-psycopg-sql-migrations-two-roles.md), [0011](adr/0011-reading-documents-pdf-tables-and-strict-ocr.md) |
| Event stream | Carries protected transaction events from ingestion to the worker; a message is acknowledged by the broker before ingestion goes on | Redpanda (Kafka protocol), [stream/](../src/riskcopilot/stream/) | [0004](adr/0004-redpanda-event-stream.md), [0010](adr/0010-stream-first-transactions-idempotent-worker.md) |
| Scoring worker | Stores each transaction once, scores it with rules and a logistic regression, raises alerts, opens one case per customer, finds rings. Commits to the database first, to the stream second | [worker.py](../src/riskcopilot/worker.py), [scoring/](../src/riskcopilot/scoring/), [correlation/](../src/riskcopilot/correlation/) | [0010](adr/0010-stream-first-transactions-idempotent-worker.md), [0012](adr/0012-logistic-regression-with-rules-and-alert-threshold.md), [0013](adr/0013-cases-and-rings-through-conspicuous-links.md) |
| Intake | A process of its own that reads what was handed in at the console: a merchant's evidence, a file an analyst attached to a case, and source files an administrator handed over. A source file is inspected by its content before anything of it is admitted, then taken in and scored. Text is protected like any ingested document, and the clear file is deleted | [ingestion/intake.py](../src/riskcopilot/ingestion/intake.py), [receiving/](../src/riskcopilot/receiving/), [inspection/](../src/riskcopilot/inspection/) | [0026](adr/0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.md), [0037](adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md), [0040](adr/0040-an-administrator-hands-source-files-over-in-the-console.md) |
| Dispute agent | A service of its own that the fraud side tells over A2A when a case is closed as fraud. It records a finding on the customer's open disputes, stops a representment of a dispute the network itself calls fraud, and asks the model what the fraud means for the others, each claim checked against its sources | [agents/](../src/riskcopilot/agents/) | [0039](adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md) |
| Indexer and search | Cuts documents into chunks, embeds them with a local model, searches by full text and by vector and merges the two | [retrieval/](../src/riskcopilot/retrieval/) | [0014](adr/0014-hybrid-search-local-embeddings-vectors-without-text.md) |
| API | Sessions, the access check, queues, the approval workflow, dispute drafting, the copilot, unmasking | [api/](../src/riskcopilot/api/), [access/](../src/riskcopilot/access/), [actions/](../src/riskcopilot/actions/), [disputes/](../src/riskcopilot/disputes/), [copilot/](../src/riskcopilot/copilot/) | [0016](adr/0016-access-checked-in-one-place-append-only-audit-log-gated-unmask.md), [0017](adr/0017-privileged-actions-as-state-transitions-enforced-in-the-database.md), [0018](adr/0018-server-side-sessions-one-json-api-refund-analysis-by-code.md), [0019](adr/0019-copilot-tools-inside-the-gateway-statements-checked-drafts-only.md) |
| LLM gateway | The only code that calls a model: checks what goes out and what comes back for sensitive shapes, records every call, stops calling a provider that keeps failing | [llm/gateway.py](../src/riskcopilot/llm/gateway.py) | [0015](adr/0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.md), [0023](adr/0023-failures-injected-into-the-real-services-a-breaker-in-front-of-the-model.md) |
| Console | One static page, built from text only, under a content policy without exceptions. Its own words are English or Japanese from one table; records are shown as stored. The Overview shows the risk numbers, and the numbers follow the server every five seconds | [console/](../src/riskcopilot/console/) | [0020](adr/0020-console-as-a-static-page-built-from-text-only.md), [0034](adr/0034-risk-numbers-are-shown-in-the-console-and-grafana-is-for-running-the-service.md), [0038](adr/0038-the-console-speaks-two-languages-from-one-table-and-the-records-stay-as-stored.md) |
| PostgreSQL | The system of record: transactions, scores, alerts, cases, rings, disputes, documents, the audit log with a hash chain, the vault, sessions, actions. Two roles: the owner migrates and ingests, the application reads and adds | [db/migrations/](../src/riskcopilot/db/migrations/) | [0003](adr/0003-postgresql-system-of-record.md), [0009](adr/0009-psycopg-sql-migrations-two-roles.md) |
| Qdrant | Vectors and chunk IDs. No text | | [0014](adr/0014-hybrid-search-local-embeddings-vectors-without-text.md) |
| Traces | Every span is made in one module that lets only listed attributes out; viewed in Phoenix | [tracing.py](../src/riskcopilot/tracing.py) | [0022](adr/0022-traces-through-one-module-with-an-allowlist-viewer-chosen-by-running-two.md) |
| Pipeline | Three gates side by side (functional, security, quality); a release is a manifest of its parts, built only behind all three, checked by every process at start, and deployed to staging | [.github/workflows/ci.yml](../.github/workflows/ci.yml), [release/](../src/riskcopilot/release/) | [0021](adr/0021-release-manifest-three-gates-scanners-chosen-by-measurement.md), [0027](adr/0027-the-pipeline-runs-what-a-change-needs-measured-from-the-last-release.md), [0036](adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md) |
| Metrics, dashboards, drift | Numbers from two places: views of the database that a read-only role sees, and Prometheus. Two Grafana dashboards and four alert rules, all made from files. The fraud model is watched for drift from the outcomes cases are closed with | [monitoring/](../src/riskcopilot/monitoring/), [ops/grafana/](../ops/grafana/) | [0032](adr/0032-monitoring-numbers-come-from-two-places-and-a-dashboard-reads-through-views.md), [0033](adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md), [0035](adr/0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md) |

### How the parts are connected

**A transaction.** A file or a stream source reaches ingestion. Inside the clear zone each field is kept, dropped, tokenised or masked by its declared rule; a field without a rule stops the record. The protected event goes to the stream, keyed by customer. The worker reads it, scores it from the history it holds in memory, and in one database transaction stores the transaction, its score, its alert if any, and the case the alert belongs to. Then it confirms its place in the stream. A message that arrives twice finds its row and is skipped. An alert that links customers conspicuously (a shared device, a shared receiving account) makes or extends a ring.

**A dispute.** A chargeback file is ingested; the deadline is computed in the network's own time zone and tracked. Evidence arrives as files, through ingestion or uploaded by the merchant, and is read, protected and linked. Code judges whether the evidence required for the reason code is complete. For a complete dispute the model is asked for claims with sources; code checks each claim against its source and assembles the letter from the claims that passed. An analyst reads it; nothing is sent anywhere.

**A case closed as fraud.** The analyst closes the case; in the same database transaction a message for the dispute agent is written, holding IDs only. A thread sends it over A2A after checking the agent's signed card. The agent believes the database, not the message: it records a finding only for a case that is closed as fraud and only on that customer's open disputes. The dispute screen then shows what the fraud side found, and a dispute the network calls fraud gets no representment ([ADR 0039](adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)).

**A handed-over file.** An administrator hands a source file over in the console. The API stores it unopened; the intake judges by its content what it is, refuses a whole file that is dangerous (a program, a PDF with active content, an archive that writes outside its folder), stops single rows with their reason, and hands the rest to ingestion. Transactions are scored in the same round, complaints and policies become searchable, and the file is deleted. The report holds counts and kinds, never a value ([ADR 0037](adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md), [ADR 0040](adr/0040-an-administrator-hands-source-files-over-in-the-console.md)).

**A question.** A person asks the copilot. A request for card data is answered by code before any model is called. Otherwise code first runs the read-only tools the question plainly needs ([ADR 0041](adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)), and the model may call more, which run as that person and return only what that person may see. Each sentence of the answer is checked against the tool results it cites; a sentence that does not hold is shown as dropped. The copilot can prepare a draft of a letter or of a privileged action. It cannot approve, execute or change anything.

**A privileged action.** A person proposes; the database decides whether this person may, whether the amount needs one approval or two, and refuses the proposer as approver. Execution goes to a simulator keyed by the action, so a repeated request does nothing. Every step is an audit row in a chain of hashes.

## 3. Trust boundaries, and where sensitive data exists in clear

![Trust boundaries and the five places where a sensitive value is in clear](images/trust-boundaries.svg)

There are three zones. **Outside** is everything we do not control: the sources, people's browsers, the model provider. The **edge** is the small set of processes that handle clear values. The **protected core** is everything else, and it holds tokens, masks, the BIN and last four digits of a card, and nothing more.

| # | Place | What is in clear | For how long | Who can reach it | What limits the harm |
|---|---|---|---|---|---|
| 1 | Source files as they arrive | Everything the source holds, card numbers included | Until the operator removes the file | The operator who runs ingestion | Outside this system. In production the gateway tokenises before sending (section 5) |
| 2 | The ingestion clear zone | One record, in memory | While that record is parsed and protected | The ingestion process | An error raised there is replaced by one that carries the kind of error and the position, never the value ([ADR 0009](adr/0009-psycopg-sql-migrations-two-roles.md)); the log has a last safety net that redacts sensitive shapes |
| 3 | The upload inbox | A file a merchant uploaded, one an analyst attached to a case, or a source file an administrator handed over, unopened | Until the intake has read it, then it is deleted | The API (writes), the intake (reads) | The API never opens the file; 5 MB, three formats by their first bytes, ten files an hour per dispute ([ADR 0026](adr/0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.md)); source files from an administrator only, thirty an hour ([ADR 0040](adr/0040-an-administrator-hands-source-files-over-in-the-console.md)) |
| 4 | The vault | Names, contact details, addresses, bank accounts, UPI and wallet IDs, as AES-256-GCM ciphertext | As long as the record is kept | The key is given to the API and to ingestion only; the scoring worker is not given it | A value is read one at a time through a database gate that checks the person's role and writes the audit row before it returns anything ([ADR 0016](adr/0016-access-checked-in-one-place-append-only-audit-log-gated-unmask.md)) |
| 5 | A person's screen | One unmasked value | Seconds: the console clears it by itself | The entitled person | Recorded as a security event with the person, the value's token and the reason ([ADR 0020](adr/0020-console-as-a-static-page-built-from-text-only.md)) |

**Not stored anywhere, in any form**: full card numbers, CVV, card expiry, device fingerprints, IP addresses. A card is a token with its BIN and last four digits. What the system does not hold it cannot leak, and a request for it fails because there is nothing to return.

**Never in clear**, and proven by tests that plant known values and look for them at every exit ([access-control-negative-tests.json](evidence/access-control-negative-tests.json), [search-index-leak-check.json](evidence/search-index-leak-check.json), [draft-evaluation.json](evidence/draft-evaluation.json), [tracing.json](evidence/tracing.json)): the event stream, the tables, the search index and the vectors, prompts and model answers, logs, traces, the chat.

**The boundaries that are crossed, and what checks the crossing:**

| Crossing | Check |
|---|---|
| A browser to the API | A server-side session in a cookie that scripts cannot read and other sites cannot send; a header that only our own page adds on every request that changes something; one access check that reads the person's roles from the database at every call |
| The API to the model provider | The gateway checks the outgoing text for sensitive shapes and stops the call; text that came from documents is fenced as data; the answer is checked the same way before it is used |
| A merchant's file to the system | Taken unopened; read by a separate process with no access to sessions or the API; text protected like any ingested document; instructions found in it are removed and recorded |
| A handed-over source file to the system | From an administrator only; taken unopened; inspected by its content before anything is admitted: a dangerous file is refused whole, a row is stopped with its reason, a card number in clear is tokenised on the way in ([ADR 0037](adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md)) |
| The fraud side to the dispute agent | The agent's card is signed and checked before anything is sent; a token on every message; the message holds IDs only, and the agent checks them against the database ([ADR 0039](adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)) |
| A release to a running process | The process compares its own code, model and rules with the manifest and does not start when they differ |

## 4. Capacity: what the brief's numbers mean in machines and bytes

Inputs from the brief: 25 million transactions a day, 10,000 a second at the peak, 40,000 merchants, 6,000 disputes a week, 300 analysts at once. Unit values measured on the prototype; totals computed from them.

| Quantity | Measured unit value | At the brief's scale |
|---|---|---|
| Average rate | | 25,000,000 / 86,400 = **289 transactions a second**; the peak is 35 times that |
| Stream | 0.5 KB for an event as it arrives; about 0.9 KB protected | 22 GB a day; with three copies and seven days kept, **about 470 GB**. At the peak 9 MB a second arrive |
| Database rows | 1.2 KB for a transaction with its score, alert and case (64 MB for 53,500 transactions, [load-test.json](evidence/load-test.json)) | **30 GB a day**, 0.9 TB a month. Hence: tables partitioned by day, 90 days in the database (2.7 TB), older days as files in object storage |
| Scoring workers | One worker stores and scores 800 to 1,050 a second, limited by round trips to the database, not by CPU ([evidence-pack.md](evidence-pack.md)) | The average needs one worker. **The peak needs 10 to 13 as measured; 24 partitions and workers planned** so that the P99 stays under 100 ms at the worst measured rate ([estimate](evidence-pack.md#estimate-the-p99-at-the-production-peak-not-measured)) and a worker can fail during the peak |
| Scoring itself | 0.02 ms for one score ([scoring-latency.json](evidence/scoring-latency.json)) | CPU is not the limit at any of these rates; the database round trip and the shared history are |
| Delay of a score | P99 49 ms at 289 a second on one laptop | The 100 ms target is met at the average rate on one machine; at the peak it depends on steps 1 to 4 of the [strategy](evidence-pack.md#the-way-to-10000-transactions-a-second-with-a-score-in-100-ms-p99) |
| Disputes and evidence | 2.1 evidence files for a dispute that has any; 2.8 chunks for a document; 1.5 KB for a vector | 6,000 disputes a week are 310,000 a year, about 650,000 files and 1.8 million chunks: **3 GB of vectors a year**. Search is not a scaling problem |
| Dispute letters | 1,923 input and 956 output tokens for a letter, 4.8 seconds at the median, $0.0007 at list price ([draft-evaluation.json](evidence/draft-evaluation.json)) | 6,000 letters a week: **about $4 a week** |
| Copilot answers | About 3,000 to 7,000 input tokens and $0.0007 for an answer ([copilot-sample-questions.json](evidence/copilot-sample-questions.json)); 3.7 seconds at the median since the tools a question needs run ahead of the model ([load-test.json](evidence/load-test.json), [ADR 0041](adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)) | 300 analysts asking 40 questions a day: 12,000 answers, **about $8 a day**. The model's cost is small beside one analyst's hour; its time is the constraint |
| API | With 50 people at once: 17 requests a second, no failures, one process, 40 database connections ([evidence-pack.md](evidence-pack.md)) | 300 people: one process with 40 connections served them with no failures once the connection is given back while the model thinks ([ADR 0042](adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)); two or more for availability |

The token prices are the provider's list prices on the day of the measurement and will change; the token counts are ours.

## 5. The production target

![Target production architecture](images/architecture-production.svg)

The production system is the same design with each part multiplied, made redundant and placed inside India. The parts that do not exist in the prototype are purple in the diagram.

- **Tokenisation moves to the gateway's edge.** Today ingestion is where a card number is last seen. In production the gateway's own tokenisation service, with keys in a hardware security module, hands this platform tokens only. The clear zone leaves this system, and with it most of the card-data scope ([production-design.md](more/production-design.md#key-management-and-the-scope-of-card-data-rules)).
- **The event stream is three brokers** with every message on all three before it is confirmed, and 24 partitions keyed by customer, as today ([estimate](evidence-pack.md#estimate-the-p99-at-the-production-peak-not-measured)).
- **A pool of workers**, one per partition, added and removed by the number of events waiting. The history the score needs moves from each worker's memory to a shared store.
- **The database is highly available**: a standby in another zone, read replicas for the console, tables partitioned by day.
- **Evidence files go to object storage**, encrypted and versioned, in place of a folder.
- **The API runs as several stateless instances** behind a load balancer and a web application firewall. Sessions are in the database already.
- **People sign in through the client's single sign-on**; roles come from its directory.
- **Keys live in a key management service**, are rotated, and no one person can use them alone.
- **The model is reached at an endpoint in the region**, through the same gateway and breaker.
- **One observability stack** takes the traces, metrics and audit events, shows dashboards and pages a person.
- **Two regions inside India**, both serving, so that payment data never leaves the country ([production-design.md](more/production-design.md#two-regions-and-where-the-data-lives)).

## 6. The difference, marked

| Aspect | Prototype | Production | Mark |
|---|---|---|---|
| Where it runs | One laptop, Docker Compose | Two regions in India, three zones each | **Different** |
| Reachable by other people | Yes: a staging environment on Azure, behind a login ([ADR 0036](adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md)) | Yes | **Extended** |
| Clear card numbers | Seen by ingestion, then gone | Never reach this system: tokenised by the gateway | **Different** |
| Protection of values | Keyed-hash tokens, masks, encrypted vault, free text by rules and name detection | The same | Same |
| Keys | Two keys in a local `.env`, generated by `make setup` | A key management service with a hardware security module, rotation, split duties | **Different** |
| Event stream | One broker, one partition, no replica | Three brokers, 24 partitions, three copies | **Scaled out** |
| Scoring worker | One process; history in memory, rebuilt from the database at start | One per partition; history in a shared store | **Scaled out; the shared history is new** |
| Commit of a score | Within 20 ms of scoring, one statement at a time | The same bound; statements sent together; the score published before it is stored | **Changed** |
| Database | One instance, no replica, no partitions | Standby, read replicas, daily partitions, old days in object storage | **Scaled out** |
| Evidence files | A local folder | Object storage | **Replaced** |
| Files handed over | An administrator hands source files over in the console; inspected before anything is admitted ([ADR 0040](adr/0040-an-administrator-hands-source-files-over-in-the-console.md)) | The same inspection in front of the live feeds; malware scanning | Same, one addition |
| Search | Full text and vectors merged; local embedding model | The same; vector store replicated | Same |
| Model calls | One gateway; checks out and in; breaker; calls recorded | The same, to an endpoint in the region | Same |
| Copilot | Read-only tools, statements checked, drafts only; the tools a question plainly needs run first, and the database connection is given back while the model is asked ([ADR 0041](adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md), [ADR 0042](adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)) | The same | Same |
| Sign-in | Passwords of demo users, server-side sessions | Single sign-on; the same sessions | **Replaced** |
| Access check and audit | One check, roles read at every call; append-only log with a hash chain | The same; the chain's head also written to a store this system cannot change | Same, one addition |
| Privileged actions | Database-enforced workflow; execution against a simulator | The same workflow; execution against the gateway's real payout and refund services | **The simulator is a stub** |
| Card networks, banks, notifications | Files read from a folder; nothing is sent | Network and bank integrations | **Stubbed** |
| Encryption in transit | Plain connections on one machine | TLS everywhere, mutual TLS between services | **Different; not built** |
| Encryption at rest | The vault's values; nothing else | The vault's values, plus every disk and backup | **Different; not built** |
| Pipeline | Three gates, a manifest, an image that is checked, and a deployment of that image to staging | The same, then staging, then production with a small share of traffic first | **Extended** |
| Health of a release | A check that is asked ([ADR 0029](adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md)) | The same check on a schedule, with a page | **Extended** |
| Traces | Built; one viewer | The same spans to the observability stack | Same |
| Metrics and dashboards | Prometheus and Grafana beside the application: two dashboards and four alert rules ([ADR 0033](adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)) | The same numbers in the observability stack, with a page to a person | **Extended** |
| Drift of the fraud model | Precision from outcomes, recall from confirmed chargebacks and the spread of scores, by week ([ADR 0035](adr/0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md)) | The same on a schedule, per feature, opening a task to retrain | **Extended** |
| Several agents | The fraud side tells a separate dispute agent over A2A, and that agent judges with the model ([ADR 0039](adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)); triage, ring investigation and merchant risk are tools of the one copilot | Agents with narrow tool sets for long work that nobody waits for ([production-design.md](more/production-design.md#several-agents-working-together)) | **Partly built** |
| A judge of dispute letters; feedback into training | A second model marks each letter and was tested with letters made worse on purpose; by its own rule not yet usable ([draft-judge.json](evidence/draft-judge.json)). Outcomes are recorded; nothing is retrained from them | Designed in [production-design.md](more/production-design.md#analysts-decisions-back-into-training) | **The judge is measured; the rest is designed only** |

## 7. How the design meets each non-functional requirement

"Tested" says what was actually measured. A design that was not measured is not a result; the full list of what is unmet or untested, with the reason and the plan, is the exceptions document.

| Requirement | How the design meets it | Tested |
|---|---|---|
| 25 million a day; 10,000 a second at the peak | Partitions and a worker each; batched writes; the score published before it is stored | The average rate (289 a second) was held for three minutes on a laptop. **The peak is untested** |
| Score within 100 ms (P99) | Scoring is 0.02 ms; the commit is bounded at 20 ms | P99 49 ms at 289 a second on one machine. **Untested at the peak** |
| Case within 30 seconds of the first alert | The case is opened in the same database transaction as the alert | At most 112 ms steady; 17 seconds in a burst above one worker's limit |
| Copilot answer within 8 seconds (P95) | Nearly all of it is the model's time, so the tools a question plainly needs run before the model is asked ([ADR 0041](adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)) | **Met in one run**: 5.3 seconds in 20 answers (9.6 and 11.5 before) |
| 40,000 merchants, 120+ alert types, 6,000 disputes a week, 300 analysts | Nothing in the design is per merchant; search and letters are small at this size (section 4) | 300 people at once on one process with a stand-in model: no failures. **40,000 merchants and 120 alert types are untested** |
| 99.99% for scoring, 99.9% for the copilot | No single instance on the scoring path; scoring does not depend on the model or the vector store | Failures of the broker, the model provider and the vector store were injected ([failure-drills.json](evidence/failure-drills.json)). **Availability over time is untested** |
| Scoring never depends on the LLM | The worker does not import any model code; a test fails if it does | Scoring ran at 1.02 times its usual rate with the provider cut off |
| No clear card or account data in prompts, embeddings or logs | Protection at ingestion; a last check at each exit | Planted values searched for at every exit: none found |
| Role-based access; approved and audited privileged actions | One check; the database enforces the workflow | Negative tests for every role and every step ([access-control-negative-tests.json](evidence/access-control-negative-tests.json), [privileged-actions.json](evidence/privileged-actions.json)) |
| Encryption in transit and at rest | TLS and disk encryption in production; vault values encrypted today | **Only the vault's encryption is built and tested** |
| PCI DSS principles, RBI storage rules, DPDP Act 2023 | Section 5 and [production-design.md](more/production-design.md#rules-for-payment-and-personal-data) | **A mapping of principles, not an assessment** |
| Full audit trail | Append-only log, each row hashed with the one before | Tested, a changed row included |
| No lost events; no duplicate cases or double refunds; idempotent actions | Database first, stream second; one open case per customer by a unique index; actions keyed | 163,100 events under load, a killed broker, a crash between the two commits: none lost, none twice |
| Recall of 80% at the agreed alert budget; evidence completeness 90% | Rules plus a model with a threshold set from the budget; completeness judged by code | Recall 0.916 on transactions never trained on; completeness 1.00 on the labelled set |
| Rollback within 15 minutes, with verification | Start the previous manifest; compute again what the bad release scored; compare with a control | 16.6 seconds on 8,000 transactions ([bad-release-drill.json](evidence/bad-release-drill.json)). **Untested at production volume** |
| Traces, audit events, risk metrics, dashboards | One tracing module; audit and security events in the database | Traces, audit events, metrics and the two dashboards are built and tested |
