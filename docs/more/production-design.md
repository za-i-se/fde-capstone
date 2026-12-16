# Production design: what was designed and not built

The brief asks for some things as designs only, and some parts of the production target do not exist in the prototype. This document designs each of them, starting from what the prototype has and what was measured. For each: what exists, what production adds, what to measure first, and what is still open.

None of this was tested. Where a number appears, it is either measured on the prototype (with its evidence) or an estimate that says so. The picture these designs belong to is in [architecture.md](../architecture.md#5-the-production-target).

Two items are not designs but the next steps of this project, and they will move out of this document when they are done: [metrics and dashboards](#metrics-and-dashboards) and [a deployment for other people to use](#a-deployment-for-other-people-to-use).

## Reaching 10,000 transactions a second

The seven steps are in [evidence-pack.md](../evidence-pack.md#the-way-to-10000-transactions-a-second-with-a-score-in-100-ms-p99), because they start from what the load test measured: one worker stores and scores about 1,000 a second, limited by round trips to the database (81% of its time), with scoring itself at 2%. In short: send a batch's statements together; one worker for each of 24 partitions keyed by customer (16 are not enough at the worst measured rate: [the estimate](../evidence-pack.md#estimate-the-p99-at-the-production-peak-not-measured)); move the history the score needs into a shared store; publish the score before it is stored; partition the tables by day; add workers by the number of events waiting; three brokers.

**The hard part** is the shared history. Per customer it stays correct when the topic is partitioned by customer. Per device, per merchant and per receiving account it does not, because two workers see the same device. Those counters need a store every worker reads and updates in under a millisecond. That store is the first thing to prototype and measure.

## Two regions, and where the data lives

**What exists.** One machine.

**The constraint.** The Reserve Bank of India's direction on the storage of payment system data (DPSS.CO.OD.No 2785/06.08.005/2017-18, 6 April 2018) requires the whole of the payment data to be stored only in systems in India. Its [frequently asked questions](https://www.rbi.org.in/Scripts/FAQView.aspx?Id=130) (2019) allow processing abroad, but the data must then be deleted there and brought back to India within one business day or 24 hours, whichever is earlier. So "multi-region" here means two regions inside India, not a copy abroad.

**Design.**
- **Two regions in India, both serving.** Each has the full stack of [architecture.md](../architecture.md#5-the-production-target), in three zones.
- **A customer has a home region.** Per-customer order and "one open case per customer" are the two things the design rests on, and both break if two regions score the same customer at once. The gateway routes a customer's events to the customer's home region (a stable hash of the customer token). The other region holds a copy.
- **Copies between regions.** The event stream is mirrored to the other region; the database streams its changes to a standby there. When a region is lost, the other takes over its customers and continues from the mirrored stream. Workers already skip what is stored, so events delivered twice across a failover do no harm (measured within one region: [failure-drills.json](../evidence/failure-drills.json)).
- **What can be lost.** With copies made after the fact, the last moments before a region dies may not have reached the other. For transaction events the gateway can send again; for analysts' work (a note, an approval) the choice is between waiting for the second region on every write, which costs latency, and accepting seconds of loss. The proposal: wait for both regions on approvals and executions of privileged actions, not on notes.
- **The model endpoint and the embedding model are in the region too.** Prompts hold tokens and masks, not clear payment data; whether tokenised data counts as payment data under the direction is a question for the client's compliance team, and the design does not depend on the answer if the endpoint is in India.

**Measure first.** The delay a write pays when it waits for the second region; the time from the loss of a region until its customers are scored again.

**Open.** Whether anything is processed abroad at all. The design assumes not, so the 24-hour rule for data processed abroad never applies; the foreign leg of a cross-border payment has its own rule and is the client's question to settle.

## Availability

**The targets.** 99.99% for scoring is 53 minutes a year; 99.9% for the copilot is under nine hours.

**Design.**
- **Nothing on the scoring path exists once.** Three brokers, a worker per partition with spares, a database with a standby in another zone, two regions.
- **Scoring does not depend on anything it does not need.** Not on the model, not on the vector store, not on the API: built, and measured with each of them cut off ([failure-drills.json](../evidence/failure-drills.json)).
- **The database is the part whose failover takes longest** (tens of seconds for a managed standby). Publishing the score before it is stored (step 4 of the scaling strategy) keeps scores flowing during a failover; storing catches up from the stream afterwards.
- **A worker that stops hands its partition over at once** (built after the bad-release drill showed 45 seconds of waiting: [ADR 0029](../adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md)).
- **A release is the most likely cause of an outage.** The three gates, the manifest check at start, the health check of a release against the one before, and a rollback measured in seconds are the answer to that ([bad-release-drill.json](../evidence/bad-release-drill.json)). Production adds a small share of traffic first.
- **The copilot degrades in the open.** When the model is slow or gone, a person gets a plain sentence in 0.02 seconds instead of a timeout, and everything that does not need a model keeps working.

**The downtime budget (an estimate, not a measurement).** Availability cannot be measured in a week; it can be budgeted. Each line is how often a kind of failure is assumed to happen in a year, times how long scoring stops when it does. The durations marked "measured" come from the drills; the frequencies are assumptions to be replaced by the client's history.

| Cause | Assumed a year | Scoring stops for | Minutes a year |
|---|---|---|---|
| A bad release, found by its share of alerts and rolled back | 6 (one release in eight, weekly releases) | 16.6 seconds (measured: [bad-release-drill.json](../evidence/bad-release-drill.json)) | 2 |
| A worker stops; its partition moves to another | 50 | 10 seconds (handover at once, [ADR 0029](../adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md); not measured on 24 partitions) | 8 |
| A broker node is lost; a new leader is chosen | 12 | 10 seconds (a design figure; one node here) | 2 |
| The database fails over to its standby | 4 | 0 once scores are published before they are stored (step 4); 60 seconds without it | 0 (4) |
| A zone is lost; traffic moves to the other zones | 1 | 5 minutes (a design figure) | 5 |
| The model provider or the vector store is down | any | 0: scoring uses neither (measured: [failure-drills.json](../evidence/failure-drills.json)) | 0 |
| **Total** | | | **17 (21 without step 4) of the 53 allowed** |

What the budget says: the 99.99% holds if releases stay quick to undo and scoring never waits for anything it does not need, both of which are built and measured; the zone and broker lines are design figures. The copilot's 99.9% (8.8 hours) is dominated by the model provider: a breaker in front of the model, a second deployment of the model in the other Indian region, and a plain sentence in 0.02 seconds when both are gone (measured) keep everything but the answers working.

**The brief's scale beyond transactions, and what holds it.**

| The brief | In the prototype | Why the design holds it | Tested |
|---|---|---|---|
| 40,000 merchants | 500 | A merchant is read by its key; the monitoring of one merchant reads that merchant's transactions (an index); the daily pass over all merchants is one aggregation over the day's transactions, so its cost follows transactions, not merchants. 40,000 rows are a few megabytes | No (untested) |
| 120 or more alert types | 22 (4 rules, 18 model reasons) | An alert type is a reason code. Alerts store their codes as a list with no fixed set; the queue, the case and the dashboards group by code. In production the rules become data versioned in the release manifest ([ADR 0021](../adr/0021-release-manifest-three-gates-scanners-chosen-by-measurement.md)), so a new type is a release, not code | No (untested) |
| 6,000 disputes a week | 3,000 in all | 860 a day, one every 100 seconds; a letter takes 4.8 seconds at the median and about $0.0007 ([architecture.md](../architecture.md#4-capacity-what-the-briefs-numbers-mean-in-machines-and-bytes)) | Speed of one letter only |
| 300 analysts at once | 300 on one process | See [the copilot and the API at 300 analysts](#the-copilot-and-the-api-at-300-analysts) | 300 on one process with a stand-in model: none of 17,085 requests failed once the connection is given back while the model thinks; 17% failed before (`copilot_with_300_people_on_one_process_after_giving_the_connection_back` in [load-test.json](../evidence/load-test.json)) |

**Not designed here.** Maintenance windows, capacity for the loss of a whole region at the peak, and the client's own targets for recovery time and data loss.

## Key management and the scope of card-data rules

**What exists.** Two keys, generated by `make setup` into a local file: one for tokens (HMAC-SHA256), one for the vault (AES-256-GCM). Card numbers are tokenised at ingestion and never stored; only the BIN and last four digits are kept beside the token ([ADR 0007](../adr/0007-keyed-hash-tokens-and-vault.md)).

**The risk to design for.** A card's token is a keyed hash of the number (HMAC-SHA256), kept next to the number's first six and last four digits. PCI DSS asks for additional controls exactly where a hashed and a truncated form of the same number sit together (requirement 3.5.1), and names a keyed cryptographic hash with a managed key as such a control (3.5.1.1; [the council's answer on correlation](https://www.pcisecuritystandards.org/faqs/1308/)). The prototype has the keyed hash. What it does not have is the managed key: whoever holds the token key can try the six unknown digits and recover a number. The token key is therefore as sensitive as the card numbers themselves, and everything below is about where it lives.

**Design.**
- **Tokenisation leaves this system.** The gateway already holds card numbers in its own card vault. Its tokenisation service produces the token, with the key in a hardware security module that never releases it. This platform receives tokens, BIN and last four, and holds no key that leads back to a card number. That takes this platform out of most of the card-data scope: it stores, processes and transmits no card number.
- **The vault key in a key management service.** The API asks the service to unwrap a data key; the vault key itself never leaves it. One key per kind of value, so that a leaked key opens one kind.
- **Rotation.** The vault: new values under the new key at once, old ones re-encrypted in the background; each row names its key version. Tokens are harder, because a new key changes every token and breaks every link. The design: a token carries its key version; during a rotation the tokenisation service issues both, the platform re-keys its rows in the background from a mapping table that the service keeps, and the old key is destroyed afterwards.
- **Split duties.** Nobody who can deploy code can read a key; using a key outside the service takes two people; every use is logged in a place this system cannot change.
- **Erasure.** Deleting a person's vault rows leaves tokens that lead nowhere. That is how a request for erasure is met without rewriting transaction history.

**Measure first.** The latency the key service adds to an unmask (rare) and to tokenisation at the edge (every transaction, on the gateway's side of the 100 ms).

**Open.** Whether the BIN should be six or eight digits. Eight leaves fewer unknown digits, which makes the point above sharper.

## Encryption in transit and at rest

**What exists.** The vault's values are encrypted (AES-256-GCM, the token bound to its ciphertext). Nothing else: connections on the one machine are plain, and the disk is the laptop's.

**Design.** TLS on every connection, with certificates checked on both sides between our own services. Managed disks, database storage, backups, object storage and the event stream encrypted with keys from the key management service. The session cookie is already marked secure outside local use.

**Open.** Whether the event stream needs encryption of the message body as well, given that it carries tokens and masks only.

## Rules for payment and personal data

This is a mapping of principles to what the design does. It is not a legal or compliance assessment; that needs the client's compliance team and, for card data, a qualified assessor.

### Card data (PCI DSS principles)

| Principle | What the design does | State |
|---|---|---|
| Do not keep what is not needed | No card number, no CVV, no expiry, anywhere; BIN and last four only | Built, tested at every exit |
| Never store the verification value | Dropped at ingestion; dropping one raises a security event | Built |
| Show at most the first six and last four digits | The console and the copilot show the last four; the full number cannot be shown because it is not held | Built |
| Protect stored data with strong cryptography and managed keys | Vault values encrypted; keys in a hardware security module in production | Encryption built; key management designed |
| Encrypt in transit | TLS everywhere | Designed |
| Restrict access to those who need it; identify every user | Seven roles, one check, roles read at every call; single sign-on in production | Roles and check built; single sign-on designed |
| Log and monitor all access | Append-only audit log with a hash chain; refusals and unmasks recorded | Built |
| Develop securely and test regularly | Static analysis, dependency and secret scans and the leak tests in the pipeline's security gate | Built |
| Keep the scope small | Tokenisation at the gateway's edge, so this platform holds no card number and no key to one | Designed |

### Storage of payment data in India (RBI)

| Requirement | What the design does | State |
|---|---|---|
| Payment data stored only in India; data processed abroad back within 24 hours | Both regions, all copies, backups and the model endpoint inside India; nothing is processed abroad | Designed |
| A complete record of each transaction | Transactions, scores and every action on them are kept, with an audit trail | Built |

### Personal data (DPDP Act 2023)

| Principle | What the design does | State |
|---|---|---|
| Use data for the stated purpose only | Roles limit who sees what; a merchant user sees only their own merchant | Built |
| Keep as little as possible | Each field has a declared rule; a field without one stops the record; most values are tokens that say nothing by themselves | Built |
| Reasonable safeguards | Protection at ingestion, the vault, the gated and recorded unmask, the leak tests | Built |
| A person can have their data erased | Delete the vault rows: the tokens that remain lead nowhere | Designed |
| A person can see and correct their data | A report by customer token from the vault and the records | Not designed in detail |
| Tell the Board and the people affected about a breach | The audit log and security events give the facts; the process is the client's | The events are built; the process is not |
| Keep data no longer than needed | Tables partitioned by day make removal by age a matter of dropping partitions | Designed |

## The copilot and the API at 300 analysts

**What was measured.** 300 people at once on one process with 40 database connections and a stand-in model: none of 17,085 requests failed, lists P95 under 80 ms, answers P95 5.3 seconds, after the connection is given back while the model thinks ([ADR 0042](../adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)); before, 17% failed. With the real model, 20 answers took P95 5.3 seconds after [ADR 0041](../adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md) ([evidence-pack.md](../evidence-pack.md#the-copilot-at-300-analysts)).

**Design.**
- **Give the connection back while the model is asked** (built and measured).
- **Fewer calls for simple questions** (built: the tools a question plainly needs run before the model is asked).
- **A limit of its own for copilot answers**, so that lists and case pages never wait behind them.
- **Show the answer as it is written.** What a person feels is the wait for the first words.
- **No model for the common queue questions** ("which disputes are due in 48 hours"): code can answer them from the same tool; the card-number question already is.
- **Several API instances** behind a load balancer. Sessions are in the database, so any instance serves any request.

**Measure first.** 300 people with the real model, against the provider's rate limits; the time to the first words; the share of questions that need no model.

## The list of every scored transaction as it grows

**What is built.** Every transaction gets a row in `scores`, whether it raised an alert or not, and the console lists them all ([ADR 0020](../adr/0020-console-as-a-static-page-built-from-text-only.md)). The list reads the database at each request: a new transaction is on top after the next load, and the counts by band are counted again each time. On 60,000 transactions this takes milliseconds.

**What does not hold at volume.**
- The list sorts by time without an index on it, and counts every row for the four numbers above it. At millions of rows both become scans.
- Pages are cut by position ("from row 51"). While transactions arrive, a row can show up again on the next page.
- The screen asks for the counts again every five seconds. With 300 analysts that is 60 requests a second for numbers that seldom change.

**Design.**
- **A period in every request** (the last day, 7, 30 or 90 days, like the Overview), with a partition of the table by day, so that a list never reads more than its period.
- **An index on the time of the transaction**, and pages cut after the last row seen (its time and ID) instead of by position; new rows then never shift a page.
- **Counts by band from a small table kept by the worker** as it scores, not from a count at each request.
- **One connection per screen on which the server sends a count when it changes** (server-sent events), in place of asking every five seconds. The button "n new" stays: the list is read again when the person presses it.

**Measure first.** The time of the list and of the four counts at 1, 10 and 100 million rows, with and without the period.

## Metrics and dashboards

**State: built.** The console's Overview for the people who do the work ([ADR 0034](../adr/0034-risk-numbers-are-shown-in-the-console-and-grafana-is-for-running-the-service.md)), and for running the service two Grafana dashboards and three alert rules, on numbers from two places ([ADR 0032](../adr/0032-monitoring-numbers-come-from-two-places-and-a-dashboard-reads-through-views.md), [ADR 0033](../adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)).

![The console's Overview](../images/console-overview.jpg)

![The Risk dashboard](../images/dashboard-risk.jpg)

| Board | What it answers | Numbers | From |
|---|---|---|---|
| Risk | Are the alerts right, is the work keeping up, are deadlines at risk? | Alerts by day, band and reason; false positive rate; share alerted and false positives by release; open cases by age; cases closed by outcome; dispute win rate; deadlines of open disputes; fraud rings | The database, through the views of the schema `metrics` |
| Operations | Is the pipeline healthy, how fast, how many errors, what does the model cost? | API and worker up; events waiting; events a second by outcome; the wait from event to stored score (P50, P95, P99); API requests, seconds and statuses by route; model calls, seconds, tokens and cost by purpose; refusals; security events; ingestion runs; the release each process runs | Prometheus for what happens now; the same views for what is stored |

![The Operations dashboard](../images/dashboard-operations.jpg)

**Alert rules**, evaluated every minute: a dispute past its response deadline with no response sent; the P95 wait for a score above two seconds for two minutes; the newest release raising alerts at twice the share of the release before.

**How the numbers stay safe.** Grafana reads the database as a role that can read 20 views and nothing else; no view holds a token, an identifier, a person or free text. No value of a record is a label in Prometheus. Both are tested ([test_metrics.py](../../tests/monitoring/test_metrics.py)).

**The false positive rate** is counted from the outcome a case is closed with ([ADR 0031](../adr/0031-a-case-is-closed-with-an-outcome-and-what-was-judged-stays.md)): 14.9% over the alerts of 1,500 closed cases in the demo data.

**In production.** The same views and the same series go to the organisation's observability stack; the rules page a person; the outcomes come from analysts.

## A deployment for other people to use

**State: built as a staging environment on Azure** ([ADR 0036](../adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md)). Address: https://api.wonderfulbush-2099218f.centralindia.azurecontainerapps.io/ (a login is needed; the password is given by the owner).

| Part | In staging | How |
|---|---|---|
| The API with the console | Yes, public over HTTPS | Azure Container Apps; the image is the release the pipeline built |
| PostgreSQL, Qdrant | Yes, reachable from the other containers only | Containers in the same environment |
| Secrets | In a key vault | The containers read them as a managed identity; nothing in code, images or settings files |
| Data | Synthetic, the full dataset: 60,000 transactions, the same numbers as on a laptop (12,515 alerts, 14.9% false positives) | Fetched from a private container by a seed job and protected, scored and indexed inside the environment with its own keys |
| The intake and the dispute agent | Yes, reachable from inside the environment only | Container apps beside the API; the inbox is a private file share that the API and the intake mount; the agent's token and signing key are in the key vault |
| Scoring worker, event stream, dashboards | On one machine | The next part to deploy. A handed-over file is scored in staging all the same, by the intake |

**Promotion.** A push to the branch runs the three gates; only when all pass is the release built and pushed to the staging registry; a deploy job then starts it and asks the deployed API which release it is. The pipeline logs in to Azure with a short-lived token that proves which repository and branch it is. No password for Azure is stored anywhere.

**Cost and limits.** A budget alert at 30 US dollars a month tells the owner by email. The model answers at most 300 calls a day in staging. Everything is in one resource group, so deleting the group removes it all.

**In production.** The same pipeline with a second environment behind an approval; a managed database with backups in two regions; the event stream and the worker deployed and scaled; private networking between every part.

## Several agents working together

**What exists.** Two things. One copilot with read-only tools, which triages, investigates and drafts in one conversation. And a separate dispute agent that the fraud side tells over A2A when a case is closed as fraud ([ADR 0039](../adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)): it serves a signed agent card, accepts a message with a token, believes the database and not the message, records a finding on the customer's open disputes, stops a representment of a dispute the network itself calls fraud, and asks the model what the fraud means for the other disputes, each claim checked against its sources. The message is written in the same transaction that closes the case and holds IDs only. Both services run in staging.

**Why not more, so far.** Every extra model call adds seconds (an answer takes about four), and each agent is one more thing whose statements have to be checked. One model with tools answers the brief's sample questions ([copilot-sample-questions.json](../evidence/copilot-sample-questions.json)).

**When several would pay.** Work that is long, runs without a person waiting, and splits cleanly: looking into a ring of 300 customers overnight; preparing every dispute due this week.

**Design (not built).**
- **Three workers with narrow tool sets**: fraud triage (cases, alerts, scores), ring investigation (links, members, timelines), dispute response (evidence, policies, drafting).
- **They talk through records, not through chat.** One agent hands another a task as a row: what is asked, about which case or dispute, on whose behalf. The answer is a row too, with its sources. Both are kept and can be read by a person.
- **The case contract between the fraud and the dispute side, extended.** Built for a case closed as fraud (above). The same for a confirmed ring: when a dispute's transaction belongs to one, the fraud side states that as a fact with its source, and the dispute side may cite it.
- **The same rules as today.** Every agent acts as the person who started the work and sees what that person may see; tools are read-only; a statement without a source is dropped; the outcome is a draft for a person.

## Watching the model for drift

**State: built for the model's outcomes and its scores** ([ADR 0035](../adr/0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md)). Per-feature comparison and a scheduled run are the next part.

**Two different things can go wrong.** A release can change the behaviour at once; the health check of a release catches that ([ADR 0029](../adr/0029-a-bad-release-is-found-by-its-share-of-alerts-and-repaired-by-what-it-scored.md)). Or the traffic changes slowly while the model stays the same; that is drift, and this is its check.

| Signal | From | Known after | Degraded when |
|---|---|---|---|
| Precision | The outcome a case is closed with: of the alerts of a week that were judged, the share closed as fraud | Days | The two newest judged weeks are both under the gate's floor (40%), or both 15 points under the weeks before |
| Recall | Fraud a chargeback confirmed (a lost dispute of the category fraud_unauthorised): the share that had raised an alert | Weeks | Under the gate's floor (80%) over the four newest weeks, on 100 or more |
| Spread of scores | Each week's scores over ten steps against the first weeks (population stability index) | At once | Above 0.25 |

**Where it is shown.** The console's Overview ("Is the model still as good as when it was released?"), the Risk dashboard in Grafana with an alert rule on the two floors, and `make drift`, which fails when the model is degraded.

![Model quality in the console](../images/console-model-quality.jpg)

**On the demo data:** precision 94.9% and 90.3% in the two newest judged weeks, recall 81.5% on 314 confirmed frauds, stability index 0.15 at most. Not degraded ([model-drift.json](../evidence/model-drift.json)).

**In production.**
- The same check every week on a schedule; degraded opens a task to retrain.
- The spread of every feature, not of the score alone.
- **The gate applies to a retrained model as to any release.** A new model file is a new manifest.

## Analysts' decisions back into training

**What exists.** Decisions are recorded: a ring confirmed or dismissed, a dispute won or lost, the notes and actions on a case. A case's own outcome (fraud or false alarm) is recorded when its assignee closes it ([ADR 0031](../adr/0031-a-case-is-closed-with-an-outcome-and-what-was-judged-stays.md)); in the demo data the outcomes are simulated.

**Design.**
- **Labels.** A confirmed case labels its alerted transactions as fraud; a dismissed one as not fraud; a chargeback for fraud labels its transaction whether or not it was alerted.
- **The trap.** Only alerted transactions are ever looked at, so the model would learn only from what it already flags. Hence a small random sample of unalerted transactions is reviewed too, and chargebacks supply the missed fraud.
- **A new rule from a ring.** A confirmed ring's link (a shared device, a shared receiving account) becomes a candidate rule, tested on history before it is proposed.
- **Nothing updates by itself.** A retrained model or a new rule goes through the pipeline, and the sale-day check that the drill added shows why.

## A model as a judge of dispute letters

**What exists.** Every claim in a letter is checked by code against the source it cites; all of 325 claims passed ([draft-evaluation.json](../evidence/draft-evaluation.json)). Beside that, a judge is built and measured ([training/draft_judge.py](../../training/draft_judge.py), [draft-judge.json](../evidence/draft-judge.json)): a second model marks each letter from 1 to 5 on three points that code cannot judge (it answers the reason code; the strongest evidence comes first; nothing unrelated is in it) and gives its reason. It never changes or stops a letter.

**The judge is tested before it is believed.** Each letter is paired with a copy made worse on purpose in one of four ways, and the judge must give the original the higher mark in at least 90% of the pairs of each kind.

| The copy made worse | Pairs | Original marked higher |
|---|---|---|
| The answer to the reason taken out | 22 | 100% |
| The reason code of another dispute | 67 | 97% |
| A claim of another dispute put in | 51 | 90% |
| The answer moved to the end | 27 | 89% (24, and 2 ties) |

**Result: not yet usable by its own rule**, because one kind is below 90%. Judged twice, a letter got the same three marks in 31 of 67 cases, and marks within one point of each other in nearly all. 67 letters, 302 calls, 11 US cents; no sensitive value in the prompts or the answers.

**Next.** Clearer instructions for the order of evidence, the judge checked against letters that people marked, and only then its mark as a threshold in the quality gate. The property that matters most, that every fact is in its source, is already checked exactly.
