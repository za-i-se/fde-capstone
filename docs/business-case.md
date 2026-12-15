# The business case: what changes for the risk operations team, in hours and money

[日本語版](business-case.ja.md)

There was no discovery with the client, so the figures about how the team works today are **assumptions**. Each one is named, and the calculation is laid out so that the client's own numbers can be put in. What the system does, and how fast and at what cost, is **measured** on the prototype and linked. Amounts are in rupees; the dataset is synthetic, so its amounts illustrate the arithmetic and are not the client's.

## 1. What is wrong today, and what changes

The brief describes three problems. For each, what the system does about it and what was measured.

| Today (from the brief) | With the system | Measured on the prototype |
|---|---|---|
| "Analysts jump between transaction tables, device and IP logs, network chargeback files, merchant evidence PDFs, customer complaint emails and internal policy documents" | One console over all six, and a copilot that looks things up in them | The six sample questions answered correctly in three runs of three ([copilot-sample-questions.json](evidence/copilot-sample-questions.json)) |
| "A single fraud ring can trigger hundreds of alerts across dozens of merchants before anyone links them" | Alerts are gathered into a case for each customer as they are raised, and cases into rings through shared devices and receiving accounts | 12,515 alerts became 5,800 cases; five rings hold 795 of those alerts and 493 customers; all five planted rings found, none invented ([ring-detection.json](evidence/ring-detection.json)) |
| "Dispute deadlines are missed because evidence is assembled by hand" | Deadlines are tracked from the day a dispute arrives; the evidence its reason code needs is gathered and judged complete or not; a response is drafted with every claim cited | Completeness agrees with the labels for 3,000 of 3,000 disputes; a letter in 4.8 seconds at the median; 325 of 325 claims found in their sources ([draft-evaluation.json](evidence/draft-evaluation.json)) |

And two things the team cannot do today without risk, which the system makes safe: asking a language model about payment data (no clear value reaches it: 0 of 410 planted values at any exit), and holding a payout or blocking a merchant (only through an approval that the database enforces).

## 2. Assumptions

| # | Assumption | Value | Where it comes from |
|---|---|---|---|
| B1 | Disputes a week | 6,000 | The brief |
| B2 | Minutes an analyst spends on a dispute today: find the order, the delivery proof and the history, read the policy, write the response | 40 | **Assumed.** To be timed on 20 disputes |
| B3 | Minutes to read and correct a drafted response with its evidence attached | 10 | **Assumed.** To be timed on the same 20 |
| B4 | Share of disputes whose deadline is missed today | 3.8% | The dataset: 40 of 1,050 open disputes are overdue. Synthetic; the client knows its own |
| B5 | Share missed with deadlines tracked and listed | 0.5% | **Assumed** |
| B6 | Share of contested disputes that are won | 54% | The dataset: 727 won of 1,344 decided. Synthetic |
| B7 | Amount of a dispute | ₹12,153 | The dataset's median. Synthetic; the median is used because a few very large disputes pull the mean to ₹263,790 |
| B8 | Alerts a day for analysts to look at | 400 | The agreed alert budget, itself an assumption (A-01) |
| B9 | Alerts for one case | 2.2 | Measured on the dataset: 12,515 alerts, 5,800 cases |
| B10 | Minutes to triage one alert, or one case with its alerts gathered | 6 | **Assumed** |
| B11 | Lookups a day that an analyst makes across the sources, which the copilot can answer | 10 | **Assumed** |
| B12 | Minutes for such a lookup by hand, and with the copilot | 5 and 1 | **Assumed**; the copilot's own answer takes 6 to 10 seconds |
| B13 | Analysts | 300 | The brief |
| B14 | Cost of an analyst's hour, with overheads | ₹600 | **Assumed** |
| B15 | Working weeks and days a year | 50 and 250 | |

## 3. The calculation

| | Arithmetic | A year |
|---|---|---|
| **Dispute handling** | 6,000 disputes x (40 - 10) minutes = 3,000 hours a week; x ₹600 | **₹90 million** (150,000 hours) |
| **Deadlines not missed** | 6,000 x (3.8% - 0.5%) = 198 disputes a week that are no longer lost by default; x 54% won x ₹12,153 = ₹1.3 million a week | **₹65 million** |
| **Alert triage** | 400 alerts a day become 185 cases; (400 - 185) x 6 minutes = 21.5 hours a day; x 365 days x ₹600 | **₹4.7 million** (7,800 hours) |
| **Lookups** | 300 analysts x 10 lookups x (5 - 1) minutes = 200 hours a day; x 250 days x ₹600 | **₹30 million** (50,000 hours) |
| **Together** | | **About ₹190 million a year** |

