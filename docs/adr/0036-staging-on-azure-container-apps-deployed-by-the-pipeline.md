# ADR 0036: Staging runs on Azure Container Apps, and only the pipeline puts a release there

- Status: Accepted (2026-12-15)
- Requirements: DEP-02, DEP-03, DEP-04

## Context

The brief allows a deployment to Render, Railway or a free Azure account, with synthetic or public data only and every secret in the platform's secret store. A deployment is not required. The aim here was that other people can open the system with a browser, and that what they open is the release the pipeline tested, not something built by hand.

The local version stays complete on its own: the deployment adds to it and changes nothing in how it runs on one machine.

## Options considered

| Platform | For this system | Judged |
|---|---|---|
| Render | No free background worker; the event stream and the vector store only as paid services | Dearest for seven services |
| Railway | Closest to the Compose file; 5 dollars of free use, five services | The free part does not hold the whole system; the paid plan needs a card |
| **Azure, free account** | 200 dollars of credit for 30 days; a spending limit that stops instead of charging; an account that already existed | **Chosen** |

For how the release gets there:

- **Build and deploy from a laptop.** Tried first for speed. Building for another processor type filled the disk of the laptop and stopped the local database. It also deploys something the gates never saw.
- **The pipeline builds, pushes and deploys.** Chosen.

## Decision

- **Azure Container Apps in one resource group**, in Central India. The API with the console is public over HTTPS; PostgreSQL and Qdrant are containers in the same environment that only the other containers reach.
- **Only what passed the three gates is deployed.** The release job pushes the image it built and verified to the staging registry; a deploy job gives the running API that image and then asks the deployed `/health` which release it is. A failed gate means no image and no deployment.
- **No stored password for Azure.** The pipeline logs in with OpenID Connect: a short-lived token that says which repository and branch is asking. The identity it becomes may act inside this one resource group and push to this one registry. Since the repository became public (2026-12-17), the three IDs the pipeline asks Azure with are repository secrets: they open nothing by themselves, but a variable is printed in every log.
- **Secrets in Azure Key Vault**, created there by a script that prints none. Containers read them as a managed identity that may read secrets and pull images, and nothing else. Staging has keys and passwords of its own; none is shared with a laptop except the model provider's key.
- **Synthetic data only, processed where it is used.** The full synthetic dataset (60,000 transactions, the one the model was trained for) lies in a private container; a seed job fetches it through a read-only link that expires in five days and is kept in the key vault. Protection, scoring, indexing and the simulated analysts run inside the environment, with the environment's own keys. Run again, the job repairs what is missing. Without a link it generates the small dataset (6,000) on the spot.
- **The same data as on a laptop, so the same numbers.** The first deployment used the small dataset and showed weaker alerts (a false positive rate of 43% against 15%), because the model was trained for the full one. Staging must show what the system does, so the full dataset was put in.
- **The stores restore themselves after a restart.** A container's disk is empty after every restart, and seeding takes an hour. A backup job writes a dump of the whole database (with its roles and their password hashes) and a snapshot of the vector index to a private file share. PostgreSQL, started with an empty disk, loads the dump before it accepts a connection (an init script on the share); Qdrant, started without its collection, recovers it from the newest snapshot. The database's own files stay on the container's disk: they do not belong on a network share (file locks and permissions are not what PostgreSQL expects), a dump does. Compared: the data directory on the share (risk of a damaged database), a managed database (refused to this subscription), a virtual machine with a disk (a second kind of thing to run and to secure).
- **PostgreSQL as a container.** The managed service was refused for a free trial subscription in the regions tried ("SKU not supported in this region", "location is restricted"). The container's disk lives as long as the container, so the stores bring themselves back (next point).
- **Guards on what is public.** Every route but the health check needs a login. The model answers at most 300 calls a day (a limit in the gateway, recorded like a failure). A budget alert at 30 dollars a month writes to the owner.
- **The environment is made by a script** ([provision.sh](../../ops/azure/provision.sh)) that holds no secret, so it can be made again or removed with one command.

