# Evidence pack: which measurement backs which claim

[日本語版](evidence-pack.ja.md)

Every claim made in these documents rests on a file in [docs/evidence/](evidence/) that a command wrote. This page is the index: the claim, the number, the file, and the command that produces it again. Nothing in the files was typed in by hand, except the two walk-throughs that say so.

The six parts the brief asks for are sections 1 to 6. The pipeline's runs are links to a private repository; what each run showed is written out in [pipeline-runs.md](evidence/pipeline-runs.md) so that it can be read without access.

## 1. Test reports

| Claim | Number | File | Produced by |
|---|---|---|---|
| Every test passes, gate by gate | By gate and by test file, with the commit | [test-report.md](evidence/test-report.md) | `make test-report` |
| The fraud model reaches the brief's recall at the agreed number of alerts | Recall 0.916, precision 0.705 on the last 20% by time, never trained on | [scoring-evaluation.json](evidence/scoring-evaluation.json) | `make train` |
| One score is computed in microseconds | P50 0.019 ms, P99 0.034 ms | [scoring-latency.json](evidence/scoring-latency.json) | `uv run python -m riskcopilot.scoring.rescore --report ...` |
| The planted rings are found and none is invented | 5 of 5; coverage 1.00; 0 false | [ring-detection.json](evidence/ring-detection.json) | `make evaluate-rings` |
| Evidence is judged complete or not as labelled | 3,000 of 3,000 disputes | [evidence-completeness.json](evidence/evidence-completeness.json) | `uv run python -m training.evidence_completeness` |
| Every claim in a drafted letter is in the source it cites | 325 of 325 claims in 67 letters; 27 disputes with missing evidence get no letter | [draft-evaluation.json](evidence/draft-evaluation.json), two letters: [CB-77812](evidence/draft-example-CB-77812.txt), [CB-13783](evidence/draft-example-CB-13783.txt) | `uv run python -m training.draft_evaluation` |
| The copilot answers the brief's sample questions | 12 of 12 checks in each of three runs with the real model | [copilot-sample-questions.json](evidence/copilot-sample-questions.json) | `uv run python -m training.copilot_evaluation` |
| A second model as a judge of letters is tested before it is believed | It gave the original the higher mark than a copy made worse on purpose in 100%, 97%, 90% and 89% of the pairs of four kinds; the rule asks 90% in each: not yet usable | [draft-judge.json](evidence/draft-judge.json) | `uv run python -m training.draft_judge` |
| Search finds the right policy | In the first three hits for 0.98 of 41 questions | [retrieval-quality.json](evidence/retrieval-quality.json), how the ranking was chosen: [retrieval-comparison.json](evidence/retrieval-comparison.json) | `make evaluate-search` |
| The refund question is answered by counting | Both planted merchants found with the right cause; none of 498 ordinary ones flagged | [merchant-monitoring.json](evidence/merchant-monitoring.json) | `uv run python -m training.merchant_monitoring` |
| Evidence files are read and protected | 0 of 970 planted values left, in PDF text and in OCR text | [evidence-ingestion-check.json](evidence/evidence-ingestion-check.json) | `uv run python scripts/check_evidence_ingestion.py` |
| Traces carry no sensitive value | 0 in 4,307 spans; what tracing costs the worker | [tracing.json](evidence/tracing.json) | `uv run python -m scripts.tracing_evidence` |

## 2. Pipeline runs, the blocked ones included

| Claim | What happened | File |
|---|---|---|
| Each gate stops a release | One deliberate mistake for each gate: stopped, no release built, then the fix and a passing run | [pipeline-runs.md](evidence/pipeline-runs.md) |
| The scanners were chosen by running them | Nine candidates on planted cases and on the repository | [scanner-comparison.json](evidence/scanner-comparison.json) |
| A rule change passed every gate and was built as a release, and after the gate was repaired the same change is stopped | Run 49445496469 passed; run 49449578168 stopped at the quality gate with "400 of 800 alerted" | [ADR 0029](adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md) |
| A change of documents runs the document checks only | 12 seconds against 28 minutes | [ADR 0027](adr/0027-the-pipeline-runs-what-a-change-needs-measured-from-the-last-release.md) |

## 3. Vulnerability remediation write-up

The brief's seed pack is not handed out, so the pack is made here, new at every run, and handed to the system as an administrator. Its first run found three weaknesses of our own; the write-up is [report.md](vuln/report.md) ([日本語](vuln/report.ja.md)).

