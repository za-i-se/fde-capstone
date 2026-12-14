# ADR 0023: Failures are injected into the real services, outside the application; the gateway stops calling a model provider that keeps failing

- Status: Accepted (2026-12-14)
- Requirements: RES-00 to RES-07, MD-04, NFR-07, NFR-16, NFR-17

## Context

The brief asks to "inject the following failures and show the system degrades gracefully, loses no data and recovers": an outage or timeouts of the LLM provider ("rules and ML scoring continue at full speed; copilot returns a clear degraded-mode message; no transaction is delayed by the LLM"), an unavailable vector database ("fallback to keyword search; re-index on recovery"), and a backlog or crash of the event stream ("events replayed without loss or duplicate cases; scoring catches up with measured lag").

Each behaviour already had tests, most of them with a stand-in for the failing part (a model that raises, a search without an index, a broker in memory). A stand-in shows that the code handles the error it is given. It does not show what the real client library does when the real service goes away: how long it waits, how often it retries, what it delivers later.

Preparing the LLM drill showed something the tests had not asked about: with the provider not answering, every person who asks the copilot waits for the whole timeout, three attempts long, before getting the degraded answer.

## Options considered

**How a failure is made**: replace the part inside the application (a failing stand-in); or leave the application as it is and break the real service or the connection to it.