## Checked (2026-12-15)

- The pipeline run for commit `393d983` passed the three gates, pushed the release and the seed image, and logged in without a stored password.
- The deployed `/health` answers `staging` with release `393d983c50ec…`, the commit that passed.
- Without a login, `/api/me`, `/api/cases` and `/api/risk-overview` answer 401; plain HTTP is redirected to HTTPS; the page carries its content security policy.
- PostgreSQL and Qdrant have no address that answers from outside.
- The seed job on the full dataset finished: 60,000 transactions, 12,515 alerts, 4,300 open and 1,500 closed cases, 3,000 disputes, 28,534 chunks with the vector index in step, 14 users. Alerts, cases and the false positive rate (654 of 4,381 alerts, 14.9%) are the numbers of the laptop, to the single alert.
- Run a second time, the seed job ingested nothing, wrote no vector and closed no case: everything was already there.
- Five releases in a row (`393d983`, `97cfabf`, `60cb541`, `37c2785`, `0c49e39`) were deployed by the pipeline, and the deployed `/health` named each.
- Restart, measured: PostgreSQL was started again with an empty disk and had loaded the dump about ten seconds later; a check from inside the environment counted the same 60,000 transactions, 12,515 alerts, 1,500 closed cases, 14 users and 22 migrations, the application role could read, and the demo users' stored passwords still matched the key vault's. Qdrant was restarted and came back with all 28,534 points, status green.
- Fetching the snapshot over the environment's internal HTTP route arrived cut short (111 of 128 MB, twice), so Qdrant writes its snapshots straight to the share.
- The daily limit: with a limit of two, the third call is not sent to the model and is recorded as "daily limit reached".

## Added on 2026-12-16: the deployment brings the database up to the release

Until now staging's database got new migrations only when the seed job ran, so a release that reads a new table would have answered errors. The deploy job now runs the release's migrations first, in the seed job (which holds the database's passwords), with the release's own seed image and the command `riskcopilot-migrate`, and waits for it. Migrations only add, so the release before keeps working until the next step replaces it; a failed migration stops the deployment before any application changes. A plain command name is used because the Azure CLI reads `-m` (of `python -m`) as one of its own options; a first try with `-m` was refused by the CLI and ran nothing.

## Trade-offs

- **Staging held the console and its stores, not the stream.** Changed on 2026-12-16: the event stream, the scoring worker and the dashboards run in staging too ([ADR 0043](0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.md)). The seed job still scores the dataset in memory with the same worker code.
- **A restart brings the stores back to the last backup, not to the last second.** The backup is taken by hand (`ops/azure/backup.py <suffix> run`); what was written after it is lost with the container. A managed database is the answer where the subscription allows one.
- **Evidence uploaded in staging was stored and not read.** Changed: the intake runs in staging ([intake.py](../../ops/azure/intake.py)), and so does the scoring worker (ADR 0043).
- **The 20 scanned evidence files of the first seeding are registered as unreadable** (20 chunks fewer than on the laptop), because the images had no text recognition then. Both images carry Tesseract now; the next seeding reads them.
- **The seed job takes about an hour on the full dataset**, most of it protecting free text and embedding 28,000 chunks on two processor cores.
- **One demo password for all demo users**, handed out by the owner.
- **The credit ends 30 days after the account was made**, and the environment with it.

## Where in the code

- [.github/workflows/ci.yml](../../.github/workflows/ci.yml): the last steps of `release`, the job `deploy`
- [ops/azure/provision.sh](../../ops/azure/provision.sh), [ops/azure/secrets.py](../../ops/azure/secrets.py)
- [scripts/seed_demo.py](../../scripts/seed_demo.py); [Dockerfile](../../Dockerfile) (the stage `seed`)
- [src/riskcopilot/llm/gateway.py](../../src/riskcopilot/llm/gateway.py): `daily_limit`; [tests/llm/test_gateway.py](../../tests/llm/test_gateway.py)
