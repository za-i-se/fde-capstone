# ADR 0029: A bad release is found by its share of alerts, rolled back by starting the previous manifest, and repaired by computing again what it scored; every score names its rules

- Status: Accepted (2026-12-15). Extends ADR 0012, ADR 0013 and ADR 0021.
- Requirements: DRILL-01 to DRILL-06, NFR-21, CICD-08

## Context

The brief asks for a drill: a bad release reaches production ("a fraud model or rule update that doubles false positives"), is detected, rolled back to the last good version of code, model and rules, the affected transactions and cases are identified and reprocessed, the recovery is verified, and a short postmortem is written. Rollback within 15 minutes, with verification.

ADR 0021 made a release a manifest of its parts, which a process checks at start. Three things were missing to carry out the drill:

- **A score named its model and not its rules.** A release that changed only a rule left no trace in the scores, so its transactions could not be found. The manifest's own description said they could.
- **Nothing compared a release at work with the one before.**
- **Scoring again meant scoring everything again**, from the first transaction.

And one question had to be answered honestly: how does a release that doubles false alerts get past a quality gate that measures precision?

## Options considered

**The bad release.**
- A typo in a rule's number. Tried: the unit test that pins the number fails, so the functional gate stops it. Not a release that reaches production.
- A lower alert threshold. It moves precision on the labelled dataset, and the quality gate stops it (shown in the gate demonstrations of ADR 0021).
- A deliberate, reviewed rule change whose harm is on traffic the labelled dataset does not hold. Chosen: the rule "same customer, same amount again" widened from 10 to 60 minutes, with its unit test. On the labelled dataset recall and precision stay at 0.82 and 0.45. On a sale day (good customers buying the same-priced item twice within the hour) it alerts on every second purchase: 400 of 800, against none before.

**Detection.** A fixed alert budget per day; a comparison with the release before; a canary share of traffic. The comparison needs nothing but the scores once they name their release, and it is the brief's own measure ("doubles").

**Repair.** Score everything again (the existing `rescore`), or only what the bad release scored.

**Verification.** Counts that look right again, or equality with a control.

## Decision

- **Every score is stored with the rules version** next to the model version (migration 0016). The rules version is the same name the manifest carries.
- **A health check compares the release that scored last with the one before** ([releases.py](../../src/riskcopilot/monitoring/releases.py)): the share of alerts among each one's newest 2,000 scores. Unhealthy when the newest has scored at least 200 and its share is twice the other's or more.
- **Rolling back is starting the previous release**: the previous commit's code with the manifest the pipeline built for it. The worker's own check at start says whether it is that release. The worker's topic became a setting so that a drill runs the real entry point.
- **The repair computes again only what the bad release scored** (`rescore --scored-by`, [rescore.py](../../src/riskcopilot/scoring/rescore.py)). Those scores and their alerts are removed; all stored transactions pass the scorer in time order, and only the ones without a score get one. The cases that gained or lost an alert are counted anew from the alerts they hold; a case left with none is removed unless a person has worked on it.
- **The recovery is verified against a control**: a second database in which the same traffic was scored by the good release alone. Scores, alerts, cases and rings must be equal row by row.
- **The drill is a command** ([release_drill.py](../../scripts/release_drill.py)) that takes two commits, fetches the manifests the pipeline built for them, and records every step with its time.
- **Two things the drill found are fixed**: the quality gate now scores a sale day of good purchases (at most 5% may alert), and a terminated worker leaves its consumer group.

## Checked (2026-12-15)

