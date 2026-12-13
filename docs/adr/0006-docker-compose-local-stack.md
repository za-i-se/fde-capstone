# ADR 0006: Docker Compose is the local stack and the unit of failure testing

- Status: Accepted (2026-12-12)
- Requirements: DEP-01, RES-00, RES-04, RES-06, DOC-22, DOC-23

## Context

The brief accepts a local run with Docker Compose. Failure simulations need a way to take one dependency down while the rest keeps running, and the README must let a reviewer start the system with a few commands.

## Options considered

1. **Docker Compose.** One file describes every service. "Vector database unavailable" or "broker crash" is `docker compose stop <service>`.
2. **Start each process by hand.** No Docker needed, but the setup is hard to reproduce and failures are hard to stage.
3. **Local Kubernetes (kind or minikube).** Closest to a production cluster, but too much machinery for a laptop prototype.

## Decision

Docker Compose. One application image is built once and used for every application process. Ports are bound to 127.0.0.1 only. Secrets come from a git-ignored `.env` created by `make setup`; nothing secret has a default in the repository.

## Trade-offs

- Docker Desktop is limited to 8 GB here. Monitoring services (Phoenix, Prometheus, Grafana) may need a separate Compose profile so that they are started only when needed.
- Compose is not the production orchestrator. The target architecture document describes the production platform and marks the difference.

## Where in the code

- [compose.yaml](../../compose.yaml): PostgreSQL, Redpanda, worker and API
- [Makefile](../../Makefile): `make up`, `make down`, `make db`, `make stream`
