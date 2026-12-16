# ADR 0021: A release is a manifest of its parts; three gates run side by side and a release is built only when all pass; the scanners were chosen by running the candidates

- Status: Accepted (2026-12-14)
- Requirements: CICD-01 to CICD-10, MD-03, DRILL-03, NFR-21, EVAL-01 to EVAL-05

## Context

The brief asks for "CI/CD with gated promotion from build to staging only when all gates pass": a functional gate, a security gate ("static analysis, dependency scan, secret scan, card-data leakage tests, access-control negative tests") and a quality gate ("precision/recall, ring-detection accuracy and citation faithfulness thresholds"), with "one intentionally blocked run for each gate category". It also asks for a rollback of "code, model and rules to the last known good version" within 15 minutes.

Until this step the pipeline was one job that ran everything. Nothing said what "a version" is: the fraud model is a file, the thresholds are in that file, the rules are code, the prompts are text in code, the approval limits are a row in the database. A commit names all of them only by accident.

## Options considered

**What a release is**: the commit alone; the commit plus an image tag; or a manifest that names every part that decides behaviour, by version and hash.

**How the gates run**: one job after another; or three jobs side by side with a fourth that needs all three.

**Which tests belong to which gate**: a marker written in every test file; one rule in one place, by where a test is and what it is called; or separate folders.

**What the quality gate measures in CI**, where the full dataset is not available (it needs a download): nothing (trust the reports in the repository); the reports only; or the small dataset measured in CI plus a check that the full-dataset reports belong to this release.

**Which scanners**: for static analysis ruff's security rules, Bandit or Semgrep; for dependencies pip-audit, OSV-Scanner or Trivy; for secrets Gitleaks, detect-secrets or TruffleHog.

## Decision