- The bad release passed all three gates and was built as a release: [run 49445496469](https://github.com/za-i-se/fde-capstone/actions/runs/49445496469) (commit `786dc6f`, branch `gate-demo/bad-release`). The good release: [run 49445042817](https://github.com/za-i-se/fde-capstone/actions/runs/49445042817) (commit `a8fc0b0`).
- The drill with those two manifests ([bad-release-drill.json](../evidence/bad-release-drill.json), [postmortem](../postmortems/2026-12-15-rule-change-alerts-on-good-customers-on-a-sale-day.md)): detected 6.2 seconds after the deployment; the good release scored again 0.4 seconds after that; 312 transactions computed again in 0.5 seconds (112 alerts removed, 34 raised again, 39 cases removed); 8,000 scores, 1,380 alerts, 700 cases and 5 rings equal to the control; 587 alerts on fraud before and after; from detection to verified 16.6 seconds against a limit of 900.
- The bad code started with the good manifest refused to start and named the rules as the difference.
- Tests: every score names its rules; the health check with one release, with a release that alerts twice as often, with one that alerts as often, and with too few scores; the repair gives back exactly the scores, alerts and cases from before a simulated bad release and removes the cases it alone opened, but keeps one that has an assignee; a worker ended with SIGTERM exits cleanly and the next reads at once on the real broker ([test_releases.py](../../tests/monitoring/test_releases.py), [test_cases.py](../../tests/correlation/test_cases.py), [test_transactions.py](../../tests/ingestion/test_transactions.py)).
- After the sale day was added to the quality gate, the same rule change is stopped there: with the widened rule, 400 of the 800 sale purchases raise an alert (limit 5%). The pipeline stopped it: [run 49449578168](https://github.com/za-i-se/fde-capstone/actions/runs/49449578168) (commit `7994f09`, branch `gate-demo/bad-release-stopped`): the quality gate failed on the sale day with "400 of 800 alerted", its other 13 tests and the functional and security gates passed, and no release was built. The commit that added the check passed and was released: [run 49449405347](https://github.com/za-i-se/fde-capstone/actions/runs/49449405347) (`cd3ce72`).

## Trade-offs

- **The drill runs processes, not containers.** The code of each release is the commit's files in a folder, started with the pipeline's manifest; the check at start is the one a container makes. The images themselves are checked by the pipeline when it builds them.
- **Sixteen seconds is the time on 8,000 transactions.** The repair replays the whole history to rebuild what the scorer knew, which is seconds here and far too long for a day of 25 million. At that size it has to start from a saved state near the first affected transaction; that is not built.
- **The health check sees a release that alerts more, not one that alerts less.** A release that misses fraud lowers the share, and this check stays quiet.
- **It is asked, it does not watch.** The drill asks every second. A schedule and a page are open actions of the postmortem.
- **A release is judged after 200 scored transactions.** Seconds on a sale day, minutes in a quiet hour.
- **Removing an alert does not undo what a person did because of it.** Such a case is kept; the action on it stays for a person to reverse.
- **One scenario.** A masking regression, the brief's other example, is covered by the security gate's demonstration (ADR 0021), not by a drill.

## Where in the code

- [src/riskcopilot/db/migrations/0016_scores_say_which_rules.sql](../../src/riskcopilot/db/migrations/0016_scores_say_which_rules.sql); [src/riskcopilot/scoring/history.py](../../src/riskcopilot/scoring/history.py): `save_score`, `running_rules`
- [src/riskcopilot/monitoring/releases.py](../../src/riskcopilot/monitoring/releases.py): `alert_shares`, `health`
- [src/riskcopilot/scoring/rescore.py](../../src/riskcopilot/scoring/rescore.py): `rescore_release`
- [src/riskcopilot/worker.py](../../src/riskcopilot/worker.py): `stop_cleanly`, the topic from the settings
- [scripts/release_drill.py](../../scripts/release_drill.py); [datagen/sale_day.py](../../datagen/sale_day.py)
- [src/riskcopilot/release/gates.py](../../src/riskcopilot/release/gates.py): `SALE_DAY_ALERTS_MAX`; [tests/quality/test_quality_gate.py](../../tests/quality/test_quality_gate.py)
- [Makefile](../../Makefile): `drill-release`
