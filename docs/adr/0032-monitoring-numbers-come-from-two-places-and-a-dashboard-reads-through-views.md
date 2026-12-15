# ADR 0032: Monitoring numbers come from two places, and a dashboard reads the database only through views

- Status: Accepted (2026-12-15)
- Requirements: OBS-03, OBS-04, DASH-01 (this decides where the numbers come from; the dashboards are [ADR 0033](0033-dashboards-and-alert-rules-are-files-made-by-a-script.md))

## Context

The brief asks for risk metrics (alert volume, false positive rate, case age, dispute win rate, deadlines at risk) and an operational dashboard (pipeline health, latency, error rates, token usage and cost).

Two kinds of number are asked for.

- **Business numbers** are facts about stored records: how many alerts, how old the cases are, which disputes are due. They are in PostgreSQL already, and many reach back into the past.
- **Process numbers** are what a process is doing now: how long a request took, how long a transaction waited for its score, how many events are waiting. They are in no table.

## Options considered

| Option | Business numbers | Process numbers | Judged |
|---|---|---|---|
| A. PostgreSQL only | Counted from tables | The processes write a row every ten seconds | One store to secure and deploy. The dashboard is blind when the database is down, and the processes would reimplement what a collector does |
| B. Prometheus only | A program reads the tables and offers the counts to Prometheus | Collected by Prometheus | Three more parts. The past cannot be asked for: the demo data is from November, and Prometheus knows only what it collected since it started |
| **C. Both** | Counted from tables | Collected by Prometheus | **Chosen.** Each number is kept where it already is; no program in between. One more container than A |

## Decision

### Business numbers: a schema of views and a role that reads nothing else

- **The schema `metrics`** (migration 0019) holds views over the tables: when something happened, which kind, how many, how much.
- **No view names a record or a person.** No token, no customer or merchant, no transaction or dispute ID, no user, no free text. A person appears only as a yes or no ("is the case assigned", "closed by a simulated analyst").
- **The role `riskcopilot_metrics`** ([reader.py](../../src/riskcopilot/monitoring/reader.py)) can use that schema and read its views. It has no right on any table, the vault or a privileged function. Its transactions are read-only by default, a statement is given up after five seconds, and it holds five connections at most.
- **Why views and not column rights.** Six of the tables mix harmless and sensitive columns, and two numbers need a join on an identifier (which dispute has a response, which alert sits in which case). A view does the join and gives out only the result.
- **"Now" is the application's clock.** The demo data lives in November 2026. The view `metrics.clock` reads the time the application runs on (`APP_NOW`), written into a table of one row when the role is set up, so deadlines and ages are counted as the application counts them. No date is written into a dashboard.
- **Prices are in one table** (`model_prices`), and the view of the model calls turns tokens into dollars with it. A test compares it with the evaluation scripts.

### Process numbers: each process serves its own, on a port of its own

- **The API** counts every request and its seconds by method, route and status. **The worker** counts every event by what became of it, the alerts, the commits, and the seconds from an event being put on the stream to its commit. Both say which release they run ([metrics.py](../../src/riskcopilot/monitoring/metrics.py)).
- **No value of a record is ever a label.** The route is the one written in the code (`/api/cases/{case_id}`); an address that matches no route is counted as `unmatched`, whatever it was; an unknown method or outcome becomes `other`.
- **A port of its own, off unless asked for** (`METRICS_PORT`): not the port people use, and not in tests. If the port is taken, the process says so and carries on.
- **Events waiting come from the broker**, not from the worker: the length of the topic minus what the consumer group has committed. The number is there when the worker is not, which is when it matters.
- **Prometheus** runs as one container (`make monitor`), keeps seven days or 512 MB, sends nothing out and listens on this machine only.

## Checked (2026-12-15)

- As the reader role: the only relations it has any right on are the 17 views; it can execute no privileged function; reading a table, the vault, the users or the audit log, calling `close_case`, and every write are refused.
- The views have exactly the listed columns; a new column fails the test until it is listed.
- Every row of every view, read as the dashboard would: no token, no identifier, no value with the shape of personal or card data. The tables behind them do hold such values.
- `metrics.deadlines` gives the same counts as the dispute work queue at the same "now"; alerts by outcome, closed cases and the cost of model calls equal what the tables say.
- A case opened by its number is counted under `/api/cases/{case_id}`; a made-up address holding a transaction ID under `unmatched`; nothing the requests carried is in what Prometheus reads.
- The worker's counts equal its report over a run (stored, duplicates, alerts) and one wait is recorded per event.
- On the laptop: Prometheus reports the API, the worker and the broker as up; the waiting-events query gives 0 with everything read.
- **Counting costs nothing measurable.** 290 events a second for 90 seconds with counting: P50 34, P95 44, P99 45 ms, none lost. Without, measured earlier over 180 seconds: 35, 45, 49 ms ([scoring-delay-with-metrics.json](../evidence/scoring-delay-with-metrics.json)).

## Trade-offs

- **Two places to look**, and two things to run beside the application.
- **Read-only is a default of the role, not a wall.** A session can switch it off; what stops a write is that the role has no right to write anything.
- **The business numbers need the database.** When it is down, those panels are empty; the process numbers stay.
- **The wait from event to commit is counted from the broker's time of the message.** An event that sat on the stream before the worker started shows its whole wait, which is the truth and can look alarming after a restart.
- **The owner of the database must be allowed to create a role.** On a managed database that may need the provider's console.
- **Dispute win rate is by the week a dispute was received.** When it was decided is not stored.
- **The API's own port serves the worker's series too, at zero**, because both come from one module.

## Where in the code

- [src/riskcopilot/db/migrations/0019_metrics_views.sql](../../src/riskcopilot/db/migrations/0019_metrics_views.sql): the views, `model_prices`, `dashboard_clock`
- [src/riskcopilot/monitoring/reader.py](../../src/riskcopilot/monitoring/reader.py): `ensure_reader`; [migrate.py](../../src/riskcopilot/db/migrate.py) calls it when `METRICS_DB_PASSWORD` is set
- [src/riskcopilot/monitoring/metrics.py](../../src/riskcopilot/monitoring/metrics.py): the series, `serve`, `observe_request`, `WorkerMetrics`
- [src/riskcopilot/api/main.py](../../src/riskcopilot/api/main.py): `measured`; [worker.py](../../src/riskcopilot/worker.py): `run(..., metrics=)`; [bus.py](../../src/riskcopilot/stream/bus.py): `Message.published_ms`
- [ops/prometheus/prometheus.yml](../../ops/prometheus/prometheus.yml), [compose.yaml](../../compose.yaml) (`prometheus`), [Makefile](../../Makefile) (`monitor`)
- [tests/monitoring/test_metrics.py](../../tests/monitoring/test_metrics.py), [tests/scoring/test_worker_scoring.py](../../tests/scoring/test_worker_scoring.py), [tests/api/test_api.py](../../tests/api/test_api.py)
