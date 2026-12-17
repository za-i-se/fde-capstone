# Architecture Decision Records

One file per decision: context, options considered, decision, trade-offs. A decision is never edited after it is accepted; a later ADR supersedes it.

Every ADR ends with a section **Where in the code**: the files that implement the decision and the tests that hold it in place. That list is kept current as the code grows; the decision text above it is not changed.

## Start with these eight

The decisions that shape the architecture and the choice of technology. The others refine one of them.

| ADR | The decision, and why |
|---|---|
| [0002](0002-modular-monolith-two-processes.md) | One codebase, two processes: scoring never waits for, or even loads, a language model |
| [0003](0003-postgresql-system-of-record.md) | PostgreSQL is the system of record: a container locally and on staging, a managed service in the production design; schema changes are migration files |
| [0004](0004-redpanda-event-stream.md) | Redpanda (the Kafka protocol) carries transactions; delivery is at least once and the worker stores each event once |
| [0007](0007-keyed-hash-tokens-and-vault.md) | Sensitive values are protected once, at the door: keyed-hash tokens, a vault for what may be unmasked, no card number stored |
| [0012](0012-logistic-regression-with-rules-and-alert-threshold.md) | Rules plus a logistic regression, with the threshold set from an agreed alert budget: explainable reason codes |
| [0014](0014-hybrid-search-local-embeddings-vectors-without-text.md) | Hybrid search with a local embedding model; the vector store holds no text |
| [0015](0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.md) | One gateway to the model: the model writes claims, code checks each against its source |
| [0021](0021-release-manifest-three-gates-scanners-chosen-by-measurement.md) | A release is a manifest built only behind three gates, and every process checks itself against it |

