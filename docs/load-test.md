# Load test: results, the first bottleneck, and the way to 10,000 transactions a second

Measured on 2026-12-14. Numbers: [evidence/load-test.json](evidence/load-test.json). How it is run: `make load` ([scripts/load_test.py](../scripts/load_test.py), [scripts/load_chat.py](../scripts/load_chat.py)). Decisions: [ADR 0028](adr/0028-load-tests-on-one-machine-find-bottlenecks-not-capacity.md).

## What these numbers are, and what they are not

Everything ran on one laptop (10 cores): the load generator, the worker, the API, PostgreSQL and Redpanda in containers. The brief asks for exactly this ("scale down to what your machine allows").

| Carries over to production | Does not carry over |
|---|---|
| Where the first bottleneck is, and why | Transactions a second |
| What a fix changes, measured before and after on the same machine | Milliseconds |
| That more load than the path can take loses nothing and stores nothing twice | Anything about several machines, a network between them, a managed database |
| The shape of the path to 10,000 a second: which part has to be multiplied or changed first | How many machines that takes |

## What was run

| Test | Load | Why this load |
|---|---|---|
| Scoring, steady | 290 transactions a second for 3 minutes (52,200) | The brief's 25 million a day is 289 a second |
| Scoring, most it can do | 20,000 transactions waiting when the worker starts | The rate at which they are cleared is what one worker can do |
| Scoring, burst | 290, then 1,580 a second for 30 seconds, then 290 again | 1.5 times what one worker can do: the brief's peak is 35 times its average, which one machine cannot reach, so the burst is sized to go over the limit |
| Copilot, real model | 5 people, 4 questions each | The model's own answer time |
| Copilot, 50 people | 50 people for 2 minutes: two queues, then a question, again and again | The brief's "at least 50 concurrent copilot users" |

How the scoring path is loaded: real events (the small dataset through ingestion, sent again under new IDs), sent by the clock whether or not the system keeps up, and a transaction's delay is counted from the moment it was due to be sent until the database transaction that holds its score is committed. The 50 people use a stand-in model that waits as long as the real model took in the same test (two calls for a question, as with the real one) and then gives one fixed sentence: that test measures our side, not the model.

## Results

### Scoring path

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

### Copilot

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

## The first bottleneck, and why

### Scoring: a commit that waited for 500 transactions

**What was seen.** At 290 a second a transaction waited 0.9 seconds at the median for its score, while the worker used a fifth of one core.

**Why.** The worker committed its work when 500 messages had gathered, or when the stream had been silent for a second. At 290 a second the stream is never silent and 500 take 1.7 seconds to gather, so every transaction waited for the batch to fill. A faster machine would not have changed it: it is a rule of the code, not a shortage of anything.

**Fix (in this step).** The first message of a batch now waits for its commit 20 milliseconds at most ([worker.py](../src/riskcopilot/worker.py), `MAX_WAIT`). P99 went from 1,822 ms to 49 ms at the same load.

| Limit | P50 | P95 | P99 | Most one worker could do |
|---|---|---|---|---|
| none (as first built) | 900 ms | 1,658 ms | 1,724 ms | 952 a second |
| 50 ms | 44 ms | 70 ms | 74 ms | 909 a second |
| 20 ms (chosen) | 35 ms | 46 ms | 48 ms | 909 a second |

(30 seconds each at 290 a second; the difference between 952 and 909 is within what runs differ by.)

### Scoring, the next one: the worker waits for the database, one statement at a time

**What was seen.** At its limit (about 1,000 a second) the worker used a fifth of one core and PostgreSQL a fifth of one core. Nothing was busy.

**Why.** Under the profiler, 81% of the worker's time was in the database driver, sending a statement and waiting for the answer; scoring was 2%. For every transaction the worker sends several statements one after the other (the transaction, its score, its alert, its case), and each waits for its answer before the next is sent. About one millisecond for a transaction, and so about 1,000 a second, however many cores there are.

**Not fixed here.** Sending a batch in one round trip changes how the worker learns which rows were new, which is how it avoids scoring twice. That is more than this step should change; it is the first item of the strategy below.

### Copilot: eight database connections, each held while the model thinks

**What was seen.** With 50 people, 302 of 304 requests waited for a database connection, 5,147 seconds in all in two minutes. Opening the queue of cases took 30 seconds at the median, and 56 requests failed after waiting 30 seconds for a connection.

**Why.** The API kept eight connections at most, and a request holds its connection from start to end, also while it waits six seconds for the model. Eight people asking the copilot took all eight, and everybody else, including people who only opened a list, waited behind them.

**Fix (in this step).** The number of connections is now a setting, and its default is 40, the number of requests the API works on at once ([config.py](../src/riskcopilot/config.py), `db_pool_max`). No request failed, and the queue of disputes opened in 14 ms at the median.

