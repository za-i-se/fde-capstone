# ADR 0003: PostgreSQL as the system of record; a container locally and on staging, a managed service in production

- Status: Accepted (2026-12-12). Where it runs on Azure was changed on 2026-12-15: the managed service this record first named was refused for the subscription, so staging runs PostgreSQL as a container ([ADR 0036](0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md)).
- Requirements: NFR-16, NFR-17, NFR-18, API-02, RES-04, NEG-02, NFR-11, NFR-15

## Context

Two processes write concurrently. Duplicate events must not create duplicate cases or double refunds. The audit log must be consistent with the action it records. Keyword search must keep working when the vector database is down.

## Options considered

1. **PostgreSQL.** Concurrent writers, unique constraints and transactions (idempotency), built-in full-text search (keyword fallback), row-level security (a second barrier against cross-merchant access).
2. **SQLite.** No server to run, but a single writer at a time; weak under the load test and with two processes.
3. **MongoDB.** Flexible documents, but multi-document transactions and unique idempotency constraints across collections are harder to reason about for an audit trail.

## Decision

PostgreSQL. Schema changes are migration files in the repository. Where it runs:

| Place | How | Why |
|---|---|---|
| One machine, and the pipeline | The official image, in Docker Compose and as a service container | Nothing to pay, the same version everywhere |
| Staging on Azure | The same image as a container app that only the other containers reach | The managed service (Azure Database for PostgreSQL) was the first choice and was refused for a free trial subscription in the regions tried (ADR 0036) |
| Production (designed) | A managed PostgreSQL with a standby in another zone and backups in two regions | [production-design.md](../more/production-design.md) |

The application is the same in all three: only the settings that say where the database is (`POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`) and its passwords change.

## Trade-offs

- One more container locally, and a heavier start than SQLite.
- **Staging's database is a container whose disk lives as long as the container.** A restart brings it back to the last backup, by itself in about ten seconds (measured), and what was written after that backup is lost. This happened once without anybody's doing (2026-12-16, the platform replaced the container). A managed database is the answer where the subscription allows one.
- **Backup and encryption at rest (NFR-11) as a property of the platform are designed for production, not built.** Staging has a backup job of its own and a restore that needs nobody (ADR 0036).

## Where in the code

- [compose.yaml](../../compose.yaml): the `postgres` service
- [src/riskcopilot/db/connection.py](../../src/riskcopilot/db/connection.py): connection strings for the two roles
- [src/riskcopilot/db/migrations](../../src/riskcopilot/db/migrations): the schema as numbered SQL files
- [.github/workflows/ci.yml](../../.github/workflows/ci.yml): PostgreSQL as a service container in CI
- [ops/azure/provision.sh](../../ops/azure/provision.sh): `stores`, PostgreSQL as a container app on staging; [ops/azure/backup.py](../../ops/azure/backup.py): its backup and its restore
- [tests/db/test_database.py](../../tests/db/test_database.py): tests against a real PostgreSQL
