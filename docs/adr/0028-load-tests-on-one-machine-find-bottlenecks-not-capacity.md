# ADR 0028: Load tests on one machine look for the first bottleneck, not for capacity; the scoring path is loaded by the clock with a script of our own, the API with Locust; two bottlenecks found are fixed

- Status: Accepted (2026-12-14). Extends ADR 0010 and ADR 0018.
- Requirements: LOAD-01 to LOAD-06, NFR-01 to NFR-05, RES-03

## Context

The brief asks for a load test of the scoring path at a sustained rate and in a burst ("scale down to what your machine allows"), at least 50 concurrent copilot users, a report of throughput, P50, P95 and error rate, the first bottleneck with its reason, and a strategy for 10,000 transactions a second with a score in 100 ms at P99.

Everything here runs on one laptop: the generator, the worker, the API, the database and the broker. The transactions a second and the milliseconds measured this way say nothing about production. So the question the test is built to answer is a different one: where does the path give way first, why, does a fix help, and does it stay correct when it is given more than it can take.

## Options considered

**For the API**, two tools were run on the same scenario (10 people, 30 seconds, login and four lists), once each:

| | Locust 2.48.0 | k6 v2.4.0 |
|---|---|---|
| Requests, failed | 1,611, none | 1,742, none |
| Median, P95, P99 | 37, 180, 270 ms | 33, 140, 232 ms |
| CPU and memory of the generator | 2.6 s, 76 MB | 0.8 s, 48 MB |
| Scenario written in | Python | JavaScript |
| Numbers for each kind of request, and for each second | from the start | after configuration |
| First run | worked | 98% failed: cookies are cleared after every iteration unless told otherwise |
| Licence, how it comes | MIT; 38 packages with `uvx` | AGPL-3.0; one file of 65 MB |

**For the scoring path**, which is not HTTP: a tool with a Kafka plug-in, or a script of our own on the project's own producer.

**For the delay of a transaction**: the `scored_at` column, counting stored rows from outside, or a report from the worker at each commit.

## Decision

- **Locust for the API**, run with `uvx locust@2.48.0` and not added to the project's dependencies. k6 is lighter and a little faster, which does not matter at 50 people. Locust's scenario is Python like the rest, it gives the numbers per kind of request and per second without configuration, and it is the tool of the training.
- **A script of our own for the scoring path** ([load_test.py](../../scripts/load_test.py)). It sends real events (the small dataset through ingestion, again under new IDs, each round later in time) with the project's own producer.
- **Events are sent by the clock.** Event n has its due time whether or not the system has kept up, and the delay is counted from the due time. A generator that waits for the system slows down with it and reports better delays than a customer would see.
- **The delay ends at the commit**, reported by the worker through a new optional argument (`on_commit`), in a process of its own. `scored_at` is the time the database transaction began, so it leaves out exactly the wait that turned out to be the problem.
- **The 50 people get a stand-in model that waits as long as the real one took** in the same test (20 answers by 5 people), two calls for a question. With it the test measures our side of the path; the real model's time is reported next to it.
- **Throwaway database and topic for every run**, load users that exist only there with a password generated for the run, and no start with less than 3 GB of free disk.
- **Two bottlenecks found are fixed in this step**, each a small change with numbers before and after:
  - the worker commits after 20 ms at most (`MAX_WAIT`) instead of waiting for 500 messages: P99 at 290 a second from 1,822 ms to 49 ms;
  - the API's database connections are a setting with a default of 40 (`db_pool_max`) instead of a fixed 8: with 50 people, failed requests from 56 of 352 to none of 2,204.
- **One bottleneck found is not fixed**: the worker waits for the database one statement at a time (81% of its time), which limits one worker to about 1,000 a second. It is the first item of the strategy in [evidence-pack.md](../evidence-pack.md).

## Checked (2026-12-14)

- The whole series, `make load`: [load-test.json](../evidence/load-test.json), read in [evidence-pack.md](../evidence-pack.md). No event lost and none stored twice in any run (163,100 events), the burst above the worker's limit included; no customer with more than one open case.
- Tests: on a slow stream the worker commits in several steps with the limit and in one without; `on_commit` gets every message once and only when another connection can read its row; due times follow the rate of each phase; events sent again have new IDs, later dates and their key; the stand-in asks for a tool and then answers; the pool takes its size from the settings ([test_transactions.py](../../tests/ingestion/test_transactions.py), [test_load_test.py](../../tests/test_load_test.py)).
- The tests that count commits by messages (a crash between the two commits, a restart in the middle) now switch the time limit off: what they prove is unchanged.

## Trade-offs

- **The numbers are this laptop's.** The report says which findings carry over and which do not.
- **A commit every 20 ms is up to 50 commits a second** instead of one every 1.7 seconds. On this machine the most one worker could do did not change measurably (909 against 952 a second in single runs, 1,053 in the final run with the limit).
- **Forty connections for one API process** is more than most of a small database's allowance if several processes run. The repair that removes the need (give the connection back while the model is asked) is in the strategy, not in the code.
- **The stand-in's answer is one fixed sentence.** The check of statements against tool results has almost nothing to do, so the 50-people numbers leave out that work (it is measured in milliseconds elsewhere).
- **The real model was asked 20 questions per run**, twice. P95 was 9.6 and 11.5 seconds: above the 8 seconds of the design target, and too few answers for a stable P95.
- **The limit test was repeated five times in a day and gave 800 to 1,053 a second.** The burst is sized from the limit measured in the same series.

## Where in the code

- [scripts/load_test.py](../../scripts/load_test.py): `Replay`, `due_times`, `send`, `run_worker`, `scoring_run`, `SlowModel`, `chat_run`, `real_run`
- [scripts/load_chat.py](../../scripts/load_chat.py): the Locust scenario
- [src/riskcopilot/worker.py](../../src/riskcopilot/worker.py): `MAX_WAIT`, `max_wait`, `on_commit`
- [src/riskcopilot/config.py](../../src/riskcopilot/config.py): `db_pool_max`; [src/riskcopilot/api/services.py](../../src/riskcopilot/api/services.py): `pool`
- [tests/ingestion/test_transactions.py](../../tests/ingestion/test_transactions.py), [tests/test_load_test.py](../../tests/test_load_test.py)
- [Makefile](../../Makefile): `load`
