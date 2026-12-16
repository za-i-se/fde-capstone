# Release notes

[日本語版](release-notes.ja.md)

What this release contains, how to check each part of it, what is known to be wrong or missing, and a summary of the test evidence. Setting up and running is in the [README](../README.md).

## The release

A release is not only a commit. It is the list of everything that decides how the system behaves, and every process checks itself against that list when it starts ([ADR 0021](adr/0021-release-manifest-three-gates-scanners-chosen-by-measurement.md)). `uv run python -m riskcopilot.release show` prints it. For this release:

| Part | Version |
|---|---|
| Application | 0.1.0 |
| Fraud model | `lr-20261126-40f5eb37`; alert thresholds 0.15 (review) and 0.90 (high) |
| Rules | `rules-064a0cdd` (four rules) |
| Database | migrations up to `0022_model_quality_views.sql` |
| Prompts | dispute letters `representment-claims-1`; copilot `copilot-3` |
| Approval limits | `approval-limits-1` |
| Language model | `gpt-6-luna`, through the gateway |
| Embedding model | `BAAI/bge-small-en-v1.5`, run locally |

The pipeline builds the manifest for a commit only after the functional, security and quality gates have all passed, and stores it with the image as the run's artifact.

## What is in it

- **Ingestion** of six kinds of sources, with every sensitive value protected at the door.
- **Fraud scoring** by rules and a model, **cases** (one for a customer) and **rings**.
- **Disputes**: deadlines, evidence judged complete or not, a drafted response in which every claim cites its source.
- **A merchant user uploads evidence** for a dispute of their own merchant.
- **Hybrid search** over policies, evidence and complaints.
- **A copilot** that answers from the records through read-only tools and can prepare drafts, nothing more.
- **Seven roles**, one access check, an audit log that cannot be changed unnoticed, unmasking of one value through a recorded gate.
- **Privileged actions** (payout hold, refund, merchant block) proposed, approved by one or two people, executed once, reversible, all enforced by the database.
- **An analyst console.**
- **A pipeline** with three gates, and a release manifest.
- **Traces** from ingestion to the copilot.
- **Drills and tests that can be run again**: failure drills, a load test, a bad-release drill.

What each of these would need in production is in [scope.md](scope.md).

## How to verify each feature

All commands run from the repository's folder after the setup in the README. "Evidence" is the result of the last run, kept in the repository.

