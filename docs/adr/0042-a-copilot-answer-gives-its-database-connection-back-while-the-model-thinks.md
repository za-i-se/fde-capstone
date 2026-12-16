# ADR 0042: A copilot answer gives its database connection back while the model thinks

- Status: Accepted (2026-12-16). Answers the bottleneck that ADR 0028 measured (a request holds a connection while the model thinks).
- Requirements: NFR-05 (300 concurrent analysts)

## Context

300 people on one API process with 40 connections and a stand-in model: 194 of 1,126 requests failed, P95 85 seconds, and 641 of 812 requests for a connection waited. A copilot answer held a connection and one of 40 threads for the 4 to 6 seconds the model takes, so the queues waited behind it.

## Options considered

1. **More connections and more processes.** Six processes would do it; each connection costs the database memory, and the waste stays.
2. **An async copilot.** The whole access, tool and audit path is synchronous; too large a change now.
3. **Borrow the connection only while records are read or written** (chosen).

## Decision

- The chat route checks the session on a connection it gives back at once, and answers on a `LentConnection`: taken from the pool on first use, committed and given back by the gateway just before each model call, taken anew afterwards.
- The API runs 200 threads instead of 40 (`api_threads`). A waiting thread costs memory, not a connection.
- Every other route is unchanged.

## Checked (2026-12-16)

- The same test after the change: 17,085 requests, none failed; queues P95 79 and 56 ms; answers P95 5.3 s; 55 of 27,975 requests for a connection waited, 0.4 seconds in all ([load-test.json](../evidence/load-test.json), `copilot_with_300_people_on_one_process_after_giving_the_connection_back`).
- A test counts the connections in use while the model is asked: none.

## Trade-offs

- **An answer is several transactions, not one.** The question and the audit rows written before a model call are committed even if a later step fails; the tools read each round's own snapshot. For a copilot that changes nothing, that is the record wanted.
- **Not tested with the real model at 300 people.** The provider's rate limits (about 45 answers a second here) are the next limit.

## Where in the code

- [lent.py](../../src/riskcopilot/db/lent.py): `LentConnection`
- [gateway.py](../../src/riskcopilot/llm/gateway.py): `LlmGateway.converse` gives the connection back before the model call
- [routes.py](../../src/riskcopilot/api/routes.py): `user_briefly`, `chat`
- [main.py](../../src/riskcopilot/api/main.py): `lifespan` sets the threads; [config.py](../../src/riskcopilot/config.py): `api_threads`
- Tests: [test_lent.py](../../tests/db/test_lent.py), `test_the_copilot_holds_no_database_connection_while_the_model_thinks` in [test_api.py](../../tests/api/test_api.py)
