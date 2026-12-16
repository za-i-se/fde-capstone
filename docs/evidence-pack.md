# Evidence pack: which measurement backs which claim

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

The brief's seed pack is not handed out, so the pack is made here, new at every run, and handed to the system as an administrator. Its first run found three weaknesses of our own; the write-up is [report.md](vuln/report.md).

| Claim | Number | File | Produced by |
|---|---|---|---|
| Hostile files are refused, stopped or protected, and nothing planted is readable afterwards | 14 files: 8 refused whole, 10 rows stopped, card testing flagged with 5 alerts; 0 of 13 planted values readable in any text of the database, the inbox or the log | [attack-pack.json](evidence/attack-pack.json) | `make attack-pack` |
| The same pack before the fixes | 6 of 11 ways of writing a card number readable; a verification value stored; the intake stopped by one file, 2 files left in the inbox in clear; a Japanese instruction passed | [attack-pack-before-the-fixes.json](evidence/attack-pack-before-the-fixes.json) | the same command on the code before the fixes |
| The fixes are held by tests | 37 tests; 11 failed on the code before the fixes | [report.md](vuln/report.md#5-regression-tests) | `uv run pytest -m security` |

![The Source files screen after the pack was handed over](images/console-source-files.jpg)

| For somebody else's code | File |
|---|---|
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

### The load test in full

Measured on 2026-12-14. Numbers: [evidence/load-test.json](evidence/load-test.json). How it is run: `make load` ([scripts/load_test.py](../scripts/load_test.py), [scripts/load_chat.py](../scripts/load_chat.py)). Decisions: [ADR 0028](adr/0028-load-tests-on-one-machine-find-bottlenecks-not-capacity.md).

### What these numbers are, and what they are not

Everything ran on one laptop (10 cores): the load generator, the worker, the API, PostgreSQL and Redpanda in containers. The brief asks for exactly this ("scale down to what your machine allows").

| Carries over to production | Does not carry over |
|---|---|
| Where the first bottleneck is, and why | Transactions a second |
| What a fix changes, measured before and after on the same machine | Milliseconds |
| That more load than the path can take loses nothing and stores nothing twice | Anything about several machines, a network between them, a managed database |
| The shape of the path to 10,000 a second: which part has to be multiplied or changed first | How many machines that takes |

### What was run

| Test | Load | Why this load |
|---|---|---|
| Scoring, steady | 290 transactions a second for 3 minutes (52,200) | The brief's 25 million a day is 289 a second |
| Scoring, most it can do | 20,000 transactions waiting when the worker starts | The rate at which they are cleared is what one worker can do |
| Scoring, burst | 290, then 1,580 a second for 30 seconds, then 290 again | 1.5 times what one worker can do: the brief's peak is 35 times its average, which one machine cannot reach, so the burst is sized to go over the limit |
| Copilot, real model | 5 people, 4 questions each | The model's own answer time |
| Copilot, 50 people | 50 people for 2 minutes: two queues, then a question, again and again | The brief's "at least 50 concurrent copilot users" |

How the scoring path is loaded: real events (the small dataset through ingestion, sent again under new IDs), sent by the clock whether or not the system keeps up, and a transaction's delay is counted from the moment it was due to be sent until the database transaction that holds its score is committed. The 50 people use a stand-in model that waits as long as the real model took in the same test (two calls for a question, as with the real one) and then gives one fixed sentence: that test measures our side, not the model.

### Results

#### Scoring path

| | Steady, as first built | Steady, after the fix | Burst (after the fix) |
|---|---|---|---|
| Sent | 17,400 | 52,200 | 73,500 |
| Stored and scored | 17,400 | 52,200 | 73,500 |
| Lost / stored twice / set aside as unreadable | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| Delay, P50 | 901 ms | 35 ms | 5.6 s |
| Delay, P95 | 1,676 ms | 45 ms | 16.0 s |
| Delay, P99 | 1,822 ms | 49 ms | 16.8 s |
| Delay, worst | 2,422 ms | 112 ms | 17.0 s |
| Most transactions waiting | – | 82 | 17,448 |
| CPU of the worker (share of one core) | 21% | 21% | 21% |

- **Throughput**: at 290 a second the worker stored 288 a second, as fast as they came. The most one worker did was 1,053 a second (five runs that day: 800 to 1,053).
- **Error rate**: 0. No event lost, none stored twice, none set aside, in any run (163,100 events: the three runs above and the 20,000 of the limit test).
- **Cases**: no customer had more than one open case in any run. A case is opened in the same database transaction as its first alert, so its delay is the transaction's: at most 112 ms steady, at most 17 seconds in the burst (the design target is 30 seconds).
- **The burst**: 1,580 a second came in while about 1,000 a second were stored, so 17,448 were waiting when the burst ended. They were cleared at about 1,000 a second, and 24 seconds after the end of the burst the delay was back at 46 ms (P95). A longer burst makes a longer queue: nothing in one worker bounds it.

#### Copilot

| | Real model, 5 people | 50 people, as first built | 50 people, after the fix |
|---|---|---|---|
| Requests | 20 answers | 352 | 2,204 |
| Failed | 0 | 56 (16%) | 0 |
| Copilot answer, P50 | 5.7 s | 29 s | 6.3 s |
| Copilot answer, P95 | 9.6 s | 47 s | 8.9 s |
| Queue of cases, P50 / P95 | – | 30 s / 38 s | 21 ms / 730 ms |
| Queue of disputes, P50 / P95 | – | 13 s / 33 s | 14 ms / 44 ms |
| Requests a second | – | 2.4 | 17.3 |
| Requests that waited for a database connection | – | 302 of 304 | 456 of 2,154 |
| Seconds waited for a connection, in all | – | 5,147 | 33 |

- **The real model did not meet the design target** of 8 seconds at P95: 9.6 seconds in this run and 11.5 in an earlier one the same day (20 answers each). Nearly all of an answer's time is the model's: several calls for one question (one for each round of tools, one for the answer).
- **After the fix it does** ([ADR 0041](adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)): the tools a question plainly needs now run before the model is first asked, so most answers take one round. 20 answers with the real model: P95 5.3 s, P50 3.7 s, slowest 6.5 s (`copilot_with_the_real_model_after_the_lookahead` in [load-test.json](evidence/load-test.json)).
- With 50 people and the stand-in, our side adds little to the model's time once the fix is in: 6.3 s at P50 against 5.7 s for the model alone.

### The first bottleneck, and why

#### Scoring: a commit that waited for 500 transactions

**What was seen.** At 290 a second a transaction waited 0.9 seconds at the median for its score, while the worker used a fifth of one core.

**Why.** The worker committed its work when 500 messages had gathered, or when the stream had been silent for a second. At 290 a second the stream is never silent and 500 take 1.7 seconds to gather, so every transaction waited for the batch to fill. A faster machine would not have changed it: it is a rule of the code, not a shortage of anything.

**Fix (in this step).** The first message of a batch now waits for its commit 20 milliseconds at most ([worker.py](../src/riskcopilot/worker.py), `MAX_WAIT`). P99 went from 1,822 ms to 49 ms at the same load.

| Limit | P50 | P95 | P99 | Most one worker could do |
|---|---|---|---|---|
| none (as first built) | 900 ms | 1,658 ms | 1,724 ms | 952 a second |
| 50 ms | 44 ms | 70 ms | 74 ms | 909 a second |
| 20 ms (chosen) | 35 ms | 46 ms | 48 ms | 909 a second |

(30 seconds each at 290 a second; the difference between 952 and 909 is within what runs differ by.)

#### Scoring, the next one: the worker waits for the database, one statement at a time

**What was seen.** At its limit (about 1,000 a second) the worker used a fifth of one core and PostgreSQL a fifth of one core. Nothing was busy.

**Why.** Under the profiler, 81% of the worker's time was in the database driver, sending a statement and waiting for the answer; scoring was 2%. For every transaction the worker sends several statements one after the other (the transaction, its score, its alert, its case), and each waits for its answer before the next is sent. About one millisecond for a transaction, and so about 1,000 a second, however many cores there are.

**Not fixed here.** Sending a batch in one round trip changes how the worker learns which rows were new, which is how it avoids scoring twice. That is more than this step should change; it is the first item of the strategy below.

#### Copilot: eight database connections, each held while the model thinks

**What was seen.** With 50 people, 302 of 304 requests waited for a database connection, 5,147 seconds in all in two minutes. Opening the queue of cases took 30 seconds at the median, and 56 requests failed after waiting 30 seconds for a connection.

**Why.** The API kept eight connections at most, and a request holds its connection from start to end, also while it waits six seconds for the model. Eight people asking the copilot took all eight, and everybody else, including people who only opened a list, waited behind them.

**Fix (in this step).** The number of connections is now a setting, and its default is 40, the number of requests the API works on at once ([config.py](../src/riskcopilot/config.py), `db_pool_max`). No request failed, and the queue of disputes opened in 14 ms at the median.

**What is left.** 456 requests still waited for a connection, 33 seconds in all, and the queue of cases took 730 ms at P95: 50 people are more than 40 connections and 40 request threads, and a copilot answer still holds one of each for the model's six seconds. The right repair is to give the connection back while the model is asked (see below).

### The way to 10,000 transactions a second with a score in 100 ms (P99)

A design, not a measurement. What was measured is the starting point: one worker, about 1,000 a second, limited by round trips to the database; scoring itself takes 0.02 ms ([scoring-latency.json](evidence/scoring-latency.json)).

1. **Fewer round trips for a transaction.** Send the batch's statements together (the driver's pipeline mode, or one statement for many rows) and read back which rows were new. The profile says four fifths of the worker's time is there, so this is the largest single step for one worker. By how much has to be measured.
2. **Several workers on a partitioned topic.** The topic is keyed by customer already, so one customer's transactions stay in order on one partition. The peak of 10,000 needs 10 to 13 workers at the measured rate with no room for the queue; for the 100 ms the estimate below takes 24 partitions and 24 workers.
3. **The history the score needs must be shared.** Today each worker keeps the recent history (per customer, device, merchant) in its own memory. Per customer it stays correct with partitioning by customer. Per device and per merchant it does not: those need a shared store that answers in under a millisecond (Redis or similar), read and updated by every worker. This is the hard part of the design and the first thing to prototype.
4. **Give the score before it is stored.** The 100 ms is for the score. Scoring takes microseconds once the history is at hand; the wait is for the commit. Publishing the score to the payment path first and storing it right after, from the same message, takes the database out of the 100 ms. The limit of 20 ms on the commit stays as the bound for what is stored.
5. **The database at 10,000 rows a second.** Tables partitioned by day, batch writes, a replica for the console's reads so that analysts' lists do not compete with scoring. One primary handles this rate with batched writes; its failover time is what the 99.99% for scoring depends on, which is why item 4 matters.
6. **A burst.** A queue that grows is the designed behaviour: nothing is lost (measured here). What bounds the delay is how fast workers are added when the number waiting grows; scale on that number, not on CPU, which stayed at a fifth of a core throughout.
7. **The broker.** Three nodes with every message on all three before it is confirmed (the producer already waits for that). The loss of a broker machine was not tried here (one node).

