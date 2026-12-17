# ADR 0046: An alert gets its own outcome when its case is closed

- Status: Accepted (2026-12-18)
- Requirements: OBS-03 (false positive rate), FBK-01 (the decisions training needs), UI-03, NFR-09 (RBAC)

## Context

A case is closed with one outcome, fraud or false alarm ([ADR 0031](0031-a-case-is-closed-with-an-outcome-and-what-was-judged-stays.md)), and every alert of the case was counted with it. A case collects all the alerts of one customer, and a customer who was defrauded also made payments of their own: fraud and good payments sit in the same case. Closing such a case as fraud counted the good payments as fraud, which made precision look better than it was.

## Options considered

| Option | Judged |
|---|---|
| Split the case in two before closing | The analyst does more work for the same fact, and "one open case for each customer" no longer holds |
| A third outcome of the case, "mixed" | Says that something differs, not which payments; the numbers still cannot count them |
| **An outcome on each alert, written when the case is closed** | **Chosen**: one more column, the question is asked once, and the numbers count payments |

## Decision

- **Closing as fraud asks which payments were fraud.** The case's alerts are listed, each ticked as fraud; the analyst unticks a payment that was not. Nothing unticked is the same two presses as before. Closing as a false alarm is unchanged.
- **Each alert stores its outcome** (`alerts.outcome`, migration 0030). Only the database function `close_case` writes it, in the transaction that closes the case; the application role cannot update alerts. Only alerts of that case can be set apart, only in a case closed as fraud, and at least one alert stays fraud: a case with none is a false alarm.
- **The case keeps its own outcome.** A case closed as fraud with payments set apart is still one case closed as fraud. The audit row says how many payments were set apart.
- **The numbers read the alert first.** The views `metrics.alerts` and `metrics.model_quality_by_week` take the alert's outcome, and the case's where the alert has none (a case closed before this change). The Overview, the Grafana panels and the drift check read these views, so precision and the false positive rate are counted by payment everywhere, with one definition.
- **A closed case shows it**: each alert is marked "Fraud" or "Not fraud".

## Checked (2026-12-18)

- In the database: a payment of another case, every payment of the case, and payments set apart in a false alarm are refused and change nothing; then each alert has its outcome, the audit row its count, and the Overview and the weekly view count the payments set apart as false alarms: [test_metrics.py](../../tests/monitoring/test_metrics.py), `test_a_case_closed_as_fraud_sets_payments_apart_and_every_number_counts_each_alert`.
- Through the API: 422, 403, then closed with each alert's outcome on the case: [test_api.py](../../tests/api/test_api.py), `test_a_case_is_closed_as_fraud_with_the_payments_that_were_not_fraud_set_apart`.
- The words in English and Japanese: [cases.test.mjs](../../tests/console/cases.test.mjs).
- On the local console, in both languages: a case of four alerts closed with two set apart; the Overview's judged alerts went from 3,706 fraud and 628 false alarms to 3,708 and 630.

## Where in the code

- [src/riskcopilot/db/migrations/0030_alert_outcome.sql](../../src/riskcopilot/db/migrations/0030_alert_outcome.sql): `alerts.outcome`, `close_case`, the two views
- [src/riskcopilot/access/notes.py](../../src/riskcopilot/access/notes.py): `close_case`
- [src/riskcopilot/access/views.py](../../src/riskcopilot/access/views.py): `get_case` (each alert's `outcome`)
- [src/riskcopilot/api/routes.py](../../src/riskcopilot/api/routes.py), [schemas.py](../../src/riskcopilot/api/schemas.py): `close_case`, `CloseIn.not_fraud`
- [src/riskcopilot/console/static/js/cases.js](../../src/riskcopilot/console/static/js/cases.js): `fraudQuestion`, `closeAsFraudLabel`, `closedText`, `judged`
- [src/riskcopilot/monitoring/overview.py](../../src/riskcopilot/monitoring/overview.py): `risk_overview` (`false_positives`)