- **A release is a manifest** ([manifest.py](../../src/riskcopilot/release/manifest.py)): the fraud model (version, hash of the file, thresholds), the rules (a name computed from their codes, numbers and the rule score), both prompts (version and hash of the text), the approval limits, the language model, the embedding model, the chunker, the last migration. Nothing in it is a secret.
- **A process checks itself against its manifest at start and does not start when they differ.** The API compares everything; the worker compares only what scoring runs on (model, rules, migrations) and still loads no language-model code. Without a manifest (a developer's machine, a test) there is no check. `/health` says which release is running.
- **Three gates side by side, then the release.** The release job needs all three, runs only on the two release branches, writes the manifest with the address of the run that passed each gate, builds the image with the manifest inside, and runs the image's own check against it.
- **One rule in one place assigns every test to a gate** ([tests/conftest.py](../../tests/conftest.py)): by folder (protection, access, console, log safety, untrusted text) and by name (planted, leak, injection, card number, refusal, denial, unmask, protection, what goes to the model) to security; the quality folder and the training tests to quality; everything else to functional. No test is outside every gate: 320 functional, 212 security, 13 quality.
- **The quality gate measures on the small dataset and checks the full-dataset reports** ([test_quality_gate.py](../../tests/quality/test_quality_gate.py), thresholds in [gates.py](../../src/riskcopilot/release/gates.py)). Measured in CI with the model, rules and thresholds as shipped: recall and precision of the alerts, the planted rings, the judgement of evidence, backed claims. Read from the repository: the reports of the full dataset must carry this release's model version, thresholds, prompt version and language model, and meet the thresholds. So a changed model whose full evaluation was not run again does not pass.
- **Scanners: ruff's security rules (already in place), pip-audit, and Gitleaks with one rule of our own**, chosen from the run below.
- **The secret scan reads the history of the commit that is being released, not of every branch.** The first version read every branch, and a branch that held a made-up password on purpose stopped the security gate of three other branches (see the stopped runs). A gate judges the release in front of it; a secret on another branch is stopped by that branch's own run.

## Measured (2026-12-14)

**The candidates** were run on GitHub's runner on planted cases and on the repository ([scanner_comparison.py](../../scripts/scanner_comparison.py), [scanner-comparison.json](../evidence/scanner-comparison.json)). Planted: eight pieces of insecure code, five old packages with published vulnerabilities, five made-up secrets.

| Kind | Tool | Planted cases found | Findings in the repository | Seconds (planted, repository) |
|---|---|---|---|---|
| Static analysis | ruff, security rules | 8 of 8 | 0 | 0.1, 0.1 |
| | Bandit | 8 of 8 | 8 | 0.3, 0.6 |
| | Semgrep (pack `p/python`) | 2 of 8 | 1 | 2.4, 4.9 |
| Dependencies | pip-audit | 5 of 5 | 0 | 0.7, 2.1 |
| | OSV-Scanner | 5 of 5 | 0 | 16.2, 0.7 |
| | Trivy | 5 of 5 | 0 | 31.2, 25.0 |
| Secrets | Gitleaks | 4 of 5 | 6, then 0 with the allowlist | 2.0, 1.5 |
| | Gitleaks with our rule | 5 of 5 | 0 | 0.5, 2.0 |
| | detect-secrets | 4 of 5 | 22 | 0.3, 7.4 |
| | TruffleHog | 0 of 5 | 0 | 4.9, 1.9 |

What decided each choice:

- **Static analysis: ruff.** Bandit found the same eight; its eight findings in the repository are the eight queries ruff's same rule had already raised and that were reviewed (fixed column names, marked where they are). Adding Bandit would add a second way of marking the same lines and nothing else. Semgrep's general Python pack found two of the eight and reported one line that logs a count as a disclosure of a credential.
- **Dependencies: pip-audit.** All three found all five. pip-audit needs no container and was the fastest on the 116 locked packages of the repository.
- **Secrets: Gitleaks.** It and detect-secrets each missed one made-up secret (Gitleaks the quoted password, detect-secrets the gateway key in the dataset's own format), and detect-secrets reported 22 made-up values in test fixtures against 6. One rule for quoted passwords closed Gitleaks' gap. TruffleHog found none: it looks for the credentials of known services and checks them against the service, and the planted secrets are deliberately not in any real service's format.

**The gates on the small dataset** (the shipped model, rules and thresholds):

| Measure | Threshold | Small dataset, in CI | Full dataset, report in the repository |
|---|---|---|---|
| Recall of the alerts | 0.80 (the brief) | 0.82 | 0.92 |
| Precision of the alerts | 0.40 (a floor against regressions) | 0.45 | 0.71 |
| Planted rings found, false rings | 3 of 5, 0 | 5 of 5, 0 | 5 of 5, 0 |
| Evidence judged as labelled | 0.90 | 1.00 (19 of 19 disputes with evidence) | 1.00 (94 of 94) |
| Claims of drafted letters backed by their sources | 1.00 | 1.00 (stand-in model) | reported as passed (real model) |

## Trade-offs

- **The numbers on the small dataset are lower** than on the full one, because its base transactions are a stand-in for the public dataset. The recall threshold of 0.80 is met with little room (0.82). A change that costs two points of recall on the small dataset stops the release, also when the full dataset would still be well above.
- **The precision threshold is ours**, set below what the shipped model reaches on the small dataset. The brief gives a number only for recall.
- **The check of the full-dataset reports is a check of files.** It shows that the reports carry this release's versions; it cannot show that they were produced honestly. Running the full evaluation in CI would need the public dataset there.
- **Backed claims are measured in CI with a stand-in model**, which measures the checking around the model. The real model's result is in its report.
- **The planted cases are few and chosen by us** (eight, five, five). They show what each tool does with these cases, not how good it is in general. Semgrep with other rule packs, or TruffleHog on real provider keys, would look different.
- **Gitleaks runs from a container image**, pinned by version; the other two scanners need none.
- **A secret that sits only on a branch nobody releases from is not seen by the gate of the release branch.** It is seen when that branch is pushed. A scheduled scan of all branches would close the gap and is not built.
- **The image is built but not yet pushed to a registry or deployed.** The promotion to staging is designed (the release job is where it will happen) and waits for the decision on deployment.
- **The manifest does not cover the data.** Which dataset and which search index a release runs on is not in it.

## Where in the code

- [src/riskcopilot/release/manifest.py](../../src/riskcopilot/release/manifest.py): `components`, `build`, `differences`, `database_differences`, `check_at_startup`
- [src/riskcopilot/release/__main__.py](../../src/riskcopilot/release/__main__.py): `show`, `build`, `verify`
- [src/riskcopilot/release/gates.py](../../src/riskcopilot/release/gates.py): the thresholds of the quality gate
- [src/riskcopilot/api/main.py](../../src/riskcopilot/api/main.py), [src/riskcopilot/worker.py](../../src/riskcopilot/worker.py): the check at start
- [.github/workflows/ci.yml](../../.github/workflows/ci.yml): the three gates and the release job; [.github/actions/setup/action.yml](../../.github/actions/setup/action.yml): what every gate needs
- [tests/conftest.py](../../tests/conftest.py): `pytest_collection_modifyitems`, which test belongs to which gate
- [tests/quality/test_quality_gate.py](../../tests/quality/test_quality_gate.py), [tests/release/test_manifest.py](../../tests/release/test_manifest.py)
- [.gitleaks.toml](../../.gitleaks.toml), [Makefile](../../Makefile) (`scan-dependencies`, `scan-secrets`), [Dockerfile](../../Dockerfile) (the manifest inside the image)
- [scripts/attack_pack_evidence.py](../../scripts/attack_pack_evidence.py): the hostile files, the last step of the security gate (added 2026-12-16; [report.md](../vuln/report.md))
- [scripts/scanner_comparison.py](../../scripts/scanner_comparison.py), [.github/workflows/scanner-comparison.yml](../../.github/workflows/scanner-comparison.yml)