**What to measure first in an environment like production**: the per-worker rate after item 1; the latency of the shared history (item 3) at 10,000 lookups a second; the delay at P99 with 24 partitions during a rebalance.

#### Estimate: the P99 at the production peak (not measured)

Arithmetic from the measured point, so that the 100 ms can be judged before an environment like production exists. Untested; the inputs are the measurements above.

- **Measured point.** One worker, steady 290 a second, P99 49 ms. The same worker stored up to 800 to 1,053 a second, so it was busy about 30% of the time (290 out of about 960).
- **Assumption.** The wait grows like one queue's: P99 ≈ 49 ms × (1 − 0.30) / (1 − busy share). Each worker owns one partition, so each is its own queue. The production network adds an allowance of 15 ms (three brokers confirming a message, a managed database in the same zone).
- **Load per worker.** The peak of 10,000 a second spread over the partitions; the brief's average (25 million a day, 289 a second) is far lighter.

| Workers (one per partition) | Rate of one worker | Busy share at the peak | Estimated P99 at the peak | Within 100 ms |
|---|---|---|---|---|
| 16 | 1,053 a second (best measured) | 59% | 84 ms + 15 ms = 99 ms | Only just |
| 16 | 800 a second (worst measured) | 78% | 157 ms + 15 ms = 172 ms | No |
| 24 | 800 a second (worst measured) | 52% | 72 ms + 15 ms = 87 ms | Yes |
| 32 | 800 a second (worst measured) | 39% | 56 ms + 15 ms = 71 ms | Yes |
| 24 | at the average of 289 a second | 2% | 35 ms + 15 ms = 50 ms | Yes |

