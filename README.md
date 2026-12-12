# Payment Fraud and Dispute Operations Copilot

Capstone project for the Prodapt Forward Deployed Engineer (FDE) program.
An AI copilot prototype for payment fraud detection and chargeback dispute operations.

**Status:** project skeleton (step 0 of the [build order](docs/plan/slice-plan.ja.md)). No business feature is implemented yet. The current state of every requirement is in the [requirements matrix](docs/requirements.md).

- All data in this repository is synthetic or public. No real customer data.
- Secrets are never committed. Configuration is read from environment variables; `make setup` creates a local, git-ignored `.env`.

## Setup

Requirements: [uv](https://docs.astral.sh/uv/) 0.13 or later, Docker with Compose, `make`.

```bash
make setup   # install dependencies, create .env with a generated database password
make test    # lint, then run the test suite
make up      # build the image and start the local stack (PostgreSQL, API)
curl http://127.0.0.1:8000/health
make down    # stop the stack
```

## Tests and checks

| Command | What it does |
|---|---|
| `make test` | ruff (style, likely bugs, security rules) and pytest |
| `make check-reqs` | Proves that `docs/requirements.md` quotes the brief exactly and leaves no part of it without a row |

The same checks run in GitHub Actions on every push ([ci.yml](.github/workflows/ci.yml)).

## Documentation

| Document | Content |
|---|---|
| [docs/requirements.md](docs/requirements.md) | Requirements traceability matrix: every requirement, its target, status and evidence ([Japanese](docs/requirements.ja.md)) |
| [docs/adr/](docs/adr/README.md) | Architecture Decision Records |
| [docs/plan/slice-plan.ja.md](docs/plan/slice-plan.ja.md) | Design of the thin end-to-end slice and the build order (Japanese) |
| [docs/brief/](docs/brief/) | The assignment brief |

Architecture, release notes, the risk register, the evidence pack and dataset regeneration steps are added as the work proceeds.
