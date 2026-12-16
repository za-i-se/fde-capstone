# Exceptions and limitations: where the prototype does not meet a stated requirement

Every place where the prototype does not meet a non-functional or security requirement of the brief, with the reason and the plan to close it. A requirement that was not tested is marked **UNTESTED**, whatever the design says about it. A number without a link to evidence is not claimed anywhere in this repository.

What each word means here:

- **Met**: tested, with evidence, at the size the prototype can be tested at. The size is stated.
- **Not met**: tested, and the result is below the requirement.
- **UNTESTED**: no test exists. The design is in [architecture.md](architecture.md) or [production-design.md](more/production-design.md); a design is not a result.
- **Not built**: the prototype does not have it.

## 1. Non-functional requirements

| Requirement | State | What was measured | Why | Plan to close |
|---|---|---|---|---|
| 25 million transactions a day | **UNTESTED** at that volume | The average rate it implies, 289 a second, was held for three minutes on one laptop: 52,200 transactions, none lost ([load-test.json](evidence/load-test.json)) | One machine; a day at this rate is 30 GB | Run a full day at 289 a second in an environment like production |
| 10,000 transactions a second at the peak | **UNTESTED**; one worker does about a tenth of it | One worker stores and scores 800 to 1,053 a second; a burst of 1,580 a second queued 17,448 events and lost none | The worker waits for the database one statement at a time (81% of its time); one partition, one worker | Steps 1 to 7 of [the strategy](evidence-pack.md#the-way-to-10000-transactions-a-second-with-a-score-in-100-ms-p99), each measured |
| Fraud score within 100 ms (P99) | **Met** at 289 a second on one machine; **UNTESTED** at the peak | P99 49 ms, worst 112 ms, from the time an event was due to be sent until its score was committed | Above one worker's limit the delay is the queue's length: 17 seconds in the burst | 24 partitions and workers: P99 about 87 ms at the peak by an [estimate](evidence-pack.md#estimate-the-p99-at-the-production-peak-not-measured) from the measured point; publish the score before it is stored; workers added by the number waiting |
| Case within 30 seconds of the first alert | **Met** in the tests run | The case is opened in the same database transaction as the alert: at most 112 ms steady, 17 seconds in the burst | A burst longer than the one tested makes a longer queue; one worker does not bound it | As above |
| Copilot answer within 8 seconds (P95) | **Met in one run of 20 answers** | 5.3 seconds with the real model, 3.7 at the median, after the tools a question plainly needs run before the model ([ADR 0041](adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)); before, 9.6 and 11.5 | Twenty answers are a small sample for a P95, and a question the lookahead does not recognise still takes two or three rounds | Show the answer as it is written; answer the common queue questions by code; fewer rounds for simple questions ([production-design.md](more/production-design.md#the-copilot-and-the-api-at-300-analysts)) |
| 40,000 merchants | **UNTESTED** | The dataset has 500 merchants | The brief sets the dataset at about 100,000 records | Nothing in the design is per merchant; test with the client's merchant list |
| 120 and more alert types | **Not built** at that breadth | 22 reason codes: four rules and eighteen reasons of the model | The prototype shows the mechanism, not the client's rule set | Carry the client's rules over, each with its test |
| 6,000 disputes a week | **UNTESTED** as a rate | 3,000 disputes in all; a letter takes 4.8 seconds at the median | Dataset size | Letters are drafted one at a time and independently; a week's volume is a queue of work for a few processes |
| 300 analysts at once | **Met on one process with a stand-in model**; not tested with the real model | 300 people for two minutes: 17,085 requests, none failed; queues P95 under 80 ms, answers P95 5.3 s (`copilot_with_300_people_on_one_process_after_giving_the_connection_back` in [load-test.json](evidence/load-test.json)). Before the connection was given back while the model thinks: 194 of 1,126 failed | A request holds a database connection and a thread while the model thinks | Give the connection back while the model is asked; several API instances |
| 99.99% availability for scoring | **UNTESTED**, and the prototype cannot meet it | Every part exists once. Failures of the broker, the provider and the vector store were injected and recovered from ([failure-drills.json](evidence/failure-drills.json)) | One machine | A downtime budget of about 17 of the 53 minutes a year, from measured durations and assumed frequencies: [production-design.md](more/production-design.md#availability) |
| 99.9% availability for the copilot | **UNTESTED** | With the provider cut off, a person gets a plain sentence in 0.02 seconds and everything else keeps working | One machine; one provider | A second model endpoint; the same breaker |
| Scoring never depends on the LLM | **Met** | The worker imports no model code (a test fails if it does); scoring ran at 1.02 times its usual rate with the provider cut off | | |
| No clear card or account data in prompts, embeddings or logs | **Met** | 410 planted values searched for at every exit: none found | | |
| Role-based access | **Met** | Every role tried against what it must not do: refused and recorded ([access-control-negative-tests.json](evidence/access-control-negative-tests.json)) | | |
| Approved and audited privileged actions | **Met** | Enforced by the database; tried step by step ([privileged-actions.json](evidence/privileged-actions.json)) | | |
| Encryption in transit | **Not built** | | Everything is on one machine and talks over local connections | TLS on every connection, checked on both sides between services |
| Encryption at rest | **Not built**, except the vault | The vault's values are encrypted with AES-256-GCM, each bound to its token | The laptop's disk is not ours to manage | Managed encryption of disks, the database, backups and object storage |
| PCI DSS principles for card data | **Partly met; not assessed** | No card number, CVV or expiry is stored; access is restricted and logged; the pipeline scans and tests | Key management is not built, and ingestion sees card numbers before it tokenises them | Tokenisation at the gateway's edge; keys in a hardware security module ([production-design.md](more/production-design.md#key-management-and-the-scope-of-card-data-rules)); an assessment by a qualified assessor |
| RBI storage rules | **UNTESTED**; designed | | The prototype is a laptop. If it is deployed for others to try, it holds synthetic and public data only | Both regions inside India ([production-design.md](more/production-design.md#two-regions-and-where-the-data-lives)) |
| DPDP Act 2023 | **Partly met; not assessed** | Roles, minimal data, safeguards and audit are built | A person's requests to see, correct or erase their data have no function yet | Erasure by deleting vault rows; a report by customer token |
| Full audit trail | **Met** | Append-only, a chain of hashes; a changed row is found by the check | | |
| No lost events | **Met** in the tests run; one case **UNTESTED** | 163,100 events under load, the broker's process killed, a crash between the two commits: none lost | One broker without a replica: the loss of the broker's machine was not tried | Three brokers, every message on all three before it is confirmed |
| No duplicate cases or double refunds; idempotent actions | **Met** | One open case per customer by a unique index; an action is keyed and runs once | | |
| Fraud recall of at least 80% at the agreed alert budget | **Met** | 0.916 on transactions never trained on, at 400 alerts a day ([scoring-evaluation.json](evidence/scoring-evaluation.json)); 0.82 on the small dataset the quality gate uses | The data is synthetic: the number says the method works, not what it will be on the client's traffic | Retrain and re-measure on the client's data |
| Evidence completeness of at least 90% | **Met** | 1.00: agrees with the labels for 3,000 of 3,000 disputes | The reason codes and evidence rules are a modelled set, not a network's | The networks' real rules |
| Rollback within 15 minutes, with verification | **Met** on 8,000 transactions; **UNTESTED** at production volume | 16.6 seconds from detection to a database equal to the control ([bad-release-drill.json](evidence/bad-release-drill.json)) | The repair replays the whole history, which is seconds here and hours for a day of 25 million | Repair from a saved state near the first affected transaction |
| End-to-end traces and security audit events | **Met** | Built and tested | | |
| Risk metrics and dashboards | **Met** | Two dashboards and four alert rules read the measured numbers; every panel query is run in the tests as the role Grafana reads with ([ADR 0033](adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)) | The alert rules show their state in Grafana and send no message | A contact point (chat or pager) for the rules |

## 2. Security requirements

| Where the prototype falls short | Why | What limits the harm today | Plan to close |
|---|---|---|---|
| **The token key and the vault key are in a local file.** With the token key, the six unknown digits of a card can be tried against its token | A prototype on one machine has no key service | The file is created by `make setup` with fresh random keys, is never committed (the pipeline's secret scan covers the history), and no card data in the repository is real | Tokenisation at the gateway's edge; a key management service with a hardware security module; rotation |
| **Ingestion sees clear card numbers** before it tokenises them, so the prototype is inside the scope of card-data rules | The brief hands the data over in clear | The value is in memory for one record; errors carry no values; logs are redacted | The gateway tokenises before sending |
| **People sign in with a password**; there is no second factor and no single sign-on | Demo users | Five wrong passwords within 15 minutes lock a login; sessions are on the server; the cookie cannot be read by scripts | The client's single sign-on |
| **The audit log's chain is not anchored outside the system.** Somebody with the owner role of the database could rewrite the whole chain consistently | One database | The application role, which the API and the worker use, can only add rows | Write the newest hash to a store this system cannot change |
| **An unmask needs a role and a reason, not a second person** | Kept simple | Every unmask is recorded with the person and the reason; the value leaves the screen by itself | A second approval for some kinds of value; an alert on unusual numbers |
| **Uploaded files are not scanned for malware** | No scanner in the prototype | Three formats by their first bytes, 5 MB, ten an hour for a dispute; the API never opens the file; the intake reads text and deletes the file. A source file comes from an administrator only and is inspected by its content before anything is admitted: a program, a PDF with active content or an archive that writes outside its folder is refused whole ([ADR 0037](adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md)) | A scanner before the intake |
| **The container images are not scanned** | The pipeline scans dependencies and secrets, not images | Dependencies are pinned and scanned in the security gate | An image scan in the security gate |
| **The API has no general rate limit** | Only what needed one got one | The copilot allows 30 questions in ten minutes for a person; logins lock; uploads are limited | A rate limit at the load balancer |
| **Name detection is for English.** In the dataset no planted name is left (0 of 10,000 in complaints, 0 of 188 in merchant evidence), after each word of a known name was also removed on its own; a name the case does not know, in another language, depends on the detector alone | The dataset's complaints are in English | Names known from the case (the sender, the dispute's account holder, names labelled in the evidence pack) are removed exactly, whole and word by word; the rest is found by the detector ([text-protection-leak-rate.json](evidence/text-protection-leak-rate.json)) | Detection for the languages the client's customers write in |
| **The health check of a release is asked, it does not watch**, and it sees only a release that raises more alerts | Built for the drill | It found the bad release in 6 seconds when asked every second | A schedule, a page, and a check for the other direction |
| **A card number written in a way no pattern can cut out stays in a free text**: split by words, or with a letter in place of a digit. Found with the hostile pack; the ways a pattern can find (dots, slashes, groups, line breaks, other scripts) are fixed ([report.md](vuln/report.md)) | No pattern cuts it out with certainty | 0 of 11 ways of writing are left readable after the fix; analysts are told to refer to people and cards by token | Ask the name detector's model for card numbers too |

## 3. Functional requirements that are partly met

| Requirement | What is missing | Why | Plan |
|---|---|---|---|
| Metadata filters on search (merchant, reason code, payment method, date) | All four are built for merchant evidence. A complaint can be filtered by its day only, and a policy by none of them | Ingestion does not keep which dispute or merchant a complaint is about as a field; a policy is about no merchant | Keep the complaint's link as a field at ingestion |
| Memory scoped to a case | A summary of long conversations; whether people on one case share a conversation | The last four exchanges were enough for the sample questions | Decide the sharing rule with the client first |
| Merchant risk monitoring on refund, decline and chargeback ratios | Decline and chargeback ratios | The brief's sample question is about refunds | The same analysis on the two other ratios |
| Several agents working together | Agents of their own for fraud triage, ring investigation and merchant risk: these are tools of the one copilot. Built: a separate dispute agent that the fraud side tells over A2A ([ADR 0039](adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)) | One model with tools answers the sample questions; every further agent adds seconds and statements to check | Narrow agents for long work that nobody waits for ([production-design.md](more/production-design.md#several-agents-working-together)) |
| A model as a judge of dispute letters | A judge that passes its own test: it marked the original higher than a copy made worse on purpose in 100%, 97%, 90% and 89% of the pairs of four kinds, and the rule asks 90% in each ([draft-judge.json](evidence/draft-judge.json)) | The exact check, every claim in its source, is built and passes (325 of 325) | Clearer instructions, then a check against letters that people marked |
| Card networks, banks, payout systems, notifications; real payment processing | All of them: the brief allows them to be stubbed | A simulator records what would have been done | The real interfaces |

## 4. Everything that is untested, in one list

1. A full day of 25 million transactions.
2. 10,000 transactions a second, and the score's delay at that rate.
3. More than one worker, more than one partition, more than one broker.
4. The loss of a machine (as opposed to a process).
5. Availability over any length of time.
6. 300 people at once with the real model (tested with a stand-in); 40,000 merchants; 120 alert types; a week of 6,000 disputes.
7. The copilot under load with the real model (20 answers were measured, twice).
8. A rollback at production volume.
9. Anything about two regions.
10. Anything in [production-design.md](more/production-design.md).
11. Any run longer than three minutes: a slow growth of memory or of a table would not have shown.