**What is left.** 456 requests still waited for a connection, 33 seconds in all, and the queue of cases took 730 ms at P95: 50 people are more than 40 connections and 40 request threads, and a copilot answer still holds one of each for the model's six seconds. The right repair is to give the connection back while the model is asked (see below).

## The way to 10,000 transactions a second with a score in 100 ms (P99)

A design, not a measurement. What was measured is the starting point: one worker, about 1,000 a second, limited by round trips to the database; scoring itself takes 0.02 ms ([scoring-latency.json](evidence/scoring-latency.json)).

1. **Fewer round trips for a transaction.** Send the batch's statements together (the driver's pipeline mode, or one statement for many rows) and read back which rows were new. The profile says four fifths of the worker's time is there, so this is the largest single step for one worker. By how much has to be measured.
2. **Several workers on a partitioned topic.** The topic is keyed by customer already, so one customer's transactions stay in order on one partition. The peak of 10,000 needs 10 to 13 workers at the measured rate with no room for the queue; for the 100 ms the estimate below takes 24 partitions and 24 workers.
3. **The history the score needs must be shared.** Today each worker keeps the recent history (per customer, device, merchant) in its own memory. Per customer it stays correct with partitioning by customer. Per device and per merchant it does not: those need a shared store that answers in under a millisecond (Redis or similar), read and updated by every worker. This is the hard part of the design and the first thing to prototype.
4. **Give the score before it is stored.** The 100 ms is for the score. Scoring takes microseconds once the history is at hand; the wait is for the commit. Publishing the score to the payment path first and storing it right after, from the same message, takes the database out of the 100 ms. The limit of 20 ms on the commit stays as the bound for what is stored.
5. **The database at 10,000 rows a second.** Tables partitioned by day, batch writes, a replica for the console's reads so that analysts' lists do not compete with scoring. One primary handles this rate with batched writes; its failover time is what the 99.99% for scoring depends on, which is why item 4 matters.
6. **A burst.** A queue that grows is the designed behaviour: nothing is lost (measured here). What bounds the delay is how fast workers are added when the number waiting grows; scale on that number, not on CPU, which stayed at a fifth of a core throughout.
7. **The broker.** Three nodes with every message on all three before it is confirmed (the producer already waits for that). The loss of a broker machine was not tried here (one node).

**What to measure first in an environment like production**: the per-worker rate after item 1; the latency of the shared history (item 3) at 10,000 lookups a second; the delay at P99 with 24 partitions during a rebalance.

### Estimate: the P99 at the production peak (not measured)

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

### The copilot at 300 analysts

**Measured (2026-12-16): one API process does not serve 300 people.** 300 people for two minutes on one process with 40 database connections and the stand-in model: 1,126 requests, 194 failed (17%), P95 85 seconds; signing in took 32 seconds at the median (300 password checks on one process's CPU), and 641 of 812 requests for a database connection had to wait, 4,961 seconds in all (`copilot_with_300_people_on_one_process` in [load-test.json](evidence/load-test.json)). The bottleneck: a copilot answer held a connection and a thread while the model thought.

**After the fix (same day): one process serves 300 people.** The copilot now gives its connection back while the model is asked, and the API runs 200 threads instead of 40 ([ADR 0042](adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)). Same test, same 40 connections: **17,085 requests, none failed**; copilot answers P95 5.3 s (the stand-in's own wait), the case queue P95 79 ms, the dispute queue 56 ms, signing in 110 ms at the median; 55 of 27,975 requests for a connection waited, 0.4 seconds in all (`copilot_with_300_people_on_one_process_after_giving_the_connection_back` in [load-test.json](evidence/load-test.json)). The stand-in model waited longer than in the run before, so the comparison is not in the fix's favour.

What is still not shown: 300 people with the real model (the provider's rate limits, about 45 answers a second here), and more than one process.

- **Give the database connection back while the model is asked** (done, [ADR 0042](adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)).
- **A limit of its own for copilot answers** (threads and connections), so that lists and case pages never wait behind them.
- **The model's time is the answer's time.** Show the answer as it is written (the wait until the first words is what a person feels), allow fewer rounds of tools for simple questions (done: [ADR 0041](adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md), P95 5.3 s with the real model), and answer the common queue questions ("which disputes are due") from code without a model.
- **Several API processes** behind a load balancer; sessions are in the database already, so any process can serve any request.

## What was not tested

- More than one machine, a network between the parts, a managed database: nothing.
- More than three minutes: a slow growth of memory or of a table would not show.
- 300 people at once (the design figure); the brief asks the load test for 50.
- The copilot under load with the real model: 50 people would be about 700 answers in two minutes on a shared key. Twenty answers were measured, in two runs.
- The dataset's variety: the same 6,000 transactions are sent again under new IDs, so the customers and merchants are those of the small dataset, not 40,000 merchants. The share of alerts rises from round to round (28% in the steady run), which makes the worker's work heavier than real traffic would, not lighter.
- The load generator shares the machine with what it loads. It was never late by more than 0.08 seconds.