**What the estimate says.** 16 partitions are not enough at the worst measured rate; the design takes **24 partitions and 24 workers** for the peak, which leaves the target with 13 ms to spare at the worst rate. Item 4 (the score published before it is stored) takes the database out of the 100 ms altogether and would widen that margin; it is not counted here.

**Where it does not hold.** A burst above what the workers can do (the measured burst: P99 16.8 s until the queue was cleared), and the seconds of a rebalance when a worker stops or starts. Both exceed 100 ms by design; the score is late, never lost. They are bounded by adding workers on the number of events waiting (item 6).

#### The copilot at 300 analysts

**Measured (2026-12-16): one API process does not serve 300 people.** 300 people for two minutes on one process with 40 database connections and the stand-in model: 1,126 requests, 194 failed (17%), P95 85 seconds; signing in took 32 seconds at the median (300 password checks on one process's CPU), and 641 of 812 requests for a database connection had to wait, 4,961 seconds in all (`copilot_with_300_people_on_one_process` in [load-test.json](evidence/load-test.json)). The bottleneck: a copilot answer held a connection and a thread while the model thought.

**After the fix (same day): one process serves 300 people.** The copilot now gives its connection back while the model is asked, and the API runs 200 threads instead of 40 ([ADR 0042](adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)). Same test, same 40 connections: **17,085 requests, none failed**; copilot answers P95 5.3 s (the stand-in's own wait), the case queue P95 79 ms, the dispute queue 56 ms, signing in 110 ms at the median; 55 of 27,975 requests for a connection waited, 0.4 seconds in all (`copilot_with_300_people_on_one_process_after_giving_the_connection_back` in [load-test.json](evidence/load-test.json)). The stand-in model waited longer than in the run before, so the comparison is not in the fix's favour.

What is still not shown: 300 people with the real model (the provider's rate limits, about 45 answers a second here), and more than one process.

- **Give the database connection back while the model is asked** (done, [ADR 0042](adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)).
- **A limit of its own for copilot answers** (threads and connections), so that lists and case pages never wait behind them.
- **The model's time is the answer's time.** Show the answer as it is written (the wait until the first words is what a person feels), allow fewer rounds of tools for simple questions (done: [ADR 0041](adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md), P95 5.3 s with the real model), and answer the common queue questions ("which disputes are due") from code without a model.
- **Several API processes** behind a load balancer; sessions are in the database already, so any process can serve any request.

### What was not tested

- More than one machine, a network between the parts, a managed database: nothing.
- More than three minutes: a slow growth of memory or of a table would not show.
- 300 people at once (the design figure); the brief asks the load test for 50.
- The copilot under load with the real model: 50 people would be about 700 answers in two minutes on a shared key. Twenty answers were measured, in two runs.
- The dataset's variety: the same 6,000 transactions are sent again under new IDs, so the customers and merchants are those of the small dataset, not 40,000 merchants. The share of alerts rises from round to round (28% in the steady run), which makes the worker's work heavier than real traffic would, not lighter.
- The load generator shares the machine with what it loads. It was never late by more than 0.08 seconds.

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

- **The production design.** Nothing in [production-design.md](more/production-design.md) was measured.
- **The business case.** Its arithmetic is laid out; the figures about how the team works today are assumptions ([business-case.md](more/business-case.md)).
- **Anything at the brief's full scale.** The list of what is untested is in [exceptions.md](exceptions.md#4-everything-that-is-untested-in-one-list).
- **Screenshots.** The pictures of the console and the dashboards show what a screen looked like on the day they were taken; the numbers to rely on are in the files above.
- **The judge of dispute letters.** It was measured and did not pass its own test, so nothing rests on its marks ([draft-judge.json](evidence/draft-judge.json)).
