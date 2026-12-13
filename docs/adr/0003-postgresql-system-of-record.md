# ADR 0003: PostgreSQL as the system of record; managed service on Azure

- Status: Accepted (2026-12-12)
- Requirements: NFR-16, NFR-17, NFR-18, API-02, RES-04, NEG-02, NFR-11, NFR-15

## Context

Two processes write concurrently. Duplicate events must not create duplicate cases or double refunds. The audit log must be consistent with the action it records. Keyword search must keep working when the vector database is down.

## Options considered

1. **PostgreSQL.** Concurrent writers, unique constraints and transactions (idempotency), built-in full-text search (keyword fallback), row-level security (a second barrier against cross-merchant access).
2. **SQLite.** No server to run, but a single writer at a time; weak under the load test and with two processes.
3. **MongoDB.** Flexible documents, but multi-document transactions and unique idempotency constraints across collections are harder to reason about for an audit trail.

## Decision

PostgreSQL. Locally it is the official image in Docker Compose. On Azure it is the managed service (Azure Database for PostgreSQL). The application changes only the `DATABASE_URL` environment variable. Schema changes are migration files in the repository.

## Trade-offs

- One more container locally, and a heavier start than SQLite.
- The managed service costs money beyond the free allowance. Pricing is checked and shown for approval before anything is created, and a budget alert is set first.
- Using the managed service keeps the prototype close to production and makes backup and encryption at rest (NFR-11) a platform property. In the prototype these are stated, not tested.

## Where in the code

- [compose.yaml](../../compose.yaml): the `postgres` service
- [src/riskcopilot/db/connection.py](../../src/riskcopilot/db/connection.py): connection strings for the two roles
- [src/riskcopilot/db/migrations](../../src/riskcopilot/db/migrations): the schema as numbered SQL files
- [.github/workflows/ci.yml](../../.github/workflows/ci.yml): PostgreSQL as a service container in CI
- [tests/db/test_database.py](../../tests/db/test_database.py): tests against a real PostgreSQL
