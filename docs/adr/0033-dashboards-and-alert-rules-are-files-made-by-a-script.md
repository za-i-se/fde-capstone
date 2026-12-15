# ADR 0033: Dashboards and alert rules are files, the dashboards are made by a script, and every query is tested

- Status: Accepted (2026-12-15). Builds on ADR 0032 (where the numbers come from) and ADR 0031 (case outcomes).
- Requirements: OBS-03, OBS-04, DASH-01

## Context

The brief asks for the risk metrics and for an operational dashboard. The numbers exist (ADR 0032). What remained is how they are shown, and how what is shown stays correct while the system changes.

A dashboard built by clicking lives in the tool's own database. It is not reviewed, not versioned with the code it describes, and breaks without notice when a column is renamed.

## Options considered

- **Build in the browser, export the JSON.** Fast once. The file is long, mostly layout, and nobody can tell a deliberate change from an accident in a review.
- **Write the JSON by hand.** The same file, slower.
- **Describe each panel in a few lines and generate the JSON.** Chosen: what matters in a panel is its question and its query.
- **Our own page in the analyst console.** No new tool, but it would have to redo what Grafana has: time ranges, refresh, alert rules.

## Decision

- **Grafana 13.4 beside the application** (`make monitor`), reachable from this machine only. Everything it has comes from files in [ops/grafana](../../ops/grafana): the two data sources, the dashboards, the alert rules. A change made in the browser is not kept.
- **Two dashboards, made by [build_dashboards.py](../../scripts/build_dashboards.py)** from one short description per panel.
  - **Risk** (17 panels): alerts by day, band and reason; false positive rate; releases side by side; open cases by age; cases closed by outcome; dispute win rate; deadlines; rings. All from the views of the schema `metrics`.
  - **Operations** (21 panels): is the API up, is the worker up, events waiting, the wait from event to stored score, API requests and errors by route (Prometheus); model calls, tokens and cost, refusals, security events, ingestion runs (the same views).
- **Colour means something.** A plain count has one calm colour. Red and amber are for numbers with a limit (overdue disputes, the false positive rate, the wait for a score) and for the same things everywhere (fraud, the high band, dead letters).
- **Three alert rules**, each one number against a limit, evaluated every minute.
  1. A dispute is past its response deadline with no response sent.
  2. The P95 wait from an event to its stored score is above two seconds for two minutes.
  3. The newest release raises alerts at twice the share of the release before it. The rule of ADR 0029 is also a view (`metrics.release_health`, migration 0020), so that Grafana asks the database and does not copy the arithmetic.
- **Grafana calls nothing outside this machine**: no usage statistics, no update checks, no plugin downloads, no gravatar, no public dashboards. Nobody gets in without logging in; the admin password is generated into `.env`.
- **Tests keep it true.**
  - The dashboard files must be exactly what the script writes.
  - Every SQL query of every panel is run as the role Grafana reads with.
  - Every alert rule's query returns one number for that role, or names series that exist.
  - The view of the release check gives the verdict of the Python check on the same data.

## Checked (2026-12-15)

- Grafana loaded both data sources, both dashboards and the three rules from the files.
- All 38 panels were queried through Grafana itself: no error.
- In the browser, as a viewer made for the check and removed afterwards: both dashboards drawn, with the worker's run of 60,000 events visible (about 1,000 stored a second at the peak, 60,000 waiting and cleared in about a minute).
- The rules evaluate: the deadline rule fires (40 disputes are overdue at the application's clock), the other two are quiet.
- The test of the release view found a mistake in its first version (a single release was called unhealthy); it was corrected before the view was used.

![The Risk dashboard](../images/dashboard-risk.jpg)

![The Operations dashboard](../images/dashboard-operations.jpg)

## Trade-offs

- **One more tool to run**, under the AGPL licence; it is used unchanged, as a separate service.
- **The rules send no message.** No contact point is set; their state is under Alerting in Grafana.
- **The Risk dashboard looks back sixty days** to reach the demo data of November; with live data a day or a week is the natural range.
- **The script follows Grafana's file format**, which changes between major versions; the image is pinned.

## Where in the code

- [scripts/build_dashboards.py](../../scripts/build_dashboards.py); [ops/grafana/dashboards](../../ops/grafana/dashboards) (`risk.json`, `operations.json`)
- [ops/grafana/provisioning](../../ops/grafana/provisioning): `datasources/datasources.yml`, `dashboards/dashboards.yml`, `alerting/rules.yml`
- [compose.yaml](../../compose.yaml) (`grafana`, `prometheus`), [Makefile](../../Makefile) (`monitor`, `dashboards`)
- [src/riskcopilot/db/migrations/0020_release_health_view.sql](../../src/riskcopilot/db/migrations/0020_release_health_view.sql)
- [tests/monitoring/test_metrics.py](../../tests/monitoring/test_metrics.py)