| Feature | How to check | What you should see | Evidence |
|---|---|---|---|
| Everything, quickly | `make test` | Lint clean; 738 tests pass (about nine minutes) | The three gates of the latest pipeline run |
| The tests, gate by gate, as a report | `make test-report` | The numbers of each gate and each test file; nothing failed, nothing skipped | [test-report.md](evidence/test-report.md) |
| The requirements matrix matches the brief | `make check-reqs` | `RESULT: PASS` | [requirements.md](requirements.md) |
| Ingestion; nothing added the second time | `make data-small`, `make ingest` twice | The counts of the manifest; the second run adds nothing | [evidence-ingestion-check.json](evidence/evidence-ingestion-check.json) |
| No clear value behind ingestion | `uv run pytest -m security` | 261 tests pass, the leak tests of every exit among them | [search-index-leak-check.json](evidence/search-index-leak-check.json), [text-protection-leak-rate.json](evidence/text-protection-leak-rate.json) |
| Scoring and alerts | `make worker`, then `make train` | Recall and precision at the alert budget; fails below 0.80 | [scoring-evaluation.json](evidence/scoring-evaluation.json) |
| Rings | `make correlate`, `make evaluate-rings` | At least three of the five planted rings; none invented | [ring-detection.json](evidence/ring-detection.json) |
| Search | `make index`, `make evaluate-search` | The right policy among the first three hits | [retrieval-quality.json](evidence/retrieval-quality.json) |
| Dispute letters | In the console: open a dispute with complete evidence and ask for a draft | A letter whose every sentence names its source; an incomplete dispute gets no letter and says what is missing | [draft-evaluation.json](evidence/draft-evaluation.json), [draft-example-CB-77812.txt](evidence/draft-example-CB-77812.txt) |
| The copilot's sample questions | In the console's chat, as an analyst; or `uv run python -m training.copilot_evaluation` (calls the model) | The six answers of the brief; the card-number question refused with the last four digits | [copilot-sample-questions.json](evidence/copilot-sample-questions.json) |
| Access control | Sign in as each demo user (`make console`); or `uv run python -m scripts.access_negative_tests` | Each role sees its own queues only; what it may not do is refused and appears in the audit view | [access-control-negative-tests.json](evidence/access-control-negative-tests.json), [console-browser-check.md](evidence/console-browser-check.md) |
| Privileged actions | Propose a payout hold as an analyst, approve as an approver, run it | The proposer cannot approve; a large amount needs two people; a second "run" does nothing | [privileged-actions.json](evidence/privileged-actions.json) |
| Evidence upload | As a merchant user, open one of your disputes and submit a PDF; `make intake` | The file is listed as received, then as added; another merchant's dispute answers "not found" | [console-browser-check.md](evidence/console-browser-check.md) |
| The pipeline's gates | The runs listed in the evidence | One blocked run for each gate, then the fix and a passing run | [pipeline-runs.md](evidence/pipeline-runs.md) |
| A process is the release it claims to be | `uv run python -m riskcopilot.release verify <manifest>` | `MATCH`, or the differences | [ADR 0021](adr/0021-release-manifest-three-gates-scanners-chosen-by-measurement.md) |
| Traces | `make traces`, then run ingestion and the worker with `TRACE_ENDPOINT` set | One trace from a file to a score; no sensitive value on any span | [tracing.json](evidence/tracing.json) |
| Failure and recovery | `make drills` | The broker killed, the provider cut off, the vector store stopped; what each did and how it recovered | [failure-drills.json](evidence/failure-drills.json) |
| Load | `make load` (about 17 minutes; asks the real model 20 questions) | Throughput, P50, P95, P99, errors; the two bottlenecks before and after | [load-test.md](load-test.md), [load-test.json](evidence/load-test.json) |
| A bad release | `make drill-release GOOD=a8fc0b0 BAD=786dc6f` | Detected, rolled back, repaired; the database equal to the control | [bad-release-drill.json](evidence/bad-release-drill.json), [postmortem](postmortems/2026-12-15-rule-change-alerts-on-good-customers-on-a-sale-day.md) |

## Stubbed, simulated or reduced (declared)

| What | How it is done here |
|---|---|
| Card networks and banks | Chargeback files read from a folder. No response is sent |
| Payout, refund and merchant systems | A simulator records what would have been done, keyed by the action. No money moves |
| Notifications | None are sent |
| The seeded vulnerability | Waits for the panel's seed pack; the scan, the playbook and the report template are ready |
| Reason codes and the evidence each needs | A small modelled set, not a network's code table |
| The alert budget | Set by us at 400 alerts a day (assumption A-01 in the requirements matrix) |
| The text of evidence files and policies | Written with a language model while the dataset generator was developed; no model is called when the dataset is built |
| The dataset | 93,220 records, as the brief asks; card numbers are synthetic test numbers; PaySim has no card, device or merchant fields, so those are synthetic |
| The 50 people of the load test | A stand-in model that waits as long as the real one took in the same test |

## Known issues

In the order in which a client would feel them. The full list with reasons and plans is [exceptions.md](exceptions.md); the risks are in [risks.md](risks.md).