**What it rests on.** Nearly half is B2 and B3, the minutes for a dispute by hand and with a draft. If the saving is 15 minutes and not 30, the first line halves and the total is ₹145 million. The second line depends on how many deadlines are really missed and what a dispute is worth, which only the client knows. That is why the first thing a pilot should do is time 20 disputes both ways and count last quarter's missed deadlines.

**What is not in it.** Fraud losses avoided by linking a ring sooner: real, and not estimated, because it needs the client's loss figures. The cost of building and running the production system.

## 4. From tokens to seconds and money

| Task | Tokens (measured) | Model cost at list price | Time with the system | Time by hand (assumed) |
|---|---|---|---|---|
| One dispute response | 1,923 in, 956 out | $0.0007 | 4.8 seconds to draft, then 10 minutes of a person's reading | 40 minutes |
| One copilot answer | 3,000 to 7,000 in, 100 to 1,000 out | $0.0007 | 6 to 10 seconds | 5 minutes |
| A week of 6,000 responses | 17 million | **$4** | | 4,000 hours |
| A day of 12,000 answers (300 analysts, 40 each, the sizing figure) | 60 million | **$8** | | |

The model costs about $3,000 a year at these volumes, against savings counted in hundreds of millions of rupees. The model's price is not what decides this case. Its time is: an answer that takes ten seconds is used less than one that takes two ([exceptions.md](exceptions.md)).

The scoring path uses no language model at all. A score costs 0.02 milliseconds of one processor.

## 5. Measures to watch

| Measure | On the prototype | Target | Source |
|---|---|---|---|
| Disputes answered before their deadline | 96.2% of open disputes are not overdue (dataset) | 99.5% | The disputes table |
| Minutes of a person's time for a dispute | Not measured (B2, B3) | 10 | To be timed |
| Disputes whose evidence is complete at the first response | 67 of 94 with evidence (dataset) | Rising | The completeness check |
| Disputes won | 54% (dataset) | Rising | The disputes table |
| Alerts for one case; share of alerts that belong to a ring | 2.2; 6% | Reported | Alerts, cases, rings |
| Seconds from the first alert to an open case | 0.1 steady; 17 in a burst above the limit | 30 | [load-test.json](evidence/load-test.json) |
| Fraud recall at the alert budget | 0.916 | 0.80 or more | [scoring-evaluation.json](evidence/scoring-evaluation.json) |
| Share of alerts that analysts confirm | Countable since cases are closed with an outcome ([ADR 0031](adr/0031-a-case-is-closed-with-an-outcome-and-what-was-judged-stays.md)); the outcomes in the demo data are simulated, so there is no real value yet | Reported | Needs outcomes given by analysts |
| Copilot answer, P95 | 9.6 to 11.5 seconds | 8 | [load-test.json](evidence/load-test.json) |
| Sentences the check dropped from answers and letters | 0 of 325 claims in letters | Reported | The drafts and chat tables |
| Model cost for a letter and for an answer | $0.0007 each | Reported | The record of model calls |
| Unmasks by person and week; refused attempts | Recorded | Reported, with an alert on the unusual | The audit log |
| Seconds to find and to undo a bad release | 6 and 17 (on 8,000 transactions) | 15 minutes | [bad-release-drill.json](evidence/bad-release-drill.json) |

These are the numbers the dashboards will show ([production-design.md](production-design.md#metrics-and-dashboards)).

## 6. Why this, and not the current way with a chatbot added

- **It works on the team's own records, protected.** A general assistant cannot be given payment data. Here the data is protected before anything else sees it, and that is tested at every exit.
- **It says where each statement comes from, and drops what it cannot back.** A letter that goes to a card network has to be right.
- **It cannot act.** Every hold, refund and block goes through people and is enforced where the data lives.
- **Most of it is not a language model.** Scoring, deadlines, evidence checks, refund analysis and access control are code and tests. The model writes prose where prose is needed.
- **What it does not do yet** is said openly: [exceptions.md](exceptions.md), [risks.md](risks.md).
