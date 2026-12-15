# ADR 0035: Model drift is read from three signals: outcomes, confirmed chargebacks and the spread of scores

- Status: Accepted (2026-12-15). Builds on ADR 0031 (case outcomes), ADR 0032 (the metrics views) and ADR 0029 (the health of a release).
- Requirements: DRF-01

## Context

The brief asks for "model drift monitoring for the fraud model with alerts when precision or recall degrade".

The quality gate judges a model before release, on labelled data. In operation there are no labels. The health check of a release (ADR 0029) compares the share of alerts of two releases; it catches a release that goes wrong at once, and only in the direction of more alerts. It does not see a model that slowly gets worse while nothing is released, and it does not see missed fraud.

Until cases were closed with an outcome (ADR 0031) there was nothing to count precision from.

## Options considered

- **Compare the share of alerts with an earlier period.** Already there for releases. It moves when the traffic moves, whether or not the model is wrong.
- **Precision and recall from what happens afterwards.** Chosen: it is what the brief names, and both can be counted now.
- **Only the distribution of inputs** (population stability index per feature). Needs no outcome and tells first, but says that something changed, not that the model got worse. Taken as the third signal, on the score.
- **Label a sample by hand every week.** The truest measure and the dearest; analysts closing cases is that work already being done.

## Decision

- **Precision from outcomes.** Of the alerts raised in a week whose case a person has closed, the share closed as fraud. A week counts from 100 judged alerts. Degraded when the two newest such weeks are both under the gate's floor (0.40), or both 15 points or more under the average of the weeks before.
- **Recall from confirmed chargebacks.** Fraud is confirmed when a dispute of the category `fraud_unauthorised` is lost: the network agreed with the cardholder. Recall is the share of those transactions that had raised an alert, over the four newest weeks that have any, from 100 confirmed. Degraded under the gate's floor (0.80). A dispute that was won is left out: the claim of fraud did not hold.
- **The spread of scores.** Each week's scores over ten equal steps, compared with the first two weeks by the population stability index. Above 0.25 the inputs have moved. This is the signal that does not wait for an outcome.
- **Two weeks in a row, and minimum counts**, so that one thin or odd week does not raise an alarm.
- **One definition.** The weekly numbers and the two floors are views of the schema `metrics` (migration 0022). The console's Overview, the Grafana dashboard with its alert rule, and the check `make drift` read them. A test holds the numbers written in the view against the quality gate's.
- **A check that fails.** `python -m riskcopilot.monitoring.drift` ends with 1 when the model is degraded and says why in a sentence, so that a scheduled run can open a task to retrain.

## Checked (2026-12-15)

- On the development data: precision by week 74.8%, 78.7%, 92.3%, 94.8%, 94.9%, 90.3%; recall 81.5% on 314 confirmed frauds; stability index 0.15 at most. Not degraded.
- Of 873 chargebacks that claimed fraud, 346 were lost; 283 of those had raised an alert. Counting every claim instead would give 67%, because a claim that does not hold is not fraud the model missed.
- The judging on hand-made weeks: steady is healthy; 0.72 and 0.70 after 0.90 is a degradation although both are above the floor; one low week is not; a week with 99 judged alerts is not counted; each of the three signals alone degrades the model and is named in the reason.
- On the test data: with every case closed and every fraud chargeback lost, the views count what the tables hold; with every case closed as a false alarm, the check reports precision under the floor.
- The stability index is 0 for the same spread, under 0.1 for a small change and above 0.25 for a large one or an emptied step.
- In Grafana: the two new panels answer through the reader role; the fourth alert rule evaluates and is quiet. In the console: the section shows "Holding" with the weekly table.

![Model quality in the console](../images/console-model-quality.jpg)

## Trade-offs

- **Precision is only as good as the outcomes.** On the demo data they are simulated; with analysts they carry the analysts' mistakes.
- **Precision is measured on the cases that were closed**, oldest first here; not a random sample of the alerts.
- **Recall waits for disputes to be decided**, weeks after the transaction, and sees only fraud that somebody disputed.
- **The score's spread is one number for all inputs.** Which feature moved is not shown.
- **The Grafana rule covers the two floors.** The drop against earlier weeks and the spread of scores are in the check and in the console.
- **Nothing runs the check on a schedule yet.**

## Where in the code

- [src/riskcopilot/monitoring/drift.py](../../src/riskcopilot/monitoring/drift.py): `weekly_quality`, `score_shift`, `stability_index`, `judge`, `check`
- [src/riskcopilot/db/migrations/0022_model_quality_views.sql](../../src/riskcopilot/db/migrations/0022_model_quality_views.sql): `metrics.model_quality_by_week`, `metrics.model_quality_floor`, `metrics.scores_by_week_and_step`
- [src/riskcopilot/monitoring/overview.py](../../src/riskcopilot/monitoring/overview.py) and [overview.js](../../src/riskcopilot/console/static/js/overview.js): the section in the console
- [scripts/build_dashboards.py](../../scripts/build_dashboards.py) and [rules.yml](../../ops/grafana/provisioning/alerting/rules.yml): the panels and the fourth rule
- [tests/monitoring/test_drift.py](../../tests/monitoring/test_drift.py); [docs/evidence/model-drift.json](../evidence/model-drift.json)
