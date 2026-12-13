# ADR 0010: Transactions go through the stream first; the worker stores them idempotently

- Status: Accepted (2026-12-13)
- Requirements: ING-01, ING-02, ING-11, NFR-16, NFR-17, RES-06, RES-07, NFR-07, LEAK-04

## Context

Transactions must be scored in real time, events must not be lost, and no duplicate may appear when the stream backs up or the broker crashes and events are replayed. ADR 0004 chose Redpanda (Kafka API) as the stream. What remained open was who writes transactions where, and in which order the writes are confirmed.

## Options considered

1. **Ingestion writes the transaction to the database and also publishes it.** Two writes that cannot be made atomic: a crash between them leaves a transaction in the database that was never scored, or an event on the stream whose row does not exist.
2. **Transactional outbox.** Ingestion writes the row and an outbox row in one transaction; a relay publishes the outbox. Correct, but one more table and one more process.
3. **Stream first.** Ingestion only publishes the protected event. A worker consumes it and writes the row. Each stage has exactly one write.

## Decision

Option 3.

- Both the batch CSV and the streaming JSON are brought to the same `TransactionEvent` and published as JSON to the topic `transactions.v1`, keyed by the customer reference (one customer's events stay ordered when the topic gets more partitions).
- **Only protected data is on the stream.** The event model accepts tokens only, so a clear value cannot be serialised into a message. Ingestion commits the vault entries and masks of a file first and publishes after, so a token on the stream is always known to the database.
- **The stream is treated as at-least-once.** The worker writes with `INSERT ... ON CONFLICT (txn_id) DO NOTHING`, commits the database transaction, and only then commits the stream offset. A crash between the two commits makes the broker deliver the batch again; the primary key turns it into no-ops. Nothing is lost and nothing is stored twice.
- **A message that is not a valid event goes to a dead-letter topic** (`transactions.v1.dead-letters`) and is counted. It neither blocks the partition nor disappears.
- The producer is idempotent and waits for the broker's acknowledgement (`acks=all`); a file whose events could not all be acknowledged is marked failed and can be run again.
- The worker connects as the application role (no vault), holds no protection key and does not import the ingestion or language-model code. Fraud scoring is added to the same loop in step 4, so scoring cannot be delayed by text protection or by an LLM.
- The stream sits behind two small interfaces (`Producer`, `Consumer`). Tests and CI use an in-memory implementation with the same semantics (ordering, per-group offsets, redelivery of uncommitted messages); one test runs against the real broker.

## Measured (laptop, one partition, 60,000 transactions)

- Publishing: about 10 s for both files, including protection.
- Worker: 60,000 events stored in about 36 s (about 1,650 per second).
- Publishing everything a second time and running the worker again: 60,000 received, 0 stored, 60,000 duplicates; 120,000 messages on the topic, 60,000 rows in the table, consumer lag 0.
- None of the 410 planted values was found in the topic's messages or in the table.

## Trade-offs

- **The worker is slow for the production target** (10,000 TPS): it sends one statement and one savepoint per event. The savepoint is there so that one refused row does not undo its batch. Batched inserts or pipeline mode would raise the rate by an order of magnitude; that is designed, not built.
- **A transaction is not in the database until the worker has run.** A dispute or a log line can therefore refer to a transaction that is not stored yet; no foreign key links them.
- **Re-publishing a file doubles its events on the stream.** That is harmless for the table but costs worker time. Production would deduplicate at the producer with a file-level check.
- **The local broker has no authentication and one replica.** The port is bound to 127.0.0.1 and the stream carries tokenised data only. Production needs TLS, SASL and a replication factor of three.
- ~~CI does not run a broker.~~ Closed on 2026-12-13: CI starts Redpanda from the same Compose definition and the real-broker tests must run there (`REQUIRE_STREAM=1`); nothing is skipped. Broker failure tests (crash, backlog) are still planned for the P1 block.
- The in-memory stream never fails to publish and has one partition, so tests with it cannot show producer errors or rebalancing.

## Where in the code

- [src/riskcopilot/ingestion/runner.py](../../src/riskcopilot/ingestion/runner.py): `_publish`: vault first, then the events
- [src/riskcopilot/ingestion/mapping.py](../../src/riskcopilot/ingestion/mapping.py): `to_transaction_from_csv`, `to_transaction_from_stream`: two shapes, one event
- [src/riskcopilot/worker.py](../../src/riskcopilot/worker.py): `run`: store, commit the database, then commit the offset; dead letters
- [src/riskcopilot/stream](../../src/riskcopilot/stream): the stream interfaces and implementations
- [tests/ingestion/test_transactions.py](../../tests/ingestion/test_transactions.py): replay, crash between the two commits, dead letters, nothing planted on the stream
- [tests/stream/test_stream.py](../../tests/stream/test_stream.py): resume after a commit and replay for a new group, on the real broker
- [.github/workflows/ci.yml](../../.github/workflows/ci.yml): Redpanda is started in CI and the real-broker tests are required there