## Every decision

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-python-fastapi.md) | Python 3.12, FastAPI and Pydantic for the whole prototype | Accepted |
| [0002](0002-modular-monolith-two-processes.md) | One codebase, two processes: scoring worker and API | Accepted |
| [0003](0003-postgresql-system-of-record.md) | PostgreSQL as the system of record; a container locally and on staging, a managed service in production | Accepted |
| [0004](0004-redpanda-event-stream.md) | Redpanda (Kafka API) as the event stream | Accepted |
| [0005](0005-single-llm-gateway-module.md) | Every LLM and embedding call goes through one gateway module | Superseded by 0015 (embeddings: 0014) |
| [0006](0006-docker-compose-local-stack.md) | Docker Compose is the local stack and the unit of failure testing | Accepted |
| [0007](0007-keyed-hash-tokens-and-vault.md) | Tokens are keyed hashes; a vault holds only what must be unmasked; card numbers are not stored | Accepted |
| [0008](0008-presidio-for-names-rules-for-the-rest.md) | Free text is protected by rules first; Presidio finds names; replacement is our own | Accepted |
| [0009](0009-psycopg-sql-migrations-two-roles.md) | psycopg 3 with plain SQL migrations; two database roles; idempotent ingestion through a clear zone | Accepted |
| [0010](0010-stream-first-transactions-idempotent-worker.md) | Transactions go through the stream first; the worker stores them idempotently | Accepted |
| [0011](0011-reading-documents-pdf-tables-and-strict-ocr.md) | Documents are read table-aware; OCR text is protected strictly; names come from the case | Accepted |
| [0012](0012-logistic-regression-with-rules-and-alert-threshold.md) | Fraud score = rules plus a logistic regression kept as JSON; threshold from an agreed alert budget | Accepted |
| [0013](0013-cases-and-rings-through-conspicuous-links.md) | One open case per customer; rings through conspicuous links; family tokens keep look-alike links | Accepted |
| [0014](0014-hybrid-search-local-embeddings-vectors-without-text.md) | Hybrid search (full-text and vectors merged by rank) with a local embedding model; the vector database holds no text | Accepted |
| [0015](0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.md) | One LLM gateway on the provider's SDK; the model writes claims, code checks them against their sources and writes the letter | Accepted |
| [0016](0016-access-checked-in-one-place-append-only-audit-log-gated-unmask.md) | Access is checked in one place with roles read at every call; an append-only audit log with a hash chain; unmasking through a database gate | Accepted |
| [0017](0017-privileged-actions-as-state-transitions-enforced-in-the-database.md) | Privileged actions are state transitions whose rules the database enforces; execution through an idempotent simulator; reversal as an action of its own | Accepted |
| [0018](0018-server-side-sessions-one-json-api-refund-analysis-by-code.md) | Server-side sessions; one JSON API in front of functions that act "as" a person; the cause of a refund spike is counted, not guessed | Accepted |
| [0019](0019-copilot-tools-inside-the-gateway-statements-checked-drafts-only.md) | The copilot calls read-only tools inside the LLM gateway; its statements are checked against the tool results; it can prepare a draft and nothing more | Accepted |
| [0020](0020-console-as-a-static-page-built-from-text-only.md) | The console is one static page without a build step, built from text only under a content policy without exceptions; a clear value leaves the screen by itself | Accepted |
| [0021](0021-release-manifest-three-gates-scanners-chosen-by-measurement.md) | A release is a manifest of its parts, checked at start; three gates side by side before a release is built; scanners chosen by running the candidates | Accepted |
| [0022](0022-traces-through-one-module-with-an-allowlist-viewer-chosen-by-running-two.md) | Traces are made in one module that lets only listed attributes out; the trace crosses the event stream in the message headers; the viewer (Phoenix) was chosen by running two candidates on the same spans | Accepted |
| [0023](0023-failures-injected-into-the-real-services-a-breaker-in-front-of-the-model.md) | Failures are injected into the real services, outside the application (broker killed, provider's connection cut, vector database stopped); the LLM gateway stops calling a provider that keeps failing | Accepted |
| [0024](0024-roles-follow-the-brief-one-analyst-role-compliance-apart-from-administration.md) | The roles follow the people the brief names: one analyst role in place of two; compliance kept apart from administration; a revised policy replaces its text at ingestion | Accepted |
| [0025](0025-the-full-card-number-is-refused-the-last-four-digits-are-given.md) | Asked for a full card number, the copilot refuses by code, records the request and gives the last four digits of a card the person may see | Accepted |
| [0026](0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.md) | A merchant user submits evidence from the console for a dispute of their own merchant; the API takes the file unopened and a separate intake reads, protects and deletes it | Accepted |
| [0027](0027-the-pipeline-runs-what-a-change-needs-measured-from-the-last-release.md) | The pipeline runs what a change needs: a newer push replaces the run before it; a change of listed documents gets the secret scan and the requirements check only, measured from the last release | Accepted |
| [0028](0028-load-tests-on-one-machine-find-bottlenecks-not-capacity.md) | Load tests on one machine look for the first bottleneck, not for capacity; the scoring path is loaded by the clock with a script of our own, the API with Locust; the worker commits after 20 ms at most and the API's connections are a setting | Accepted |
| [0029](0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md) | A bad release is found by its share of alerts against the release before, rolled back by starting the previous manifest, and repaired by computing again what it scored; every score names its rules | Accepted |
| [0030](0030-search-filters-are-labels-on-the-chunk-applied-to-both-sides.md) | Search filters (reason code, payment method, days) are labels on the chunk and beside the vector, applied to both sides of the hybrid search; a changed label is replaced without embedding again | Accepted |
| [0031](0031-a-case-is-closed-with-an-outcome-and-what-was-judged-stays.md) | A case is closed as fraud or as a false alarm by a database function, only by its assignee; a closed case does not move and its alerts are not scored again; the demo data's outcomes are simulated and marked | Accepted |
| [0032](0032-monitoring-numbers-come-from-two-places-and-a-dashboard-reads-through-views.md) | Business numbers are counted from the database through a schema of views and a role that reads nothing else; process numbers are served by each process on a port of its own and collected by Prometheus; no value of a record is a label | Accepted |
| [0033](0033-dashboards-and-alert-rules-are-files-made-by-a-script.md) | Grafana beside the application, set entirely from files; two dashboards generated by a script from one short description per panel; three alert rules; every query tested as the role Grafana reads with | Accepted |
| [0034](0034-risk-numbers-are-shown-in-the-console-and-grafana-is-for-running-the-service.md) | The risk numbers are shown in the console's Overview to the people who do the work, counted from the same views as the Grafana dashboard and shown by the permissions people already have; Grafana is for running the service | Accepted |
| [0035](0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md) | Drift of the fraud model is read from precision by week (case outcomes), recall on fraud a chargeback confirmed, and the spread of scores; degraded under the gate's floors or on a drop; shown in the console and Grafana, and a check that fails | Accepted |
| [0036](0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md) | Staging on Azure Container Apps; only the pipeline deploys, and only a release that passed the three gates; login without a stored password; secrets in a key vault; synthetic data made inside the environment | Accepted |
| [0037](0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md) | A file somebody hands over is inspected before anything is admitted: judged by content, columns found by meaning, files refused, rows stopped with a reason, card numbers counted for protection, fraud named by plain rules; nothing run, nothing stored | Accepted |
| [0038](0038-the-console-speaks-two-languages-from-one-table-and-the-records-stay-as-stored.md) | The console in English or Japanese from one table applied where elements are built; records are never translated; the choice is an HttpOnly cookie; the copilot answers in the language of the page and its card-data guard works in both |
| [0039](0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md) | A case closed as fraud is sent over A2A (signed Agent Card, JSON-RPC `message/send`, bearer token) from an outbox written in the same transaction to a separate dispute agent, which checks the database, records findings once and stops representments of fraud disputes; MCP not used, and why |
| [0040](0040-an-administrator-hands-source-files-over-in-the-console.md) | An administrator hands source files over in the console; the API stores them unopened, the intake inspects them (ADR 0037), takes in every source but merchant evidence (told apart by content), scores transactions and indexes complaints and policies in the same round, records the outcome without values and deletes the file |
| [0041](0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md) | The copilot runs the read-only tools a question plainly needs (a named record, deadlines, rings, else a knowledge search) before the model is first asked, so most answers take one model call: P95 5.3 s with the real model, from 9.6 |
| [0042](0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md) | A copilot answer gives its database connection back while the model thinks, and the API runs 200 threads: 300 people on one process, none of 17,085 requests failed (17% before) |
| [0043](0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.md) | Staging runs the event stream, the scoring worker and the dashboards (Redpanda, Prometheus and Grafana as container apps, Grafana behind a login); there the intake publishes handed-over transactions to the stream and the worker scores them |
| [0044](0044-what-people-do-about-a-disputes-missing-evidence-and-deadline-is-a-recorded-step.md) | What people do about a dispute's missing evidence and its deadline (an analyst asks the merchant, the team lead accepts or contests inside the 48 hours, the team lead records a missed deadline with its loss) is an append-only step that one database function checks and writes; the dispute's status is not touched |
| [0045](0045-a-dispute-shows-what-the-customers-fraud-case-found-read-from-the-case.md) | A dispute shows what the customer's fraud case found (fraud, false alarm, open), read from the case each time by one function, so a chargeback that arrives after the case was closed has it too; the finding is the customer's case, not the payment, and the page says so |
| [0046](0046-an-alert-gets-its-own-outcome-when-its-case-is-closed.md) | An alert gets its own outcome when its case is closed: closing as fraud asks which payments were fraud, the database writes each alert's outcome, and precision and the false positive rate are counted by payment in the Overview, Grafana and the drift check | A dispute shows what the customer's fraud case found (fraud, false alarm, open), read from the case each time by one function, so a chargeback that arrives after the case was closed has it too; the finding is the customer's case, not the payment, and the page says so |

Decisions still open are in [exceptions.md](../exceptions.md) and [risks.md](../risks.md).
