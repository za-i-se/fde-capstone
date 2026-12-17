# ADR 0031: A case is closed with an outcome, by the database, and what a person judged is not computed again

- Status: Accepted (2026-12-15)
- Requirements: OBS-03 (false positive rate), FBK-01 (the decisions training needs)

## Context

The brief asks for the false positive rate among the risk metrics. Nothing recorded whether an alert was right: every case stayed open, and no code closed one. The numbers that could be shown instead (the share of transactions alerted, the alerts with a fraud chargeback) are not the false positive rate.

## Options considered

- **A status on each alert**, set alert by alert. Analysts work a customer's alerts together, as one case; judging 12,000 alerts one by one is not how the work is done.
- **An outcome on the case**, given when it is closed. Chosen.
- **Take the outcome from chargebacks.** They arrive weeks later, exist only for fraud that the customer disputes, and say nothing about a false alarm.

## Decision

- **A case is closed as `fraud` or as `false_alarm`.** The case keeps the outcome, when it was closed and by whom (migration 0018). A constraint holds the three together with the status: a case is closed exactly when it has all three.
- **The database closes it, not the application.** The application's role has no right to change the status or the outcome. It calls the function `close_case`, which closes the case and its alerts and writes the audit row in one transaction, and only for the person the case is assigned to, while it is open.
- **A closed case does not move.** A trigger refuses every later change and every deletion, whoever asks, with one exception: the ring it belongs to, which correlation keeps up to date. There is no way to open it again.
- **The customer's next alert opens a new case.** "One open case per customer" looks at open cases only.
- **What a person judged is not computed again.** Scoring everything again, or one release's scores after a rollback, leaves the scores and alerts of closed cases as they are; those transactions only add to the history. A false alarm that a bad release raised stays on record as that release's false alarm.
- **False positive rate** = alerts in cases closed as a false alarm, divided by alerts in all closed cases.
- **The console** shows the two buttons to the assignee only, asks once before closing, and has a list of closed cases.

### Outcomes for the demo data are simulated

No analyst works the synthetic cases, so a script closes the oldest open ones ([simulated_outcomes.py](../../training/simulated_outcomes.py), `make simulate-outcomes`).

- It closes as users named `u-sim-analyst-N`, never as a user a person logs in as, so every number counted from outcomes can say how much of it is simulated.
- It decides from the ground truth of the synthetic data: `fraud` if one of the case's alerted transactions is fraud there. A simulated analyst is always right.
- It goes through the same door as a person (take the case, then `close_case`), and both steps are in the audit log.
- The application still never reads the labels; the script lives with the evaluation scripts.

## Checked (2026-12-15)

- The assignee closes a case: outcome, time and person are on the case, its alerts are closed, one audit row; the customer's next alert opens a new case.
- Refused, with the case left open and an audit row: a case nobody took, another person's case, a role without case work, an unknown outcome, an unknown case, closing twice.
- The application's role cannot set the status, the outcome or an alert's status itself; the function called for somebody else's case refuses.
- Even the owner of the tables cannot change or delete a closed case, or close one without an outcome; the ring can still change.
- After a rescore of one release and of everything: the closed case's alerts, their scores and its numbers are as before; everything else is computed anew; the customer has one case.
- Through the API: 403 before taking the case and when closing twice, 422 for another outcome, 200 for the assignee; the case leaves the open list and is in the closed one.
- In the browser, as the demo analyst: the buttons appear only after taking the case, the first press asks, the second closes, and the case shows its outcome.
- On the development data the simulation closed 1,500 cases in under two minutes: 994 as fraud, 506 as a false alarm; 654 of their 4,381 alerts were in false alarms (14.9%).

## Trade-offs

- **A wrong press cannot be undone.** Opening a case again is not built; the console asks once before closing.
- **The outcome is one of two.** "Could not tell" does not exist; such a case stays open.
- **One outcome for all alerts of a case.** A case with one real fraud and three harmless alerts counts four alerts as right. Changed on 2026-12-18: closing as fraud sets payments apart as not fraud, and each alert has its own outcome ([ADR 0046](0046-an-alert-gets-its-own-outcome-when-its-case-is-closed.md)).
- **The rate depends on which cases are closed.** Oldest first is not a random sample of all alerts.
- **The demo's rate comes from a simulation that is never wrong.** It shows the pipeline from decision to number, not how well analysts decide.
- **The owner of the tables can still switch a trigger off.** The rule holds against the application's role and against plain statements, not against whoever administers the database.

## Where in the code

- [src/riskcopilot/db/migrations/0018_case_outcome.sql](../../src/riskcopilot/db/migrations/0018_case_outcome.sql): the columns, `close_case`, the trigger
- [src/riskcopilot/access/notes.py](../../src/riskcopilot/access/notes.py): `close_case`; [views.py](../../src/riskcopilot/access/views.py): `list_cases`, `case_summary`, `get_case`
- [src/riskcopilot/api/routes.py](../../src/riskcopilot/api/routes.py): `POST /cases/{case_id}/close`; [cases.js](../../src/riskcopilot/console/static/js/cases.js): `closeButtons`
- [src/riskcopilot/scoring/rescore.py](../../src/riskcopilot/scoring/rescore.py): `_JUDGED`, `rescore`, `rescore_release`
- [training/simulated_outcomes.py](../../training/simulated_outcomes.py); [docs/evidence/simulated-outcomes.json](../evidence/simulated-outcomes.json)
- [tests/access/test_access.py](../../tests/access/test_access.py), [tests/correlation/test_cases.py](../../tests/correlation/test_cases.py), [tests/api/test_api.py](../../tests/api/test_api.py)
