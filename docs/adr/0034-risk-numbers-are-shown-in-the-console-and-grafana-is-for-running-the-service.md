# ADR 0034: The risk numbers are shown in the console to the people who do the work; Grafana is for running the service

- Status: Accepted (2026-12-15). Changes the place of the Risk dashboard of ADR 0033; the numbers and their source (ADR 0032) stay.
- Requirements: OBS-03, DASH-01

## Context

The risk numbers (alert volume, false positive rate, case age, dispute win rate, deadlines at risk) were on a Grafana dashboard only. The people who need them are analysts, approvers and the head of the team. They work in the console and have no account in Grafana, and who may see what is decided by the console's roles.

Grafana is the tool of whoever runs the service: is the API up, how long does a score wait, how many errors.

## Options considered

- **Leave the numbers in Grafana and give the team accounts there.** A second place to log in, with a second list of who may see what.
- **Show them in the console as well, counted from the same views.** Chosen.
- **Move them to the console and delete the Risk dashboard.** The alert rules on overdue disputes and on the health of a release read the same views; the person on call should see what a rule fired on without opening the console.

## Decision

- **The console has an Overview screen** for the last 7, 30 or 90 days: alerts a day by band and by reason, the false positive rate with the outcomes behind it, open cases by age, disputes won and lost, deadlines, and the health of the release that scores now. Tiles link to the case and dispute queues.
- **It is counted from the views of the schema `metrics`**, the ones the Grafana dashboard reads, so a number has one definition. A test runs the console's count and the dashboard's own query for the same days and compares them. What depends on "now" is counted at the application's clock.
- **No permission of its own.** The screen follows what people may read already: whoever reads cases sees the numbers about alerts and cases, and whoever also reads disputes sees the dispute numbers. A support agent reads cases and no disputes, and gets the screen without the dispute part; a merchant user reads neither and is refused. A permission just for this screen was built first and taken out again: it added a rule to keep and decided nothing the existing ones did not.
- **The Risk dashboard in Grafana stays**, as the view of the person running the service next to the alert rules. The Operations dashboard is unchanged.
- **The application's role may read the metrics views** (migration 0021). It could read the tables behind them already.
- **No library for the charts.** Bars and columns are SVG drawn with attributes; the page allows no inline style and loads nothing from elsewhere.

## Checked (2026-12-15)

- The Overview's numbers equal counts made directly on the tables: alerts of the period, closed cases by outcome and their alerts, open cases by age, disputes decided, deadlines as the work queue counts them.
- The console's alert count and win rate equal the results of the Grafana panels' own queries for the same thirty days.
- An analyst gets all numbers through the API; a support agent gets them without the dispute part; a merchant user gets 403 and the refusal is an audit row; a period that is not offered gets 422.
- In the browser, as the demo analyst: 30 days shows 12,158 alerts and 14.5% false positives; 90 days shows 12,515 and 14.9%, the numbers of the Grafana dashboard.

![The console's Overview](../images/console-overview.jpg)

## Trade-offs

- **Two screens show some of the same numbers.** One definition behind both; two layouts to keep.
- **The periods are fixed** (7, 30, 90 days), not a free range.
- **The numbers are for the whole operation**, not per analyst or per merchant.
- **Compliance does not see the screen**, because that role reads the audit log and no cases.

## Where in the code

- [src/riskcopilot/monitoring/overview.py](../../src/riskcopilot/monitoring/overview.py): `risk_overview`
- [src/riskcopilot/api/routes.py](../../src/riskcopilot/api/routes.py): `GET /risk-overview`; [roles.py](../../src/riskcopilot/access/roles.py): `READ_CASES`, `READ_DISPUTES`
- [src/riskcopilot/console/static/js/overview.js](../../src/riskcopilot/console/static/js/overview.js); [console.css](../../src/riskcopilot/console/static/console.css)
- [src/riskcopilot/db/migrations/0021_application_reads_the_metrics_views.sql](../../src/riskcopilot/db/migrations/0021_application_reads_the_metrics_views.sql)
- [tests/monitoring/test_metrics.py](../../tests/monitoring/test_metrics.py), [tests/access/test_access.py](../../tests/access/test_access.py), [tests/api/test_api.py](../../tests/api/test_api.py)
