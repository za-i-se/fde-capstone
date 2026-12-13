# ADR 0013: One open case per customer; rings through conspicuous links; family tokens keep look-alike links

- Status: Accepted (2026-12-13)
- Requirements: COR-01, COR-02, OVW-02, MB-02, EVAL-03, SQ-01, TOK-01, NFR-03, NFR-17, SEC-15

## Context

One ring can raise hundreds of alerts at dozens of merchants before anyone links them. Alerts must be grouped into cases and accounts, devices and networks linked into rings; at least three of the five planted rings must be found, and legitimate shared use (a family phone, an office network) must not be reported. The model must be given a summary, never a dump of transactions.

## Options considered

**How to link**

1. **Join alerts by everything they share** (device, subnet, receiving account, customer). Tried on the full data: by device alone the card-testing ring splits into 12 pieces; adding receiving accounts glues 2,765 alerts of unrelated customers into one component; adding subnets makes it 11,208.
2. **Report an entity that collects 10 alerts in 24 hours** (the earlier text of policy POL-012). It reports the office network and cannot report a ring whose transactions raise no alerts.
3. **Join customers only through links that ordinary customers do not produce**, and report groups of a minimum size.

**Look-alike values**: two of the five rings are linked by values that are similar, not equal: 12 devices whose fingerprints differ only in the last characters; 50 accounts with numbered email addresses and consecutive phone numbers. Tokenisation removes exactly this. Either the link is lost, or tokenisation is extended the way the brief extends it for subnets.

**Where the graph lives**: a graph database, a graph library, or plain sets in process.

## Decision

- **Case = the open alerts of one customer.** The worker puts each alert into its customer's open case, or opens one, in the same database transaction as the alert. "One open case per customer" is a unique index, so replayed events or concurrent workers cannot open a second case.
- **Ring = customers joined by conspicuous links**, five kinds:

  | Link | Threshold | Ordinary customers |
  |---|---|---|
  | shared device | 4 or more customers on one device in 7 days | a family device has 2 |
  | mule beneficiary | transfers from 10 or more customers to one account in 7 days | 99% of accounts have at most 5 |
  | declines burst | 20 or more declined payments from one subnet in 30 minutes | none in the training period |
  | contact family | 5 or more customers with look-alike email addresses or phone numbers | at most 3 |
  | device family | 3 or more devices whose fingerprints start alike | none |

  Customers sharing a link are joined, touching groups are merged (connected components), and a group of 5 or more customers is a ring. All transactions are considered, not only alerted ones. A shared subnet alone is not a link.
- **Family tokens.** Beside its token, a device fingerprint gets a token of its first 24 characters, an email address a token of the address without the digits before the "@", a phone number a token of the number without its last two digits. Like the subnet token, a family token is a keyed hash that cannot be reversed and is never put in the vault.
- **The graph is computed in process** with a union-find over sets, on every run over all stored transactions. A ring's ID is derived from its earliest link, so a ring that grows keeps its ID. Correlation updates counts and never an analyst's status; a ring absorbed by another one is kept and marked as merged.
- **When**: the worker runs ring detection after a commit that stored alerts, at most every 30 seconds under load and once more when the stream falls idle. It is also a command (`make correlate`).
- **The summary** of a ring is what the copilot and the console receive: counts, time span, card ranges, top merchants and one evidence sentence per kind of link, built from the counts by fixed templates. Tokens, IDs and numbers only.
- Policy POL-012 now states these criteria; a test keeps the thresholds in code and policy equal.

## Measured (full dataset)

| Planted ring | Customers | Found | Customer coverage | Purity | Pieces |
|---|---|---|---|---|---|
| R1 device farm | 60 | yes | 1.00 | 1.00 | 1 |
| R2 card testing | 170 | yes | 1.00 | 1.00 | 1 |
| R3 mule accounts | 90 | yes | 1.00 | 0.98 | 1 |
| R4 merchant collusion | 120 | yes | 1.00 | 1.00 | 1 |
| R5 low and slow | 50 | yes | 1.00 | 1.00 | 1 |

Five rings detected, five planted rings found, no false ring; none of the 979 legitimate shared-use transactions is inside a ring. 12,515 alerts form 5,800 cases. The card-testing ring is reported as 170 customers, 340 transactions, 18 merchants within 30 minutes, with 12 devices of one family, a decline burst and three adjacent card ranges, which is the content of the first sample question. Report: [docs/evidence/ring-detection.json](../evidence/ring-detection.json).

R5 raised no alert at all in scoring; it is found only through the family tokens.

## Trade-offs

- **The thresholds were set while looking at this dataset.** They are argued from the behaviour of legitimate customers, but the planted rings are cleaner than real ones. On real data the same code would find fewer rings and report some false ones; the thresholds are parameters to tune with analysts' decisions.
- **Family tokens are fixed rules** (a prefix, digits removed, a block of 100 numbers). A ring that varies its details in another way is not linked by them.
- **Family tokens reveal more than plain tokens**: that two customers' contact details or devices are look-alikes. This is the same kind of information as the subnet token and is the price of linking without clear values.
- **Recomputing everything on each run** costs about a second for 60,000 transactions and does not scale to production volume; there the links would be maintained incrementally or in a graph database.
- **A case is per customer and stays open until closed**, so alerts weeks apart join the same case. Closing and status handling by analysts come with the console (steps 7 and 8).
- Rescoring rebuilds cases, and any state on them is lost; it will have to be carried over once analysts can change it.

## Where in the code

- [src/riskcopilot/protection/tokens.py](../../src/riskcopilot/protection/tokens.py): `Tokenizer.protect`: the family tokens beside the device, email and phone tokens
- [src/riskcopilot/correlation/cases.py](../../src/riskcopilot/correlation/cases.py): `add_alert_to_case`: one statement that opens the case or joins it
- [src/riskcopilot/correlation/rings.py](../../src/riskcopilot/correlation/rings.py): `find_links` (the five conspicuous links) and `find_rings` (connected components)
- [src/riskcopilot/correlation/summary.py](../../src/riskcopilot/correlation/summary.py): `summarise`: counts and evidence sentences instead of transactions
- [src/riskcopilot/correlation/store.py](../../src/riskcopilot/correlation/store.py): `correlate`: detect, store, keep analysts' statuses, point cases to their ring
- [src/riskcopilot/worker.py](../../src/riskcopilot/worker.py): `run`: ring detection after commits that stored alerts
- [src/riskcopilot/db/migrations/0006_family_tokens_and_cases.sql](../../src/riskcopilot/db/migrations/0006_family_tokens_and_cases.sql): family token columns; cases with the unique index
- [src/riskcopilot/db/migrations/0007_rings.sql](../../src/riskcopilot/db/migrations/0007_rings.sql): rings, links, members and transactions
- [training/ring_detection.py](../../training/ring_detection.py): the evaluation against the planted rings
- [docs/evidence/ring-detection.json](../../docs/evidence/ring-detection.json): its result
- [tests/correlation/test_cases.py](../../tests/correlation/test_cases.py): one open case per customer; replay adds none
- [tests/correlation/test_rings.py](../../tests/correlation/test_rings.py): each link at its threshold; family device and office network are not rings; all five rings found
- [datagen/policies/POL-012-fraud-ring-investigation.md](../../datagen/policies/POL-012-fraud-ring-investigation.md): the policy text with the same thresholds
