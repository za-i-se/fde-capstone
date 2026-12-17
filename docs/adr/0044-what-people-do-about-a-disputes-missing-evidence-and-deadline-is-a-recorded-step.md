# ADR 0044: What people do about a dispute's missing evidence and its deadline is a recorded step, checked by the database

- Status: Accepted (2026-12-17)
- Requirements: DSP-04, DSP-05, DSP-06, UI-03, NFR-09 (RBAC), NFR-15 (audit trail)

## Context

The console said which disputes lack evidence, which are due within 48 hours and which are overdue. It stopped there: nobody could do anything about it in the system. The client's own policy (POL-002) names three things people do:

- With evidence missing, somebody has to ask the merchant for it.
- "A dispute with 48 hours or less to its deadline is escalated to the team lead."
- "A dispute whose deadline has passed is marked overdue. It is not answered. The team lead records the reason and the loss."

The same policy says: "A dispute is never closed by the system on its own."

## Options considered

| Option | Judged |
|---|---|
| New values of the dispute's status (`accepted`, `lost`) | The status follows the network's file. A second writer of it would contradict the file, and the policy forbids the system to close a dispute |
| The existing workflow for privileged actions (propose, approve, execute) | Built for actions with an effect outside (a refund, a block), where two people are required. Here the policy names one person, the team lead, and nothing leaves the system |
| **Steps of their own: an append-only table that only a database function writes** | **Chosen**: the pattern of closing a case ([ADR 0031](0031-a-case-is-closed-with-an-outcome-and-what-was-judged-stays.md)), so the rules hold against any code path |

## Decision

- **Three kinds of step** in `dispute_steps`: `evidence_requested`, `decided`, `overdue_recorded`. A step is never changed or deleted. The dispute's status is not touched.
- **One database function, `record_dispute_step`, decides and writes.** It locks the dispute, reads the person's roles at that moment, checks the rule, inserts the step and writes the audit row in the same transaction. The application role may read steps and call the function; it cannot insert.
- **Asking for evidence**: an analyst, before the deadline, at most once in 24 hours. Which documents are missing is worked out by the server from the reason code, never sent by the page. The merchant user sees the request above "Still missing" on their own dispute: when, which documents, the note. Not who asked.
- **The merchant user's list starts with what they can act on**: open disputes for which evidence was asked (marked "Evidence requested"), then the other open ones, then the finished ones.
- **The decision**: the team lead (an approver, level 1 or 2), only inside the 48 hours before the deadline, `accept` or `contest`, with a reason. The latest decision counts; every decision is kept. After `accept` no letter is drafted and no model is asked; `contest` opens the way again.
- **The missed deadline**: the team lead, only after the deadline, once. The reason is one of five codes. **The loss is the dispute's own amount, copied by the database**; nobody types an amount.
- **Nothing is recorded** for a dispute that is not open or whose representment has already been submitted.
- **A note is at most 300 characters and is refused if it holds a clear value** (a card number, a phone number, a secret): the merchant reads it.
- **The page reads no clock.** The server says where the deadline stands (`overdue`, `due_soon`, `later`) and the page offers the step that is possible. The database decides again when the step arrives.
- **The 48 hours exist twice**, in the application and in the database function. A test fails when they differ.

## Checked (2026-12-17)

- Each rule by role and by time, with the refusal recorded in the audit log: [test_dispute_steps.py](../../tests/access/test_dispute_steps.py) (7 tests).
- Plain SQL as the application role cannot insert a step; an update or a delete is refused also for the owner.
- An accepted dispute: the draft answers "not contested" and the count of model calls does not change.
- Through the API, with the deadline moved around the clock: [test_api.py](../../tests/api/test_api.py), `test_dispute_follow_up_goes_through_the_api_by_role_and_by_the_deadline`.
- The sentences and marks of the screen in English and Japanese: [disputes.test.mjs](../../tests/console/disputes.test.mjs).

## Found on staging, and fixed (2026-12-17)

The first request made on staging was recorded, and the merchant user did not find the dispute. Their list was the 50 disputes with the oldest deadlines; this merchant has 293, of which 117 are open, and the one asked about was the 91st. The list now puts open disputes first and the asked-for ones before them. A test lends the merchant a finished dispute with the oldest deadline and asks for a list of one: [test_dispute_steps.py](../../tests/access/test_dispute_steps.py).

## Trade-offs

- **The request reaches the merchant in the console only.** No email or message is sent: notifications are stubbed, as in the rest of the prototype.
- **"Accept" tells nobody outside.** The network learns nothing from it; sending a response is stubbed. The dispute stays `open` until the network's file says otherwise.
- **The loss is the disputed amount.** Network fees and penalties are not in the data.
- **One team lead decides alone.** That is the policy. Two people are required for the privileged actions ([ADR 0017](0017-privileged-actions-as-state-transitions-enforced-in-the-database.md)).
- **The team lead is whoever holds an approver role.** The prototype has no teams, so any approver may decide on any dispute.

## Where in the code

- [src/riskcopilot/db/migrations/0029_dispute_steps.sql](../../src/riskcopilot/db/migrations/0029_dispute_steps.sql): `dispute_steps`, `record_dispute_step`, `dispute_escalation_hours`
- [src/riskcopilot/access/dispute_steps.py](../../src/riskcopilot/access/dispute_steps.py): `request_evidence`, `decide`, `record_overdue`, `steps_of`, `requests_for_merchant`
- [src/riskcopilot/access/scoped.py](../../src/riskcopilot/access/scoped.py): `list_disputes` (the order, `asked_at`)
- [src/riskcopilot/access/roles.py](../../src/riskcopilot/access/roles.py): `REQUEST_EVIDENCE`, `DECIDE_DISPUTES`
- [src/riskcopilot/access/views.py](../../src/riskcopilot/access/views.py): `get_dispute` (`deadline`, `steps`, `evidence_requests`), `_followed_up`
- [src/riskcopilot/api/routes.py](../../src/riskcopilot/api/routes.py): `ask_for_evidence`, `decide_dispute`, `record_missed_deadline`
- [src/riskcopilot/disputes/drafting.py](../../src/riskcopilot/disputes/drafting.py): `draft_representment` (not contested after `accept`)
- [src/riskcopilot/console/static/js/disputes.js](../../src/riskcopilot/console/static/js/disputes.js): `followUpForms`, `stepsBlock`, `requestNotice`, `followUpMarks`, `askedOfMerchant`
