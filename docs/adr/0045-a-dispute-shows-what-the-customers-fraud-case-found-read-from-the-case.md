# ADR 0045: A dispute shows what the customer's fraud case found, read from the case each time

- Status: Accepted (2026-12-17)
- Requirements: AGT-02, DSP-02, DSP-06, UI-03, NFR-09 (RBAC)

## Context

When a case is closed as fraud, the fraud side tells the dispute agent, which records a finding on the customer's disputes ([ADR 0039](0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)). That message reaches only the disputes that are open at the moment of closing. A chargeback often arrives after its customer's case was closed, and such a dispute got nothing: the evidence pack held the number of the customer's case, not what the case found.

In the local data (1,050 open disputes, 2026-12-17), 3 disputes carry a finding from the message. Read from the cases, 235 belong to a customer whose case was closed as fraud, 40 to one closed as a false alarm, 426 to one still open, and 349 to a customer without a case.

## Options considered

| Option | Judged |
|---|---|
| A second message, the other way: the dispute side asks the fraud side when a dispute arrives | Right when the two sides are separate systems. More parts that can fail, for a fact that sits in the same database today. Designed only |
| Copy the case's outcome onto the dispute when the dispute is taken in | A copy goes stale: a case opened or closed afterwards is missed |
| **Read the case whenever the dispute is shown, in one function** | **Chosen**: always current, no new table, no migration |

## Decision

- **One function answers** ([customer_case.py](../../src/riskcopilot/disputes/customer_case.py), `verdicts`): for a dispute, the case of the payment's customer says `fraud`, `false_alarm` or `open`, or the customer has no case. The case that counts is the open one, or else the one closed last.
- **It is shown in three places**: the evidence pack (`customer_case`), the dispute's page (the block "The customer's fraud case", with who closed the case and when), and the work list (a mark beside the dispute's ID: "Case: fraud" in red, "Case: false alarm" plain, "Case: open" as quiet text). The chip "Case: fraud (n)" keeps those rows (`customer_case=fraud`); the summary counts each verdict.
- **The finding belongs to the customer's case, not to the payment.** The sentence says so, and says whether the disputed payment was one of the case's alerts (`payment_alerted`). Of the 235 above, 81 were.
- **The message over A2A stays.** It carries the advice (`do_not_contest`, `note`) and the agent's own assessment. Its sentence on the page now reads "Case n of this customer was closed as fraud", like the block above it.
- **Nothing is decided from it yet.** Drafting stops on the A2A finding as before, the approver's screen is unchanged, and the copilot's dispute tool is not given the verdict. Using it there is the next step.
- **Who sees it**: staff who read disputes. A merchant user's own list and own dispute say nothing about a fraud case.

## What this costs

- A finding for the whole case marks disputes whose own payment nobody judged: 154 of the 235. This is why the wording names the customer's case and the page says whether the payment was among the alerts. If a case ever records a finding for each transaction, `verdicts` is the one place that changes.
- One more query for each request of the list and of its summary: 9 ms locally for the 1,050 open disputes.

## Checked (2026-12-17)

- Through the API: a dispute says "open", then "fraud" after its customer's case is closed, with no finding from A2A recorded; the list against a query written another way; the filter and the counts; nothing for a merchant user; 403 for an administrator: [test_api.py](../../tests/api/test_api.py), `test_a_dispute_says_what_the_customers_fraud_case_found_whenever_the_case_was_closed`.
- The marks and the sentences in English and Japanese: [disputes.test.mjs](../../tests/console/disputes.test.mjs).
- On the local console, in both languages: the list, the chip, and the page of a dispute with and without a finding from A2A.

## Where in the code

- [src/riskcopilot/disputes/customer_case.py](../../src/riskcopilot/disputes/customer_case.py): `VERDICTS`, `verdicts`
- [src/riskcopilot/disputes/evidence.py](../../src/riskcopilot/disputes/evidence.py): `EvidencePack.customer_case`, `assemble`
- [src/riskcopilot/access/views.py](../../src/riskcopilot/access/views.py): `dispute_queue`, `dispute_summary`
- [src/riskcopilot/api/routes.py](../../src/riskcopilot/api/routes.py): `disputes`, `disputes_summary`, `CaseVerdict`
- [src/riskcopilot/copilot/tools.py](../../src/riskcopilot/copilot/tools.py): `_dispute_status` (the verdict is left out)
- [src/riskcopilot/console/static/js/disputes.js](../../src/riskcopilot/console/static/js/disputes.js): `customerCaseText`, `customerCaseMark`, `customerCaseBlock`
- [tests/api/test_api.py](../../tests/api/test_api.py), [tests/console/disputes.test.mjs](../../tests/console/disputes.test.mjs)
