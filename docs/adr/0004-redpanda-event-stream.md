# ADR 0004: Redpanda (Kafka API) as the event stream

- Status: Accepted (2026-12-12). Fallback defined below.
- Requirements: ING-02, RES-06, RES-07, NFR-16, NFR-17

## Context

Tokenised transactions flow from ingestion to the scoring worker. The brief requires that after a backlog or a broker crash, events are replayed without loss or duplicate cases, and that the scoring lag is measured. The production target is a Kafka-class log (Kafka, or Azure Event Hubs through its Kafka endpoint).

## Options considered

1. **Redpanda.** Kafka API in a single container, no JVM or ZooKeeper. Offsets and consumer lag are first-class, so replay and lag measurement are shown with the same mechanism production would use. The client code is the same as for Kafka.
2. **Redis Streams.** Lighter and familiar. With default persistence a crash can lose the most recent writes, which weakens the "no lost events" claim unless persistence is tuned.
3. **An in-process queue.** No broker to run, but a broker failure cannot be simulated at all.
4. **Apache Kafka.** The real thing, but heavier to run on a laptop.

## Decision

Redpanda in Docker Compose. Delivery is at-least-once; consumers are idempotent (each event has an ID, and the database rejects a second write of the same ID). "Exactly once" is therefore an end-to-end property of stream plus database, not a broker feature.

## Trade-offs

- About 1 GB of memory, and a tool the author has not used before.
- **Fallback:** if Redpanda blocks progress for more than one hour at step 3, switch to Redis Streams and record the reason in a new ADR.
- Only tokenised data is ever published (tokenisation happens before the stream), so the broker is outside the clear-data boundary.

## Where in the code

- [compose.yaml](../../compose.yaml): the `redpanda` service
- [src/riskcopilot/stream/bus.py](../../src/riskcopilot/stream/bus.py): the two interfaces (`Producer`, `Consumer`) and the topic names
- [src/riskcopilot/stream/kafka.py](../../src/riskcopilot/stream/kafka.py): the implementation on a Kafka-protocol broker
- [src/riskcopilot/stream/memory.py](../../src/riskcopilot/stream/memory.py): the in-memory implementation used by tests and CI
- [tests/stream/test_stream.py](../../tests/stream/test_stream.py): resume after a commit and replay for a new group, on the real broker
