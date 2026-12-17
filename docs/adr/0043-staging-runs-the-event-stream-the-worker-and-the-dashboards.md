# ADR 0043: Staging runs the event stream, the worker and the dashboards; a handed-over file goes through the stream there

- Status: Accepted (2026-12-16). Changes two trade-offs of ADR 0036 (no stream, no dashboards in staging) and the reason ADR 0040 gave for scoring in the intake.
- Requirements: DEP-02, DEP-04, OBS-03, OBS-04

## Context

Staging held the console and its stores. The path the architecture is built around (file, event stream, scoring worker, alert) and the two dashboards ran on one machine only, so nobody else could see them work. A handed-over file was scored inside the intake, because staging had no broker.

## Options considered

| Option | Judged |
|---|---|
| Leave staging as it is and show the stream and the dashboards on the laptop | What other people can open would stay half of the system |
| A managed stream and managed dashboards (Azure Event Hubs, Azure Managed Grafana) | Other products than the ones built and tested here; the free subscription refuses several managed services |
| **The same three images as on the laptop, as container apps** | **Chosen**: the same Redpanda, Prometheus and Grafana versions, the same dashboard files |

For the intake: always through the stream, or a setting. A setting was chosen, because a laptop without the stream and the tests must keep working, and because it is the way back.

## Decision

- **Redpanda as a container app**, one broker, reachable inside the environment only.
- **The worker as a container app** on the release's image. It gets the application role's password and nothing else: no protection key, no model key. The pipeline gives it each release, as it does the API.
- **Grafana with Prometheus beside it in one container app.** Grafana is the only new address that answers from outside: HTTPS, login required, the administrator's password in the key vault. Prometheus listens on the app's own address only. Grafana reads the database as the role that sees the metrics views only.
- **The dashboards are the laptop's files**, on a read-only file share. One line differs (where Prometheus is). Nothing is set by hand in Grafana.
- **The API, the worker and the broker open their numbers inside the environment only.**
- **In staging the intake publishes handed-over transactions to the stream** (`SOURCE_FILES_TO_STREAM`), and the worker scores them. The file's row says how many events the broker acknowledged. Without the setting the intake scores at once, as before.
- **A broker that does not answer fails that file, not the intake.** Nothing is reported as published that was not acknowledged; the file can be handed over again.
- **An idle worker asks the database a one-word question every 30 seconds** (found on the first run, below).

## Checked (2026-12-16)

- Redpanda, the worker and Grafana with Prometheus run. The worker started as release `acb6b81` and rebuilt its history from the 60,000 stored transactions.
- Prometheus reads all three targets (API, worker, broker) without an error.
- Grafana provisioned both datasources and both dashboards from the files; its alert rules query the database with success.
- From outside: Grafana's health answers; its API answers 401 without a login; plain HTTP is redirected to HTTPS; the API's metrics port does not answer.
- The API still says it is the release the pipeline deployed.
- A file of six payments (card testing) handed over in the console: six events published, six transactions scored by the worker, five alerts raised; the Operations dashboard showed the six events waiting and then stored.

## Found on the first run, and fixed

The six events were stored 35 to 60 seconds after they were published, not within a second.

- **What happened.** The worker had waited 14 minutes for its first event. In that time the network of the environment dropped its database connection, on which nothing had travelled. The first event found the connection gone (`server closed the connection unexpectedly`), and the worker ended. It was started again ten seconds later, and the broker kept the partition for the worker that had gone for 45 seconds more (the wait the bad-release drill had measured).
- **Nothing was lost.** An offset is committed only after its transaction is stored, so the new worker read the six events again and scored them.
- **Seen twice.** The second time with the log open: the same error, again after 14 idle minutes. The API, the intake and the dispute agent showed no such error; none of them waits on a silent connection.
- **The fix.** While nothing arrives, the worker asks the database `SELECT 1` every 30 seconds. Something travels on the connection, and a connection that is gone is found while no event waits. It cannot happen on one machine, which is why no test had found it.
- **After the fix (2026-12-17).** Two files handed over, the first after the worker had waited six and a half minutes, the second after 21 minutes (longer than the 14 minutes of both failures): each time six events stored within two seconds of being published on average (1.5 and 1.9), and the worker was never restarted.

## Trade-offs

- **The broker's disk lives as long as its container.** Lost with it: events nobody had read yet. A stored transaction is never lost, and a file whose events were lost can be handed over again.
- **What Prometheus collected is lost when its app restarts** (two days are kept otherwise). The Risk dashboard reads the database and loses nothing.
- **One administrator account for Grafana**, handed out by the owner. Viewers of their own would need an identity provider.
- **In staging the file's row shows events published, not alerts raised.** The alerts appear seconds later, from the worker.
- **About six dollars a day more** on the free credit (three more apps: 2.25 cores, 4.5 GB).
- **The broker reports usage to its maker by default**; this is not switched off, as on the laptop.

## Where in the code

- [ops/azure/stream.py](../../ops/azure/stream.py): `broker`, `worker`, `intake`, `worker_settings`, `with_port`
- [ops/azure/monitoring.py](../../ops/azure/monitoring.py): `setup`, `files`, `with_prometheus`, `with_numbers`, `staging_datasources`
- [ops/prometheus/prometheus.staging.yml](../../ops/prometheus/prometheus.staging.yml); the dashboards and their provisioning in [ops/grafana](../../ops/grafana)
- [src/riskcopilot/receiving/console.py](../../src/riskcopilot/receiving/console.py): `take_in_source_files` (`stream`), `Counted`; [src/riskcopilot/ingestion/intake.py](../../src/riskcopilot/ingestion/intake.py): `main`; [src/riskcopilot/config.py](../../src/riskcopilot/config.py): `source_files_to_stream`
- [src/riskcopilot/console/static/js/sources.js](../../src/riskcopilot/console/static/js/sources.js): `afterOf`
- [src/riskcopilot/worker.py](../../src/riskcopilot/worker.py): `run` (`ping_every`), `PING_EVERY`; [tests/scoring/test_worker_idle.py](../../tests/scoring/test_worker_idle.py)
- [tests/test_azure_scripts.py](../../tests/test_azure_scripts.py), [tests/access/test_source_files.py](../../tests/access/test_source_files.py)
