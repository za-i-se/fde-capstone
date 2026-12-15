# Postmortem: a rule change that passed every gate raised alerts on good customers on a sale day

- Date of the drill: 2026-12-15. This was a drill on a throwaway database, not an incident; it is written the way an incident would be.
- Numbers: [bad-release-drill.json](../evidence/bad-release-drill.json). How it is run: `make drill-release GOOD=<commit> BAD=<commit>` ([release_drill.py](../../scripts/release_drill.py)). Decisions: [ADR 0029](../adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md).
- Written without blame: the change was reasonable, reviewed, and tested. The question is why nothing stopped it.

## Summary

A release widened the rule "the same customer sent the same amount again" from 10 minutes to 60. It passed the functional, security and quality gates and was built as a release. On a sale day it raised a high alert on every good customer's second purchase at the same price. The health check of the running release noticed 6 seconds after the deployment. The previous release was started again and scored within half a second. The 312 transactions the bad release had scored were found by the rules version in their scores and computed again; afterwards every score, alert, case and ring equalled those of a database in which the bad release had never run.

## Impact

| | |
|---|---|
| Transactions scored by the bad release | 312 |
| Alerts it raised | 112, of them 81 in the highest band |
| Of them on good customers' sale purchases (false by construction) | 78 |
| Cases that got one of its alerts | 110, of them 46 opened by it alone |
| Fraud missed because of it | none: 587 alerts on fraudulent transactions before and after the repair |
| Customers blocked | none: an alert opens a case for an analyst and holds nothing by itself |

Had it run for the whole sale day, every second sale purchase would have been a high alert: 400 of 800 in the drill's traffic, against none with the rules before.

## Timeline

Seconds from the deployment of the bad release.

| At | What happened |
|---|---|
| before | The good release (`a8fc0b0`) scores 6,000 ordinary transactions and the first 800 of the sale day. 17.6% of its newest 2,000 raise an alert. |
| before | The bad code is started once with the good release's manifest. It refuses to start: "the manifest says 'rules-064a0cdd', this code has 'rules-ce406e65'". |
| 0 | The bad release (`786dc6f`) is deployed with its own manifest, which the pipeline built after all three gates passed. |
| 6.2 | The health check says unhealthy: "the newest release raises alerts on 35.8% of its transactions, the release before on 17.6%". The bad release has scored 310 transactions by then. |
| 6.6 | Rolled back: the bad worker is stopped, the good release is started with its manifest and has scored again (0.4 seconds). |
| 6.6 to 22 | The rest of the sale day's traffic is scored by the good release. Nothing is done about the repair in this time; the drill waits for the traffic to end so that the comparison below is complete. |
| +0.5 | Repair: the 312 transactions are computed again by the good release's code. 112 alerts are removed and 34 come back (the good rules raise them too); 39 cases are removed, 110 are counted anew. |
| +0.1 | Verified: 8,000 scores, 1,380 alerts, 700 cases and 5 rings equal the control database, row by row. No alert is left on a sale purchase. The health check is healthy. |

From detection to verified: 16.6 seconds, of which 15.4 were the wait for the traffic. The limit is 15 minutes.

## Why it happened

The change itself was deliberate. A customer had been charged twice 40 minutes apart and nothing was raised; ten minutes looked too short, so the window became an hour, and the unit test that pins the number was changed with it.

Why no gate stopped it:

- **The functional gate** tests that the rule does what its number says. It did.
- **The quality gate** measures recall and precision on the labelled dataset. They stayed at 0.82 and 0.45 (limits 0.80 and 0.40): on ordinary days almost nobody sends the same amount twice within the hour. The labelled dataset has no sale day, and on a sale day good customers do exactly that.

So the gates answered the question they were asked. The missing question was "what does this do on the kind of day the brief names as the peak".

A plain mistake of the same kind (a typo that makes the window 100 minutes) does not get this far: the unit test that pins the number fails in the functional gate. A change that is meant, and wrong, is the dangerous one.

## What went well

- **The release could be named.** Every score says which model and which rules made it, so the health check could compare the new release with the one before, and the repair could find exactly what the bad release had scored. (The rules version was added to the scores as the first step of this drill: before, a release that changed only a rule could not be traced.)
- **The rollback was a start of the previous release, checked by itself.** The worker compared its code with the manifest and would not have started with the wrong one, which the drill tried.
- **The repair could be proven**, not just believed: a second database with the same traffic and only the good release is the answer sheet.
- **No fraud alert was lost** by the repair, and cases that people might have worked on are kept by rule.

## What went badly

- **The first run of the drill took 45 seconds longer at each change of release.** A worker that was terminated did not leave its consumer group; the broker kept its partition for 45 seconds, and the next worker scored nothing in that time. At 290 transactions a second that is 13,000 transactions waiting.
- **The health check runs when somebody asks.** In the drill a script asked every second. Nothing in the system asks by itself, and nothing pages anybody.
- **Six seconds were enough only because the sale traffic was dense.** The check judges a release after 200 scored transactions; in a quiet hour that is minutes, not seconds.
- **An alert is not undone by removing it.** If an analyst had proposed a hold on one of the 46 cases the bad release opened, the case would be kept and the hold would still be there for a person to reverse.

## Where we were lucky

- The bad release changed a rule, and a rule alerts in the highest band, loudly. A change that lowered scores, so that fraud is missed, would not move the share of alerts up; this check would not see it.
- One worker scored everything. With several, a release would arrive on one after the other, and the comparison would have to be made per worker.

## Actions

| | Action | State |
|---|---|---|
| 1 | The quality gate scores a sale day of good purchases and allows at most 5% of them to raise an alert ([gates.py](../../src/riskcopilot/release/gates.py), [test_quality_gate.py](../../tests/quality/test_quality_gate.py), [sale_day.py](../../datagen/sale_day.py)) | Done. The same change is now stopped by the quality gate, with "400 of 800 alerted": [run 49449578168](https://github.com/za-i-se/fde-capstone/actions/runs/49449578168); no release was built |
| 2 | The worker leaves its consumer group when it is terminated ([worker.py](../../src/riskcopilot/worker.py), `stop_cleanly`) | Done, with a test on the real broker |
| 3 | Run the health check on a schedule and page on "unhealthy" | Open |
| 4 | Let a new release score a small share of the traffic first and compare before it takes all of it | Open (design) |
| 5 | List the actions people took on cases that a rolled-back release opened, for review | Open |
| 6 | A health check for the other direction: a release that raises far fewer alerts than the one before | Open |
| 7 | After every incident, add its traffic to the labelled data of the quality gate, as in action 1 | Open (a habit, not code) |