| Claim | Number | File | Produced by |
|---|---|---|---|
| Hostile files are refused, stopped or protected, and nothing planted is readable afterwards | 14 files: 8 refused whole, 10 rows stopped, card testing flagged with 5 alerts; 0 of 13 planted values readable in any text of the database, the inbox or the log | [attack-pack.json](evidence/attack-pack.json) | `make attack-pack` |
| The same pack before the fixes | 6 of 11 ways of writing a card number readable; a verification value stored; the intake stopped by one file, 2 files left in the inbox in clear; a Japanese instruction passed | [attack-pack-before-the-fixes.json](evidence/attack-pack-before-the-fixes.json) | the same command on the code before the fixes |
| The fixes are held by tests | 37 tests; 11 failed on the code before the fixes | [report.md](vuln/report.md#5-regression-tests) | `uv run pytest -m security` |

![The Source files screen after the pack was handed over](images/console-source-files.jpg)

| For somebody else's code | File |
|---|---|
| The steps for the day, by the minute, with the severity scale and the wording for card data | [vuln/playbook.ja.md](vuln/playbook.ja.md) (Japanese) |
| The report to fill in: finding, severity, cardholder data affected, root cause, fix, regression test, independent verification | [vuln/report-template.md](vuln/report-template.md) |
| A scan that reads somebody else's code without running it | `make seed-scan F=<folder>` ([seed_scan.py](../scripts/seed_scan.py)) |

## 4. Negative test results

| Claim | Number | File | Produced by |
|---|---|---|---|
| What a role must not do is refused and recorded | A full card number, another merchant's records, restricted notes, a revoked role, an unmask without entitlement: each refused, each with its audit rows | [access-control-negative-tests.json](evidence/access-control-negative-tests.json) | `uv run python scripts/access_negative_tests.py` |
| The approval workflow cannot be got around | 14 attempts that have to fail, each refused and recorded; nothing executed twice | [privileged-actions.json](evidence/privileged-actions.json) | `uv run python scripts/privileged_actions_evidence.py` |
| No planted value reaches the search index, the vectors or a prompt | 0 of 410 in 28,554 chunks, every text given to the embedding model, every point of the vector store, 67 prompts and answers | [search-index-leak-check.json](evidence/search-index-leak-check.json), [draft-evaluation.json](evidence/draft-evaluation.json) | `uv run python scripts/check_search_index_leaks.py` |
| Free text is protected | By kind of value and by step of the protection; no planted name left (0 of 10,000 in complaints, 0 of 188 in evidence) | [text-protection-leak-rate.json](evidence/text-protection-leak-rate.json) | `uv run python scripts/measure_text_protection.py` |
| The console shows each role its own screens only | A walk-through in a browser, written down by hand | [console-browser-check.md](evidence/console-browser-check.md) | By hand |

## 5. Load and failure test results

Read in full in [load-test.md](load-test.md).

| Claim | Number | File | Produced by |
|---|---|---|---|
| The brief's average rate is held, and the delay of a score is under 100 ms | 289 a second for three minutes: P50 35, P95 45, P99 49 ms; 52,200 sent, stored and scored | [load-test.json](evidence/load-test.json) | `make load` |
| More load than one worker can take loses nothing | 1,580 a second for 30 seconds: 17,448 waiting at the end, cleared in 24 seconds; 0 of 73,500 lost or stored twice | the same | |
| 50 people at once | 2,204 requests, none failed; an answer in 6.3 seconds at the median | the same | |
| 300 people at once on one API process | 17,085 requests, none failed, with a stand-in model; queues P95 under 80 ms, answers P95 5.3 seconds. Before the copilot gave its database connection back while the model thinks: 194 of 1,126 failed | the same, [ADR 0042](adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md) | `uv run python -m scripts.load_test --only chat --people 300` |
| The real model's answer time | P95 5.3 seconds (target 8: met; 9.6 before the lookahead) | the same | |
| The broker killed, the provider cut off, the vector store stopped | Nothing lost or doubled; scoring at 1.02 times its usual rate; a plain degraded answer in 0.02 seconds; keyword search in 0.08 seconds; each recovered | [failure-drills.json](evidence/failure-drills.json) | `make drills` |

![Delay of a score before and after the fix](images/chart-scoring-delay.svg)

![Events waiting during the burst](images/chart-burst-waiting.svg)

![The copilot with 50 people, with 8 and with 40 database connections](images/chart-copilot-50-people.svg)

![The copilot with 300 people, with the connection held and given back while the model thinks](images/chart-copilot-300-people.svg)

The charts are drawn from the file's numbers by `make charts`.

## 6. The recovery drill record

| Claim | Number | File | Produced by |
|---|---|---|---|
| A bad release is found, rolled back and repaired within the limit | Found 6.2 seconds after the deployment; the previous release scoring again 0.4 seconds later; 312 transactions computed again; 16.6 seconds from detection to verified (limit 15 minutes) | [bad-release-drill.json](evidence/bad-release-drill.json) | `make drill-release GOOD=a8fc0b0 BAD=786dc6f` |
| The recovery is complete | 8,000 scores, 1,380 alerts, 700 cases and 5 rings equal to a database in which the bad release never ran; 587 alerts on fraud before and after | the same | |
| What it taught | Seven actions, two done | [postmortem](postmortems/2026-12-15-rule-change-alerts-on-good-customers-on-a-sale-day.md) | |

## 7. Monitoring

Decisions: [ADR 0032](adr/0032-monitoring-numbers-come-from-two-places-and-a-dashboard-reads-through-views.md) and [ADR 0033](adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md).

| Claim | Number | File | Produced by |
|---|---|---|---|
| The false positive rate is counted from the outcome a case is closed with | 14.9%: 654 of the 4,381 alerts of 1,500 closed cases | [simulated-outcomes.json](evidence/simulated-outcomes.json) | `make simulate-outcomes` |
| The role Grafana reads with sees the views and nothing else | 20 views; every table, the vault, the privileged functions and every write refused | [test_metrics.py](../tests/monitoring/test_metrics.py) | `uv run pytest tests/monitoring` |
| No view and no label holds a token, an identifier or a personal value | Every row of every view read as that role; what Prometheus reads after requests that carried IDs | the same | |
| Every panel and every alert rule asks for something that exists | 40 panels, 4 rules; each SQL query run as the role Grafana reads with | the same | |
| The console and the Grafana dashboard give the same numbers | The console's alert count and win rate equal the dashboard's own queries for the same days; 12,515 alerts and 14.9% over 90 days on both | [test_metrics.py](../tests/monitoring/test_metrics.py), [ADR 0034](adr/0034-risk-numbers-are-shown-in-the-console-and-grafana-is-for-running-the-service.md) | `uv run pytest tests/monitoring` |
| The model is watched while it runs | Precision 94.9% and 90.3% in the two newest judged weeks, recall 81.5% on 314 frauds a chargeback confirmed, stability index of the scores 0.15 at most: not degraded | [model-drift.json](evidence/model-drift.json), [ADR 0035](adr/0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md) | `make drift` |
| Other people can open the system, and it is the release the pipeline tested | Five releases in a row deployed by the pipeline to staging on Azure; the deployed API names each; after a restart the stores restore themselves from a backup (the database in about ten seconds); the same numbers as on a laptop (12,515 alerts, 14.9% false positives) | [staging-deployment.json](evidence/staging-deployment.json), [ADR 0036](adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md) | the pipeline's `deploy` job; `ops/azure/provision.sh seed` |
| Counting costs nothing measurable | 290 events a second with counting: P50 34, P95 44, P99 45 ms (without: 35, 45, 49) | [scoring-delay-with-metrics.json](evidence/scoring-delay-with-metrics.json) | `uv run python -m scripts.load_test --only steady --seconds 90` |

![The console's Overview](images/console-overview.jpg)

![The Risk dashboard](images/dashboard-risk.jpg)

![The Operations dashboard](images/dashboard-operations.jpg)

The pictures are of the local system on 2026-12-16. The Operations picture was taken while a file of 3,205 transactions was handed in at once, so that its live panels show something.

## What is not evidence

- **The production design.** Nothing in [production-design.md](production-design.md) was measured.
- **The business case.** Its arithmetic is laid out; the figures about how the team works today are assumptions ([business-case.md](business-case.md)).
- **Anything at the brief's full scale.** The list of what is untested is in [exceptions.md](exceptions.md#4-everything-that-is-untested-in-one-list).
- **Screenshots.** The pictures of the console and the dashboards show what a screen looked like on the day they were taken; the numbers to rely on are in the files above.
- **The judge of dispute letters.** It was measured and did not pass its own test, so nothing rests on its marks ([draft-judge.json](evidence/draft-judge.json)).