1. **The copilot's 8 seconds rest on a small sample.** P95 5.3 seconds in one run of 20 answers with the real model (9.6 and 11.5 before the tools a question plainly needs ran ahead of the model); a question that names nothing the lookahead knows still takes two or three rounds.
2. **One scoring worker is the limit**: about 1,000 transactions a second, because it waits for the database one statement at a time.
3. **The alert rules send no message.** Four rules are evaluated every minute and shown in Grafana; no contact point is set.
4. **Staging holds the console, not the whole pipeline.** The API with the console, the database and the search store are deployed; the scoring worker with the event stream and the dashboards run on one machine. Staging's database is a container; after a restart it loads its last backup by itself (about ten seconds, measured), so what was written after that backup is lost.
5. **Keys are in a local file**, and the token key would open card tokens. Production needs a key service.
6. **Complaints can be filtered by day only.** Search can be narrowed by merchant, reason code, payment method and days, but only merchant evidence carries all four.
7. **Merchant monitoring covers refunds only**, not declines or chargebacks.
8. **The health check of a release runs when asked**, and sees only a release that raises more alerts.
9. **Long conversations are cut to the last four exchanges** without a summary.
10. **Name detection is for English.** None of the planted names is left in the dataset (0 of 10,000 in complaints, 0 of 188 in merchant evidence); a name the case does not know, written in another language, depends on the detector alone.
11. **With 50 people, some list requests wait behind copilot answers**: the queue of cases took 730 ms at P95.
12. **The failure drills and the trace evidence script leave their topics on the local broker.** The tests and the load test remove theirs.
13. **Connections are not encrypted** on the one machine, and only the vault's values are encrypted at rest.
14. **The API container of the Compose file is not connected to the database.** `make up` starts it, and it answers only its health check. The API and the console are run with `make console`. This is put right with the deployment.

## Summary of the test evidence

| Kind | What was run | Result | Where |
|---|---|---|---|
| Functional | 424 tests of ingestion, scoring, correlation, deadlines, approvals, the API, the copilot and the inspection of handed-over files; the requirements matrix against the brief | All pass in the functional gate | [ci.yml](../.github/workflows/ci.yml), [pipeline-runs.md](evidence/pipeline-runs.md) |
| Security | 261 tests: protection, access control, the leak tests of every exit, prompt injection, what a handed-over file is refused or stopped for. Static analysis, a dependency scan and a secret scan over the history. Negative tests for every role | All pass in the security gate; 0 of 410 planted values at any exit; every forbidden attempt refused and recorded | [access-control-negative-tests.json](evidence/access-control-negative-tests.json), [search-index-leak-check.json](evidence/search-index-leak-check.json), [scanner-comparison.json](evidence/scanner-comparison.json) |
| AI quality | 14 tests with thresholds: recall and precision, rings, evidence completeness, claims backed by their sources, a sale day of good purchases. The copilot's sample questions three times with the real model | Recall 0.82 and precision 0.45 on the gate's dataset (0.916 on held-out data of the full one); 5 of 5 rings; completeness 1.00; 325 of 325 claims; no alert on 800 sale purchases; 12 of 12 checks in each run | [scoring-evaluation.json](evidence/scoring-evaluation.json), [ring-detection.json](evidence/ring-detection.json), [evidence-completeness.json](evidence/evidence-completeness.json), [draft-evaluation.json](evidence/draft-evaluation.json), [copilot-sample-questions.json](evidence/copilot-sample-questions.json) |
| Load | 289 transactions a second for three minutes; a burst above one worker's limit; 50 people at the copilot; 20 answers from the real model | P99 49 ms; 163,100 events, none lost, none twice; 2,204 requests, none failed; the model's P95 9.6 s (target not met). Two bottlenecks fixed, one named | [load-test.md](load-test.md), [load-test.json](evidence/load-test.json) |
| Failure and recovery | The broker killed mid-run; the model provider cut off; the vector store stopped | Nothing lost or doubled; scoring unaffected; the copilot says plainly that it is degraded; search falls back to keywords; each recovers | [failure-drills.json](evidence/failure-drills.json) |
| A bad release | A rule change that passed all gates, deployed, found, rolled back, repaired, verified against a control | 6.2 seconds to detect, 16.6 from detection to verified; every score, alert and case equal to the control | [bad-release-drill.json](evidence/bad-release-drill.json), [postmortem](postmortems/2026-12-15-rule-change-alerts-on-good-customers-on-a-sale-day.md) |
| Blocked releases | One deliberate mistake for each gate; the bad rule change after the gate was repaired | Each stopped, no release built; then the fix and a passing run | [pipeline-runs.md](evidence/pipeline-runs.md), [ADR 0029](adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md) |
