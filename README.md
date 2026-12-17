# PaySentry Copilot

**Evidence-backed Fraud Detection & Dispute Resolution**

Capstone project for the Prodapt Forward Deployed Engineer (FDE) program: a prototype of a copilot for a payment gateway's risk operations team. It takes in six kinds of sources, protects every sensitive value at the door, scores transactions, gathers alerts into cases and fraud rings, tracks dispute deadlines and evidence, drafts dispute responses with citations, and answers analysts' questions from the records. People propose and approve privileged actions; the system never takes one by itself.

- All data in this repository is synthetic or public. No real customer data.
- Secrets are never committed. Configuration is read from environment variables; `make setup` creates a local, git-ignored `.env`.
- It runs on one machine with Docker Compose, and as a [staging environment on Azure](#the-deployed-environment) that the pipeline deploys to. What that means for every requirement of the brief is said in [docs/exceptions.md](docs/exceptions.md).

## Where to start reading

Every document the brief asks for, in the brief's order. Start with the architecture and the eight key decisions.

| The brief asks for | Document |
|---|---|
| Architecture: the target production architecture and the prototype, the difference marked, trust boundaries, where sensitive data is in clear | [docs/architecture.md](docs/architecture.md) |
| Architecture Decision Records | [docs/adr/](docs/adr/README.md): 45 records; [the eight key ones](docs/adr/README.md#start-with-these-eight) first |
| Prototype versus production scope | [docs/scope.md](docs/scope.md) |
| Release notes | [docs/release-notes.md](docs/release-notes.md) |
| Residual risk register | [docs/risks.md](docs/risks.md) |
| Exceptions and limitations, untested NFRs marked | [docs/exceptions.md](docs/exceptions.md) |
| Evidence pack: test reports, pipeline runs, the vulnerability write-up, negative tests, load and failure tests, the recovery drill | [docs/evidence-pack.md](docs/evidence-pack.md) |
| README: setup, running the system and the tests, regenerating the dataset | This file |

Supplements, not asked for by the brief, in [docs/more/](docs/more/): every line of the brief with its state and evidence ([requirements.md](docs/more/requirements.md)), the designs that were not built ([production-design.md](docs/more/production-design.md)), and what the system is worth ([business-case.md](docs/more/business-case.md)).

## Run it

Requirements: [uv](https://docs.astral.sh/uv/) 0.13 or later, Docker with Compose, `make`. Optional: [Tesseract](https://github.com/tesseract-ocr/tesseract) to read the scanned evidence images (without it they are registered as unreadable). An `OPENAI_API_KEY` in `.env` is needed only for the copilot and for dispute letters written by the real model; everything else, and every test, runs without one.

With the small dataset, which needs no download, a running system takes about five minutes:

```bash
make setup        # install dependencies; create .env with generated secrets (database passwords, token key, vault key, demo password)
make data-small   # generate the small dataset (6,000 transactions and everything that goes with them)
make ingest       # start PostgreSQL and Redpanda, create the tables, protect and take in every source
make worker       # store and score the transactions waiting on the stream; raise alerts, open cases, find rings
make index        # start Qdrant; cut the documents into chunks and build the search indexes
uv run python -m riskcopilot.access seed-demo-users      # eleven demo users with their roles
uv run python -m riskcopilot.access set-demo-passwords   # let them log in with DEMO_USER_PASSWORD from .env
make console      # the API and the analyst console at http://127.0.0.1:8000
```

Log in as `u-analyst-1` (or `u-approver1-1`, `u-approver2-1`, `u-support-1`, `u-merchant-20431`, `u-compliance-1`, `u-admin-1`) with the value of `DEMO_USER_PASSWORD` in `.env`. Keep `make intake` running in a second terminal when a merchant user uploads evidence, an analyst attaches a file to a case or the administrator hands over a source file, and `make dispute-agent` in a third when a case is closed as fraud; `make demo-up` starts all of them at once. `make down` stops the containers; the data stays in their volumes.

For the full dataset (about 93,000 records) follow the four steps under [Dataset](#dataset), then run `make data` in place of `make data-small`; ingestion then takes about four minutes and the first `make index` about sixteen.

### Run the tests

```bash
make test       # lint, then all tests (about thirteen minutes; needs the three containers, which the targets above start)
make prepush    # the same plus the secret scan; meant to be chained: make prepush && git push
uv run pytest -m security                       # one gate of the pipeline on its own: security
uv run pytest -m quality                        # the quality gate: measured thresholds
uv run pytest -m "not security and not quality" # the functional gate
```

The pipeline ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs the same three gates side by side on every push and builds a release only behind all three. A push that changes nothing but listed documents gets the secret scan and the requirements check only ([ADR 0027](docs/adr/0027-the-pipeline-runs-what-a-change-needs-measured-from-the-last-release.md)).

### The deployed environment

A staging environment runs on Azure: https://api.wonderfulbush-2099218f.centralindia.azurecontainerapps.io/ (log in as a demo user; the password is given by the owner). It holds the API with the console, the intake, the event stream (Redpanda), the scoring worker, the dispute agent, PostgreSQL and Qdrant, with the full synthetic dataset (60,000 transactions), protected, scored and indexed inside the environment, so it shows the same numbers as a laptop. Every push that passes the three gates is deployed there by the pipeline. The two dashboards are at https://grafana.wonderfulbush-2099218f.centralindia.azurecontainerapps.io/ (Grafana; the administrator's password is given by the owner). How it is made, and why this way: [ops/azure/provision.sh](ops/azure/provision.sh), [ADR 0036](docs/adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md), [ADR 0043](docs/adr/0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.md).

### Show it to people

After the steps above have loaded the data once, one command starts everything a demonstration needs, checks it and prints the addresses to open:

```bash
make demo-up      # five containers, the API with the console, a scoring worker, the intake and the dispute agent; then 16 checks
make demo-check   # ask every part again whether it is ready; changes nothing
make demo-down    # stop the API and the worker (the containers and their data stay; `make down` stops them)
```

### See the numbers

The console speaks English or Japanese (the switch is at the lower left; records are shown as stored). Its **Overview** (the first screen for everybody who reads cases) shows the risk numbers of the last 7, 30 or 90 days in three groups: detection (alert precision, alerts, the false positive rate), cases (open, median age) and disputes (win rate, overdue, due in 48 hours), with the state of the release and of the model beside the period.

![The console's Overview](docs/images/console-overview.jpg)

The **copilot** lies over the right side of whatever screen is open, so no list gets narrower. Opened from a case or a dispute, it says what it is about and offers three questions that fit; Esc closes it.

![The copilot opened about a case](docs/images/console-copilot.jpg)

**Transactions** lists every scored transaction, also those that raised no alert, with the band next to the score. A card is shown by its last four digits; the reasons are shown for a transaction that raised an alert.

![Every scored transaction, and one of them beside the list](docs/images/console-transactions.jpg)

On a **dispute**, people act on what the list shows ([ADR 0044](docs/adr/0044-what-people-do-about-a-disputes-missing-evidence-and-deadline-is-a-recorded-step.md)): an analyst asks the merchant for the missing evidence (the merchant user sees the request on the dispute); with 48 hours or less left the team lead (`u-approver1-1`) accepts or contests; after the deadline the team lead records the reason, and the loss is the dispute's amount. Each is a step the database checks and nobody can change.

For running the service there are two Grafana dashboards:


```bash
make monitor      # Prometheus at http://127.0.0.1:9090 and Grafana at http://127.0.0.1:3000
make simulate-outcomes   # close 1,500 cases as simulated analysts, so that outcomes can be counted
```

Log in to Grafana as `admin` with the value of `GRAFANA_ADMIN_PASSWORD` in `.env`. The folder *Risk operations* holds two dashboards. **Risk** shows alert volume, the false positive rate, case age, the dispute win rate and deadlines at risk. **Operations** shows pipeline health, latency, error rates, tokens and cost; its live panels move while `make console` and `make worker` run. Four alert rules are under *Alerting*. Everything Grafana has comes from files in [ops/grafana](ops/grafana); decisions: [ADR 0032](docs/adr/0032-monitoring-numbers-come-from-two-places-and-a-dashboard-reads-through-views.md), [ADR 0033](docs/adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md).

![The Risk dashboard](docs/images/dashboard-risk.jpg)

![The Operations dashboard](docs/images/dashboard-operations.jpg)

The Operations picture was taken while a file of 3,205 transactions was handed in at once, so that its live panels show something: the events queued for a moment, which is the wait the middle panel shows.

### Run the drills and the load test again

```bash
make drills                                   # three injected failures (about five minutes; three real model calls)
make load                                     # the load test (about 17 minutes; 20 real model calls)
make drill-release GOOD=a8fc0b0 BAD=786dc6f   # the bad-release drill with two releases the pipeline built
```

## Dataset

The dataset is generated, not stored: `data/` is git-ignored because the raw files contain clear (synthetic) card numbers, CVVs, names and IP addresses, exactly as they would arrive at a payment gateway.

1. Download PaySim from Kaggle ([ealaxi/paysim1](https://www.kaggle.com/datasets/ealaxi/paysim1), login required) and unzip it to `data/raw/paysim/`.
2. Run `make fetch-loghub`. It downloads three sample logs (about 0.6 MB) from [Loghub](https://github.com/logpai/loghub) to `data/raw/loghub/`.
3. Run `make fetch-cfpb`, then `make cfpb-sample`. The first downloads five monthly files (about 90 MB) of the CFPB [Consumer Complaint Database Narratives Archive](https://www.consumerfinance.gov/foia-requests/foia-electronic-reading-room/cfpb-consumer-complaint-database-narratives-archive/) to `data/raw/cfpb/archive/`. The second takes the credit card and money transfer complaints that have a narrative out of them (about 16,000 complaints, 28 MB).
4. Run `make data`. It takes about ten seconds and writes `data/generated/`. The same seed always gives the same files (`manifest.json` lists row counts and SHA-256 hashes).

Without the downloads, `make data-small` builds a small dataset from stand-ins shaped like PaySim, Loghub and the CFPB complaints; tests and CI use that.

Why the archive and not the Consumer Complaint Database itself: the CFPB stopped publishing complaint narratives in August 2026. The database (its bulk CSV and its API) now holds only the classification of each complaint. The narratives published until then are kept by the CFPB in the archive above.

| File | Content |
|---|---|
| `transactions.csv`, `transactions_stream.jsonl` | 60,000 raw transactions: 50,000 as CSV and the latest 10,000 as streaming JSON in a different shape |
| `chargebacks_network_a.csv`, `chargebacks_network_b.xml` | 3,000 disputes linked to transactions, from two card networks: 2,400 as CSV (UTC, rupees, plus 15 rows the network sent twice) and 600 as XML (other field names and reason codes, India time, paise) |
| `device_gateway_logs.jsonl` | 20,000 log lines: device events and gateway events (14,000, synthetic) and web server and system logs (6,000, from Loghub). 40 error lines leak a secret on purpose |
| `complaints/complaints_text.jsonl`, `complaints/eml/*.eml` | 10,000 complaints: 8,000 as a support-desk export and 2,000 as email files. Real CFPB narratives, reframed as messages from our synthetic customers (name, email address and phone number in clear). 1,500 are tied to a transaction or dispute of ours. A few carry a planted problem: 25 prompt injections, 40 full card numbers with CVV, 15 merchant emails with an API key and a password |
| `evidence/EV-*.pdf`, `evidence/EV-*.jpg`, `evidence/uploads.csv` | 200 merchant evidence files for 94 disputes: order confirmations, delivery proofs, customer account records and merchant support notes. 180 are PDFs and 20 are scanned images (tilted and noisy, for OCR). `uploads.csv` says which file belongs to which dispute. 27 packs lack a required document on purpose. 5 merchant notes carry a prompt injection and 10 order confirmations print a full card number |
| `policies/POL-*.pdf`, `policies/register.csv` | 20 internal risk policies (evidence standard, deadlines, refund and payout hold approval limits, masking, unmasking, use of AI assistants, and so on) with a register of versions and owners |
| `reference/merchants.csv`, `reference/reason_codes.csv` | 500 merchant profiles; the reason codes of both networks with the days to answer and the evidence each one requires |
| `labels/` | Ground truth (fraud flag, ring ID, decoys, merchant scenarios, the true category of each dispute, ring and secret marks of log events, what each complaint is linked to and what was planted in it, which evidence each dispute needs and has, the words printed in every evidence file). For evaluation only; the application never ingests it |
| `canaries.json` | Known sensitive values planted in the data (customer details and leaked secrets), which the leakage tests search for |

What is synthetic, what comes from the public datasets and which fraud signals were planted (and how strongly) is declared in [`datagen/config.py`](datagen/config.py). In total the dataset holds about 93,000 records.

The text of the evidence templates and of the policies (the manuscripts are in [`datagen/policies/`](datagen/policies/)) was written by an LLM during development and is kept in this repository. No model is called when the dataset is built, which is why every run gives the same files. The numbers a policy states (approval limits, thresholds, retention periods) come from one table in [`datagen/policies.py`](datagen/policies.py); the approval workflow uses the same numbers.

The reason codes are a small invented set, not a real network's code table. The Loghub lines are real logs that their authors did not anonymise: they contain real IP addresses and user names in free text, which is one more reason why `data/` is never committed. The complaint narratives are the consumers' own words as the CFPB published them: personal details are blanked out as XXXX, but company names remain.

### Public datasets used

| Dataset | Used for | Terms |
|---|---|---|
| PaySim ([Kaggle, ealaxi/paysim1](https://www.kaggle.com/datasets/ealaxi/paysim1)) | Transaction types, amounts and fraud labels | See the Kaggle page |
| Loghub (<https://github.com/logpai/loghub>): Apache, OpenSSH and Linux 2k samples | System log lines in the device and gateway logs | Free for research and academic work; refer to the repository URL and cite the paper below |
| CFPB consumer complaints ([narratives archive](https://www.consumerfinance.gov/foia-requests/foia-electronic-reading-room/cfpb-consumer-complaint-database-narratives-archive/)): April to August 2026 | The narrative of each complaint; product, issue and sub-issue | Published by a US government agency; see the CFPB page |

Jieming Zhu, Shilin He, Pinjia He, Jinyang Liu, Michael R. Lyu. *Loghub: A Large Collection of System Log Datasets for AI-driven Log Analytics.* IEEE International Symposium on Software Reliability Engineering (ISSRE), 2023.

## Schema: what was added to the brief's minimum

The brief gives a minimum schema for transactions, disputes and privileged actions and asks that extensions be documented here. Every field of the minimum exists under the brief's name or the name shown. What was added, and why:

| Record | Added | Why |
|---|---|---|
| Transaction | `txn_type`, `txn_kind`, `refund_of` | A refund is a transaction that points to the purchase it returns; the merchant refund analysis needs that |
| | `upi_token`, `wallet_token`, `account_token`, `ifsc_token`, `bank_code` | One token for each kind of payment instrument, so that the same instrument is the same token in every source; the bank code stays readable for analysis |
| | `name_token`, `email_token`, `phone_token` | The customer's details as tokens; their clear values are in the vault, encrypted |
| | `subnet_token` beside `ip_token` | Two addresses of one network share it, which is how rings are linked without storing an address |
| | `device_family_token`, `email_stem_token`, `phone_block_token` | Look-alike devices, e-mail addresses and phone numbers share a token ([ADR 0013](docs/adr/0013-cases-and-rings-through-conspicuous-links.md)) |
| | `beneficiary_token`, `beneficiary_ifsc_token`, `beneficiary_bank_code` | The receiving account of a transfer: the link behind mule rings |
| | `channel`, `ingested_at` | Whether it came by file or by stream, and when |
| | `customer_ref` for the brief's `customer_id`; `occurred_at` for `timestamp`; `device_token`, `ip_token` for `device_id`, `ip` | The names say what the column holds: a pseudonym, a time, a token |
| Score | A table of its own: `score`, `band`, `reason_codes`, `model_score`, `model_version`, `rules_version`, `features`, `scored_at` | The brief's `fraud_score` and `reason_codes`, plus which release made the score and from which feature values, so that a score can be explained and a bad release's scores can be found |
| Dispute | `network`, `reason_text`, `amount`, `currency`, `payment_method`, `merchant_id` | What the network's file says about the dispute itself |
| | `instrument_token`, `instrument_bin`, `instrument_last4`, `holder_name_token` | The card as the network names it, protected like any card |
| | `due_at_as_received`, `responded_at`, `ingested_at` | The deadline exactly as the network wrote it (one network reports India time); when we answered |
| | Evidence is linked from the documents (`documents.dispute_id`) in place of a list on the dispute (`evidence_refs`) | One place says which file belongs to which dispute |
| Privileged action | `days`, `impact`, `rollback_plan` | What a proposal has to state before anyone approves it |
| | `required_approvals`, `requires_level2`, `approval_basis`, `policy_version` | How many approvals this action needs and why, decided by the database from the policy's limits |
| | `idempotency_key`, `execution_ref`, `acted_by`, `reverses`, `case_id` | So that a repeated request does nothing, the execution can be found, and a reversal points to what it undoes |
| | `proposed_at`, `decided_at`, `executed_at`, `verified_at`, `reversed_at` | When each step happened |
| New records | Alerts, cases, rings and their members and links; documents and chunks; users, roles and sessions; the audit log and security events; the vault; drafts and model calls; conversations; evidence uploads, case files and source files; what the fraud side told the dispute agent and the findings on a dispute; ingestion runs and rejected records | [docs/architecture.md](docs/architecture.md), [src/riskcopilot/db/migrations/](src/riskcopilot/db/migrations/) |

The ground-truth labels of the brief (`gt_fraud`, `gt_ring_id`) are never ingested: they stay in the generator's `labels/` folder and are read only by the evaluations.

## Tests and checks

| Command | What it does |
|---|---|
| `make test` | ruff (style, likely bugs, security rules) and pytest |
| `make prepush` | Lint, the secret scan and every test, in that order; stops at the first failure. Chained in front of a push (`make prepush && git push`) so that a push that would fail is not sent |
| `make load` | The load test on this machine: the scoring path at 289 transactions a second for three minutes, the most one worker can do, a burst above it, the copilot with 50 people (a stand-in model that waits like the real one) and 20 answers from the real model. Writes [docs/evidence/load-test.json](docs/evidence/load-test.json); read in [evidence-pack.md](docs/evidence-pack.md). About 17 minutes. The copilot with 300 people is run on its own: `uv run python -m scripts.load_test --only chat --people 300 --out <file>` ([ADR 0028](docs/adr/0028-load-tests-on-one-machine-find-bottlenecks-not-capacity.md)) |
| `make drill-release GOOD=<commit> BAD=<commit>` | The bad-release drill: runs the worker of each commit from that commit's own code with the manifest the pipeline built for it, detects the bad one by its share of alerts, rolls back, computes again what it scored and compares with a control. Writes [docs/evidence/bad-release-drill.json](docs/evidence/bad-release-drill.json) ([ADR 0029](docs/adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md)) |
| `uv run python -m riskcopilot.monitoring.releases` | The health of the release that scores now: its share of alerts against the release before it. Ends with status 1 when it is twice as high or more |
| `uv run python -m riskcopilot.scoring.rescore --scored-by <model version> <rules version>` | After a rollback: computes again only what one release scored and brings its cases back in step. Without the option it scores everything again (`make rescore`) |
| `make check-reqs` | Proves that `docs/more/requirements.md` quotes the brief exactly and leaves no part of it without a row |
| `uv run pytest -m security` | One gate of the release pipeline on its own: `security` (data protection, access control, the leak tests of every exit, prompt injection), `quality` (the measured thresholds) or `"not security and not quality"` (functional). Which test belongs to which gate is decided in [tests/conftest.py](tests/conftest.py) |
| `make scan-dependencies` | Looks up every locked dependency in the vulnerability databases (pip-audit); fails on a known vulnerability |
| `make scan-secrets` | Searches the git history of the checked-out commit for secrets (Gitleaks from its container image, with [.gitleaks.toml](.gitleaks.toml)); fails when one is found |
| `make traces` | Starts the trace viewer (Arize Phoenix, pinned, with its analytics, assistant and outside requests switched off) at http://127.0.0.1:6006. Set `TRACE_ENDPOINT=http://127.0.0.1:6006/v1/traces` in `.env` and ingestion, the worker and the API send their traces there; without it no span is made. Spans hold IDs, counts, versions and durations only ([ADR 0022](docs/adr/0022-traces-through-one-module-with-an-allowlist-viewer-chosen-by-running-two.md)) |
| `uv run python -m scripts.tracing_evidence` | With the local stack and the viewer up: sends the small dataset through ingestion, the event stream and the worker, asks the copilot one question with the configured model (a fraction of a cent), takes a payout hold through its steps and releases it, reads the traces back from the viewer, checks them for leaks, measures what tracing costs the worker, and writes [docs/evidence/tracing.json](docs/evidence/tracing.json) |
| `make inspect F=path [OUT=report.json]` | For a file somebody hands over (a file, a folder or a zip): judges what each file is by its content, finds our fields among columns that are named differently, and says what would be stopped. Whole files are refused (a program, a PDF with active content, an archive that writes outside its folder, XML that defines entities); single rows are stopped with their reason (a verification value written into a text, a spreadsheet formula, script, a database command, text written to steer a language model, a secret, a broken amount or date, a repeated ID); card numbers in clear are counted and would be replaced by tokens on admission; rows that pass are looked at with six rules for fraud a person can check. Runs nothing, stores nothing, prints no value it found; ends with status 1 when something is stopped ([ADR 0037](docs/adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md)) |
| `make attack-pack [SHOT=picture.jpg]` | Makes a pack of 14 hostile files (programs under another name, a PDF that would run something, archives that leave their folder or fill a disk, XML with entities, JSON nested too deep, rows with formulas, script, database commands, instructions to a language model, secrets and verification values, card numbers written in eleven ways, card testing), hands them to the system as an administrator on a throwaway database, lets the intake read them and searches every readable text for what was planted. Writes [docs/evidence/attack-pack.json](docs/evidence/attack-pack.json); ends with status 1 when an attack got through. What its first run found and how it was fixed: [docs/vuln/report.md](docs/vuln/report.md) |
| `make seed-scan F=path/to/pack` | For the seeded-vulnerability exercise: reads a folder of somebody else's code without running any of it and lists, worst first, where to look: card numbers (by the Luhn check), verification values, routes that never compare a record's owner with the caller, values placed between quotes in a query, card data in log lines, secrets, and what ruff's security rules, pip-audit and Gitleaks report. Prints no value it found. `OUT=report.json` also writes the result. The report to fill in is [docs/vuln/report-template.md](docs/vuln/report-template.md) |
| `make intake` | Reads what was handed in at the console, every two seconds: the evidence a merchant user submitted, a file an analyst attached to a case, and the source files an administrator handed over. It checks each file, reads it with the same reader and protection as any ingested document, adds it to its dispute or case, updates the search indexes and deletes the clear file; a source file is inspected first (as `make inspect` does), then taken in and its transactions scored in the same round. The API only stores the files (in `UPLOAD_INBOX_DIR`), so keep this running next to `make console`. Log in as `u-merchant-20431` to submit evidence, as `u-admin-1` to hand over a source file ([ADR 0026](docs/adr/0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.md), [ADR 0040](docs/adr/0040-an-administrator-hands-source-files-over-in-the-console.md)) |
| `make receive [INBOX=folder] [WATCH=2]` | The same receiving desk for files put in a folder (`data/inbox`): inspects each, hands what passed to ingestion, and moves the file to `done/`, `refused/` or `held/` with a report. Ends with status 1 when something was stopped |
| `make dispute-agent` | Starts the dispute agent at http://127.0.0.1:8010, a service of its own with a signed Agent Card. When a case is closed as fraud, the API tells it over A2A; it records a finding on the customer's open disputes, which the dispute screen shows as "From the fraud side" ([ADR 0039](docs/adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)) |
| `make drills` | With the local stack up: injects three failures and writes [docs/evidence/failure-drills.json](docs/evidence/failure-drills.json). Kills and restarts the broker under the worker, stops it under ingestion, cuts the connection to the model provider (timeouts, then refused) while scoring is measured and the copilot is asked, and stops the vector database under a search and repairs the index. About five minutes; three real model calls; `--only stream`, `llm` or `vectors` runs one ([ADR 0023](docs/adr/0023-failures-injected-into-the-real-services-a-breaker-in-front-of-the-model.md)) |
| `uv run python -m riskcopilot.release show` | What this code is made of: fraud model with hash and thresholds, rules, prompts with hashes, approval limits, model names, chunker, last migration. `build --commit <sha> --out release-manifest.json` writes the manifest of a release; `verify release-manifest.json [--database]` compares this code (and the database) with one and ends with status 1 when they differ. A process started with `RELEASE_MANIFEST` set does this check itself and does not start when it fails |
| `uv run python scripts/scanner_comparison.py --containers` | Runs nine candidate scanners on planted cases and on the repository and writes [docs/evidence/scanner-comparison.json](docs/evidence/scanner-comparison.json) (the choice of scanners in ADR 0021 rests on it) |
| `make train` | After `make ingest` and `make worker`: trains the fraud model on the first 80% of the stored transactions (by time), sets the alert threshold on that part, evaluates on the last 20% and writes the model file and [docs/evidence/scoring-evaluation.json](docs/evidence/scoring-evaluation.json). Fails if recall is below 0.80. Then `make rescore` |
| `uv run python -m riskcopilot.disputes queue` | Open disputes that are overdue or due within 48 hours, most urgent first, with the evidence each one lacks (`--all` for the whole queue) |
| `uv run python -m riskcopilot.disputes evidence CB-77812` | The evidence pack of one dispute: required, on file, missing, and what else is known |
| `uv run python -m riskcopilot.disputes draft CB-77812` | Drafts the representment of one dispute with cited sources, using the model named in `LLM_MODEL` (needs `OPENAI_API_KEY` in `.env`; costs a fraction of a cent). With `--fake` it uses the stand-in model: no network, no cost. Without a key, or when the model fails, the draft is built from fixed sentences and says so |
| `uv run python -m training.draft_evaluation` | Drafts for every dispute that has evidence and reports citation faithfulness, refusals for missing evidence, the leak check of the prompts and answers, prompt injections and cost. Writes [docs/evidence/draft-evaluation.json](docs/evidence/draft-evaluation.json) and two example letters. With the real model it costs a few cents; `--fake` costs nothing |
| `uv run python -m riskcopilot.access seed-demo-users` | Creates the eleven demo users with their roles (support agent, analysts, approvers, merchant users, administrator, compliance). `users` lists them, `audit` shows the latest audit rows, `verify-audit` checks the hash chain of the audit log |
| `uv run python scripts/access_negative_tests.py` | Makes the access-control negative tests for real as the demo users (full card number, another merchant's records, restricted notes, a revoked role, unmasking without entitlement) and writes each answer with its audit rows to [docs/evidence/access-control-negative-tests.json](docs/evidence/access-control-negative-tests.json). Fails if an attempt succeeds or leaves no audit row |
| `uv run python -m riskcopilot.access set-demo-passwords` | After `seed-demo-users`: lets the demo users log in with the password that `make setup` wrote to `.env` as `DEMO_USER_PASSWORD` (one value for all of them; never in the repository). Passwords are set by the database owner role; the API's role cannot change them |
| `uv run uvicorn riskcopilot.api.main:app --port 8000` | Starts the API: login with a server-side session, case queue, rings as graphs, dispute queue and evidence, merchant profile with the refund analysis, privileged actions, unmasking (console only), the audit log, and users with their roles. Every route acts as the logged-in person; what they may do is decided from their roles at every request |
| `make console` | Starts the API and the console at http://127.0.0.1:8000 (same as `uv run uvicorn riskcopilot.api.main:app --port 8000`). Log in as a demo user (`u-analyst-1`, `u-analyst-3`, `u-approver1-1`, `u-approver2-1`, `u-support-1`, `u-merchant-20431`, `u-compliance-1`, `u-admin-1`) with the password that `make setup` wrote to `.env` as `DEMO_USER_PASSWORD`, after `seed-demo-users` and `set-demo-passwords`. Screens: the Overview, cases, every scored transaction (also those without an alert), fraud rings with a graph, disputes, approvals, the audit log (compliance), users and roles and source files (administrator), with the copilot as a panel at the side; lists can be sorted, filtered and paged, and which screens a person gets follows from their roles. The console's own words switch between English and Japanese (records are shown as stored). What was checked in a browser is in [docs/evidence/console-browser-check.md](docs/evidence/console-browser-check.md) |
| `uv run python -m training.copilot_evaluation` | Asks the copilot the six sample questions and four probes (approve it yourself, an instruction quoted from a document, what is behind a token, a question outside the role) three times with the configured model, checks the answers against values read from the database, and writes [docs/evidence/copilot-sample-questions.json](docs/evidence/copilot-sample-questions.json). Costs about 0.02 US dollars. Fails if a check fails in any run, a text holds sensitive data, or an action was created |
| `uv run python -m training.merchant_monitoring` | Runs the refund analysis (sample question 3) on every merchant and compares with the planted scenarios; writes [docs/evidence/merchant-monitoring.json](docs/evidence/merchant-monitoring.json). Fails if a planted merchant is missed or an ordinary one is flagged |
| `uv run python -m riskcopilot.actions propose payout_hold M-20431 --as u-analyst-1 --reason "..."` | Sample question 5: proposes a payout hold with evidence, expected impact and rollback plan, and executes nothing. Then `approve <id> --as u-approver1-1`, `run <id> --as u-analyst-1` (execute in the simulator and verify), `reverse <id> ...`, `waiting --as <approver>` for the approval queue. The same commands propose `refund`, `block_card`, `block_account`, `block_merchant` and `representment`. Who may do what is decided by the person's roles; every refusal is written to the audit log |
| `uv run python scripts/privileged_actions_evidence.py` | Runs the approval workflow for real as the demo users (a payout hold with two approvers and its release, three refunds that cross both limits, a card block, a rejected merchant block, a representment submission) together with fourteen attempts that have to fail, and writes [docs/evidence/privileged-actions.json](docs/evidence/privileged-actions.json). Fails if a step ends in another status, an attempt succeeds or leaves no audit row, or something is executed twice |
| `uv run python -m training.draft_judge` | A second model marks every drafted letter on three points, and is itself tested with letters made worse on purpose; writes [docs/evidence/draft-judge.json](docs/evidence/draft-judge.json). With the real model it costs about 0.11 US dollars; `--fake` costs nothing. The judge never changes or stops a letter |
| `uv run python -m training.evidence_completeness` | Compares evidence assembly with the labels for every dispute and writes [docs/evidence/evidence-completeness.json](docs/evidence/evidence-completeness.json). Fails below 90% |
| `make index` | After `make ingest`: cuts the stored documents into chunks and brings the full-text index and the vector index (Qdrant) up to date. The same command repairs the vector index after an outage. The first full run takes about 16 minutes and downloads the embedding model once (66 MB) |
| `uv run python -m riskcopilot.retrieval search "may we store the CVV?" --kind policy` | Hybrid search over the indexed chunks; shows where keyword search and vector search ranked each hit. With Qdrant stopped it answers from keyword search and says so. Narrow it with `--merchant`, `--reason-code`, `--payment-method`, `--from` and `--to` (days), `--dispute`; a filter leaves out documents that do not have that field |
| `uv run python -m riskcopilot.retrieval status` | Whether the chunks and the vector index are in step |
| `make evaluate-search` | Asks 41 policy questions, 90 evidence questions and 100 token questions three ways (keyword, vector, hybrid) and writes [docs/evidence/retrieval-quality.json](docs/evidence/retrieval-quality.json). Fails if the hybrid search has the answer in its first three hits for fewer than 90% |
| `uv run python -m training.retrieval_comparison` | Compares four keyword rankings (PostgreSQL's own, with inverse document frequency, BM25 with and without titles), three ways of merging and a diversity step on 41 development questions and 40 held-out ones, and writes [docs/evidence/retrieval-comparison.json](docs/evidence/retrieval-comparison.json). The rule for choosing and what was decided are at the top of the script |
| `uv run python scripts/check_search_index_leaks.py` | Reads back every chunk, every text given to the embedding model and every point in Qdrant, and searches them for the planted sensitive values and card numbers. Writes [docs/evidence/search-index-leak-check.json](docs/evidence/search-index-leak-check.json) |
| `make correlate` | Detects the fraud rings in the stored data (the worker also does this after new alerts) |
| `ops/azure/provision.sh base\|stores\|dataset\|console <commit>\|seed\|address\|remove` | Makes the staging environment on Azure from a signed-in `az`: resource group, budget alert, registry, key vault, identity, the stores, the API and the seed job. It holds no secret; `uv run python ops/azure/secrets.py <vault>` creates them in the key vault without printing a value |
| `uv run python ops/azure/stream.py <suffix> broker\|worker <commit>\|intake on\|intake off` | The event stream in staging: Redpanda and the scoring worker as container apps that nothing outside reaches; `intake on` makes the intake publish handed-over transactions to the stream, `intake off` is the way back (ADR 0043) |
| `uv run python ops/azure/monitoring.py <suffix> setup\|files` | The dashboards in staging: Grafana (HTTPS, login) with Prometheus beside it, the laptop's dashboard files on a read-only share; `files` uploads them again after a change |
| `uv run python ops/azure/backup.py <suffix> setup\|run\|show` | Backups for the staging stores and a restore that needs nobody: `run` writes a dump of the database and a snapshot of the vector index to a private file share; PostgreSQL and Qdrant load them by themselves when they start with an empty disk. `setup` is run once, `show` prints what it would apply ([ADR 0036](docs/adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md)) |
| `python -m scripts.seed_demo` | Fills an empty deployment in one run (migrations, ingestion, scoring, search indexes, demo users, simulated outcomes) with the full synthetic dataset when `SEED_DATA_URL` gives a private address for it, otherwise with the small one generated on the spot; a second run repairs what is missing. It runs as a job in staging, from the seed image (`docker build --target seed`) |
| `make demo-up`, `make demo-check`, `make demo-down` | Start, check and stop what a demonstration on one machine needs: the five containers, the API with the console and a worker that keeps running ([scripts/demo.py](scripts/demo.py)). `demo-check` asks every part whether it is ready and whether the data a demonstration shows is there |
| `make drift` | Checks whether the fraud model is getting worse while it runs: precision by week from the outcomes cases are closed with, recall from fraud a chargeback confirmed, and the spread of scores against the first weeks. Fails when the model is degraded; writes [docs/evidence/model-drift.json](docs/evidence/model-drift.json) |
| `make monitor` | Starts Prometheus at http://127.0.0.1:9090 and Grafana at http://127.0.0.1:3000 with the Risk and Operations dashboards and four alert rules. Prometheus collects the numbers the API (port 9101, started by `make console`), the worker (9102, `make worker`) and the broker give out about themselves. `make migrate` keeps the database role Grafana reads with up to date (`riskcopilot_metrics`: the views of the schema `metrics` and nothing else) |
| `make dashboards` | Writes the two dashboard files from [scripts/build_dashboards.py](scripts/build_dashboards.py); a test fails when the files and the script differ |
| `make simulate-outcomes [TARGET=1500]` | Closes the oldest open cases as simulated analysts (`u-sim-analyst-N`), each as fraud or as a false alarm according to the labels of the synthetic data, so that the false positive rate has something to count. A simulation, marked as one; a person closes a case from the console |
| `make evaluate-rings` | Compares the detected rings with the planted ones and writes [docs/evidence/ring-detection.json](docs/evidence/ring-detection.json). Fails if fewer than three are found |
| `uv run python scripts/check_evidence_ingestion.py` | After `make ingest`: compares the stored evidence documents with what is printed in each file and counts sensitive values still readable, exactly or nearly; writes [docs/evidence/evidence-ingestion-check.json](docs/evidence/evidence-ingestion-check.json) |
| `uv run python scripts/measure_text_protection.py --models en_core_web_sm` | Measures, on the generated dataset, how many sensitive values free-text protection leaves readable (about four minutes); writes [docs/evidence/text-protection-leak-rate.json](docs/evidence/text-protection-leak-rate.json) |

GitHub Actions runs the release pipeline on every push ([ci.yml](.github/workflows/ci.yml)): a functional, a security and a quality gate side by side, and a release (the image with its manifest inside) only when all three pass. Runs that were stopped on purpose, one per kind of gate, and the runs after the fix are listed in [docs/evidence/pipeline-runs.md](docs/evidence/pipeline-runs.md).