**How the LLM provider is made to fail**, given that it is not ours to stop: point the client at a dead address (changes the application's configuration, and cannot recover without building a new client); or put a proxy between the application and the provider that passes the encrypted connection on, leaves it without an answer, or closes it.

**What the copilot does when the provider keeps failing**: wait for the timeout on every call; a shorter timeout; or stop calling for a while after repeated failures (a circuit breaker).

## Decision

- **One script injects the three failures into the running local stack** ([failure_drills.py](../../scripts/failure_drills.py)) and writes what happened to [failure-drills.json](../evidence/failure-drills.json). Nothing inside the application is replaced.
  - **Stream**: the broker's process is killed (`SIGKILL`) while the worker is in the middle of the transactions, and started again; then the broker is stopped while ingestion publishes, and the file is published again. Before that, the worker is started on a backlog and its catching up is measured.
  - **LLM**: a proxy between the application and the provider tunnels the connection (HTTP `CONNECT`: it sees the provider's host name, never the request, the key or the answer). The drill tells it to leave connections without an answer (timeouts), then to close them (refused), then to pass them on again. Meanwhile the scoring worker runs in a process of its own, as in production, and its speed is measured before, during and after.
  - **Vector database**: its container is stopped under a search and started again. Two hundred points are then removed to stand for chunks that were written to PostgreSQL while it was away, and the repair is run.
- **The stream and scoring parts use throwaway databases and topics of their own.** The copilot and search parts use the development database as demo users.
- **A breaker in the LLM gateway** ([gateway.py](../../src/riskcopilot/llm/gateway.py), `Breaker`): after three failed calls in a row the provider is not called for 30 seconds, and every caller gets the degraded answer at once. After the pause one call is let through as a probe; if it is answered the breaker closes, if not the pause starts again. Only failures of the provider count; a refusal by the model or a text blocked by the leakage check does not. A refused call is recorded in `llm_calls` like any failure.

## Measured (2026-12-14)

**Event stream** (6,000 transactions of the small dataset)

| Drill | Result |
|---|---|
| Backlog: 6,000 waiting when the worker starts | first stored after 0.3 s, nothing waiting after 6.1 s (1,024 a second); waiting every two seconds: 6,000, 4,093, 1,944, 0 |
| Broker killed at 2,006 stored | did not answer for 8.4 s; the worker stored up to 2,500 (the batch it was in), waited in its offset commit, and went on by itself; everything stored 7.9 s after the broker answered |
| After the kill | 6,000 transactions, 6,000 scores, 1,086 alerts, 645 cases, at most one open case per customer: the same as a run without a crash |
| Broker stopped while ingestion publishes | ingestion gave up after 31.2 s and marked its run "failed" |
| The file published again | 11,000 messages arrived that were already stored (6,000 of the second publishing, and 5,000 of the first that the client delivered after all when the broker was back); all skipped; the counts unchanged |

**LLM provider** (timeout shortened to 4 s and pause to 10 s for the drill; the settings as shipped are 30 s and 30 s)

| Drill | Result |
|---|---|
| Scoring, transactions a second, two runs each | provider answering 1,080 and 1,031; not answering 1,081 and 1,081; answering again 1,078 and 1,032 (during against before and after: 1.02) |
| Provider not answering: six questions in a row | 13.4 s, 13.3 s, 13.4 s (three attempts of 4 s each), then 0.02 s, 0.02 s, 0.02 s; every answer the same clear sentence ("The assistant is not available right now. The queues, cases, disputes and approvals in the console work without it.") |
| A letter drafted meanwhile | degraded draft from fixed sentences after 0.23 s |
| Connections the provider's side saw | 9 (three calls, three attempts each); none for the calls the breaker refused |
| Provider back | the first question after the pause was answered; the same letter drafted with the model |
| Provider refusing connections: five questions | 1.5 s, 1.3 s, 1.3 s, then 0.01 s, 0.01 s; answered again after the pause |

**Vector database** (28,557 chunks)

| Drill | Result |
|---|---|
| Search before | hybrid, 0.09 s |
| Container stopped | keyword search only, 0.08 s, with the note "Semantic search is unavailable; results come from keyword search only (degraded mode)."; same first hit |
| Started again | 5.7 s |
| 200 points missing | the repair wrote exactly 200 and left 28,357 untouched, in 4.0 s; index complete; search hybrid again, same first hit |

## Trade-offs

- **With the settings as shipped, the first people to ask during an outage still wait.** A call gives up after three attempts of 30 s. The breaker opens after three failed calls, so up to three people (or one person three times) wait about a minute and a half each before everyone else is answered at once. A shorter timeout would shorten that and would cut off long letters; the letter in the drill took the model 5.4 s, and 4 s was too short for it.
- **The breaker is per process.** Two API processes each learn about the outage on their own.
- **During the pause the copilot is not tried even if the provider is back.** With the pause as shipped that is up to 30 s of degraded answers after recovery.
- **The worker did not have to restart.** The broker was back after 8 s and the worker's offset commit waited that long. A broker that stays away longer than the client's own timeout ends the worker's process; it then starts again from the committed position and skips what is stored. That path is covered by the tests of redelivery and by the 11,000 skipped messages, not by this drill.
- **A killed process, not a lost machine.** What the broker had acknowledged survived the kill of its process. The loss of the machine under it was not tried; the local broker is one node in its developer mode, with no replica to fall back on.
- **A failed run of ingestion can still have delivered its messages.** The run that was marked "failed" delivered 5,000 messages later. That is safe here because the worker skips what is stored, and it is why the worker must stay idempotent.
- **Ingestion waits 30 s for a broker that is down** before it gives up, and publishes a file as a whole: after a failure the whole file is published again.
- **The scoring comparison is throughput on 6,000 transactions**, with a run-to-run spread of about 5%. Latency per transaction under load belongs to the load test (P1d).
- **The 200 removed points are a stand-in** for chunks written during the outage. Ingesting new documents while the vector database is down was not part of the drill.
- **The drills are run by hand, not in CI.** They stop and kill containers of the local stack. The tests in CI keep using stand-ins for the same behaviours.
- **The drill leaves records in the development database**: a few conversations, and one degraded and one new draft of a dispute that is not one of the two showcase disputes.

## Where in the code

- [scripts/failure_drills.py](../../scripts/failure_drills.py): `stream_drill`, `llm_drill` (with `Gate`, `Tunnel`, `Proxy`), `vector_drill`, `catch_up`, `until_stored`
- [docs/evidence/failure-drills.json](../evidence/failure-drills.json)
- [src/riskcopilot/llm/gateway.py](../../src/riskcopilot/llm/gateway.py): `Breaker`, `LlmGateway._check_breaker`; [src/riskcopilot/config.py](../../src/riskcopilot/config.py): `llm_breaker_failures`, `llm_breaker_pause_seconds`
- [tests/llm/test_gateway.py](../../tests/llm/test_gateway.py): the two breaker tests
- What the drills exercise: [src/riskcopilot/worker.py](../../src/riskcopilot/worker.py) (`_commit`: database first, then the offset), [src/riskcopilot/ingestion/runner.py](../../src/riskcopilot/ingestion/runner.py) (`_publish`), [src/riskcopilot/retrieval/search.py](../../src/riskcopilot/retrieval/search.py) (`_vector_search`), [src/riskcopilot/retrieval/indexer.py](../../src/riskcopilot/retrieval/indexer.py) (`sync_vectors`), [src/riskcopilot/copilot/chat.py](../../src/riskcopilot/copilot/chat.py) (`MODEL_DOWN`)
