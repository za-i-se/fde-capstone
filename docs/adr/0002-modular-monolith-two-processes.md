# ADR 0002: One codebase, two processes (scoring worker and API)

- Status: Accepted (2026-12-12)
- Requirements: NFR-07, RES-01, RES-02, RES-03, NFR-06

## Context

The brief requires that scoring never depends on the LLM and that no transaction is delayed by it. Scoring has a 99.99% availability target; the copilot has 99.9%. At the same time the prototype is built and operated by one person.

## Options considered

1. **Microservices** (ingestion, scoring, correlation, disputes, actions, copilot). Independent scaling and deployment, but each service needs its own pipeline, tests and contracts. Too much operational weight for one week.
2. **A single process.** Simplest, but scoring would share an event loop, a failure domain and a dependency tree with the LLM client.
3. **A modular monolith run as two processes.** One package, one image, two commands: a scoring worker that consumes the stream, and an API that serves disputes, approvals and the copilot.

## Decision

Option 3. Modules are separated by package (`ingestion`, `protection`, `scoring`, `correlation`, `disputes`, `actions`, `copilot`, `api`). The scoring worker never imports the LLM gateway; a test asserts this on the import graph, so the independence is a structural fact and not a convention.

## Trade-offs

- Modules cannot be scaled or released independently. In the production design, scoring, correlation and the copilot become separate services; the package boundaries are drawn where those cuts would go.
- One image for both processes means a bad release affects both. The rollback drill (DRILL-03) covers this.

## Where in the code

- [src/riskcopilot/worker.py](../../src/riskcopilot/worker.py): the worker process (stores transactions; scoring is added in step 4)
- [src/riskcopilot/api/main.py](../../src/riskcopilot/api/main.py): the API process
- [Dockerfile](../../Dockerfile): one image; the command decides which process runs
- [compose.yaml](../../compose.yaml): the `worker` and `api` services
- [tests/ingestion/test_transactions.py](../../tests/ingestion/test_transactions.py): `test_worker_does_not_load_ingestion_or_a_language_model`: the worker's process contains no ingestion or language-model code
