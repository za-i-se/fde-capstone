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

## Dataset

The dataset is generated, not stored: `data/` is git-ignored because the raw files contain clear (synthetic) card numbers, CVVs, names and IP addresses, exactly as they would arrive at a payment gateway.

1. Download PaySim from Kaggle ([ealaxi/paysim1](https://www.kaggle.com/datasets/ealaxi/paysim1), login required) and unzip it to `data/raw/paysim/`.
2. Run `make fetch-loghub`. It downloads three sample logs (about 0.6 MB) from [Loghub](https://github.com/logpai/loghub) to `data/raw/loghub/`.
3. Run `make data`. It takes a few seconds and writes `data/generated/`. The same seed always gives the same files (`manifest.json` lists row counts and SHA-256 hashes).

Without the downloads, `make data-small` builds a small dataset from stand-ins shaped like PaySim and Loghub; tests and CI use that.

| File | Content |
|---|---|
| `transactions.csv`, `transactions_stream.jsonl` | 60,000 raw transactions: 50,000 as CSV and the latest 10,000 as streaming JSON in a different shape |
| `chargebacks_network_a.csv`, `chargebacks_network_b.xml` | 3,000 disputes linked to transactions, from two card networks: 2,400 as CSV (UTC, rupees, plus 15 rows the network sent twice) and 600 as XML (other field names and reason codes, India time, paise) |
| `device_gateway_logs.jsonl` | 20,000 log lines: device events and gateway events (14,000, synthetic) and web server and system logs (6,000, from Loghub). 40 error lines leak a secret on purpose |
| `reference/merchants.csv`, `reference/reason_codes.csv` | 500 merchant profiles; the reason codes of both networks with the days to answer and the evidence each one requires |
| `labels/` | Ground truth (fraud flag, ring ID, decoys, merchant scenarios, the true category of each dispute, ring and secret marks of log events). For evaluation only; the application never ingests it |
| `canaries.json` | Known sensitive values planted in the data (customer details and leaked secrets), which the leakage tests search for |

What is synthetic, what comes from the public datasets and which fraud signals were planted (and how strongly) is declared in [`datagen/config.py`](datagen/config.py) and in the [dataset design](docs/plan/dataset-design.ja.md) (Japanese). Complaints, evidence files and policies are added in the next steps.

The reason codes are a small invented set, not a real network's code table. The Loghub lines are real logs that their authors did not anonymise: they contain real IP addresses and user names in free text, which is one more reason why `data/` is never committed.

### Public datasets used

| Dataset | Used for | Terms |
|---|---|---|
| PaySim ([Kaggle, ealaxi/paysim1](https://www.kaggle.com/datasets/ealaxi/paysim1)) | Transaction types, amounts and fraud labels | See the Kaggle page |
| Loghub (<https://github.com/logpai/loghub>): Apache, OpenSSH and Linux 2k samples | System log lines in the device and gateway logs | Free for research and academic work; refer to the repository URL and cite the paper below |

Jieming Zhu, Shilin He, Pinjia He, Jinyang Liu, Michael R. Lyu. *Loghub: A Large Collection of System Log Datasets for AI-driven Log Analytics.* IEEE International Symposium on Software Reliability Engineering (ISSRE), 2023.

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
