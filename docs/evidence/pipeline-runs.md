# Release pipeline: runs that were stopped on purpose, and the runs after the fix

- Date: 2026-12-14. Repository `za-i-se/fde-capstone` (private), workflow [ci.yml](../../.github/workflows/ci.yml).
- The pipeline has three gates that run side by side (functional, security, quality) and a fourth job, "Build the release", that needs all three. When a gate fails, the release job is skipped: no image and no manifest are built.
- Each change below was made on a branch of its own (`gate-demo/…`), one deliberate mistake per branch, and pushed. The links need access to the repository.

## One stopped run for each kind of gate, then the fix and a passing run

| Gate | The deliberate mistake | Stopped run | What stopped it | Other gates | Release job | Fix | Run after the fix |
|---|---|---|---|---|---|---|---|
| Functional | Escalation window of 24 hours instead of 48 (policy POL-002) in `disputes/deadlines.py` | [49216639624](https://github.com/za-i-se/fde-capstone/actions/runs/49216639624) | 4 of 320 functional tests: the bucket of a deadline, the window stated by the policy, the queue against the labels, "which disputes miss their deadline within 48 hours" | security passed, quality passed | skipped | the change taken back | [49218533396](https://github.com/za-i-se/fde-capstone/actions/runs/49218533396): all gates passed, release built |
| Security (card data) | A "simpler" card number pattern in `protection/text.py` that sees only 16 digits in a row | [49216643570](https://github.com/za-i-se/fde-capstone/actions/runs/49216643570) | 9 of 212 security tests: card numbers written with spaces or dashes were no longer tokenised; a prompt and an answer with a clear card number reached and left the gateway; a chat message with a card number was stored and sent | functional passed, quality passed | skipped | the change taken back | [49218537632](https://github.com/za-i-se/fde-capstone/actions/runs/49218537632): all gates passed, release built |
| Security (secret) | A settings file `deploy/staging.env` with a made-up database password | [49214843960](https://github.com/za-i-se/fde-capstone/actions/runs/49214843960) | The secret scan: "leaks found: 1" in 45 commits, before any test ran | functional passed, quality passed | skipped | the commit removed from the branch's history (a secret that was pushed stays in the history until it is removed, and must be replaced) | [49216650046](https://github.com/za-i-se/fde-capstone/actions/runs/49216650046): all gates passed, release built |
| Quality | A review threshold of 0.6 instead of 0.15 in the model file | [49216647061](https://github.com/za-i-se/fde-capstone/actions/runs/49216647061) | 2 of 13 quality tests: recall on the small dataset 0.63, below 0.80 (418 alerts for 602 frauds); and the report of the full dataset no longer belongs to this model's thresholds | security passed; functional stopped it too (2 tests: the thresholds of the packaged model must be the policy's) | skipped | the change taken back | [49218545326](https://github.com/za-i-se/fde-capstone/actions/runs/49218545326): all gates passed, release built |

The release branch itself, with the same pipeline: [49216606020](https://github.com/za-i-se/fde-capstone/actions/runs/49216606020) (commit `92cbb8d`): all three gates passed, the image was built with its manifest inside, and the image's own check answered `MATCH`.

## What the first attempt showed

The four mistakes were first pushed against an earlier version of the pipeline, in which the secret scan read the history of every branch. As soon as the branch with the made-up password existed, the security gate of the other three branches failed as well, at the secret scan, before their security tests ran:

| Branch | Run | Security gate |
|---|---|---|
| `gate-demo/functional` | [49214821944](https://github.com/za-i-se/fde-capstone/actions/runs/49214821944) | failed at the secret scan ("leaks found: 1"), although this branch held no secret |
| `gate-demo/security-leak` | [49214839581](https://github.com/za-i-se/fde-capstone/actions/runs/49214839581) | failed at the secret scan, so its nine failing security tests were not reached |
| `gate-demo/quality` | [49214849553](https://github.com/za-i-se/fde-capstone/actions/runs/49214849553) | failed at the secret scan |

The scan now reads the history of the commit that is being released ([Makefile](../../Makefile), `scan-secrets`); the runs in the first table were made after that change. The reasoning and what it leaves open are in [ADR 0021](../adr/0021-release-manifest-three-gates-scanners-chosen-by-measurement.md).

In the same attempt the card-number mistake also failed two tests of the functional gate, which were about what reaches the model and what protection leaves behind. They belong to the security gate and were moved there ([tests/conftest.py](../../tests/conftest.py)).

## Times

| Job | Time on the release branch (run 49216606020) |
|---|---|
| Quality gate | 2.5 minutes |
| Security gate | 7 minutes |
| Functional gate | 10 minutes (6.5 to 12.5 minutes over the runs of this day) |
| Build the release | 1.5 minutes |

From push to release: 12 minutes. Before the split, the single job took about 10 minutes. The gates now run side by side, but the functional gate alone is as long as the old job, so the pipeline did not become faster.
