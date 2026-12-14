# ADR 0017: Privileged actions are state transitions whose rules the database enforces; execution through an idempotent simulator; reversal as an action of its own

- Status: Accepted (2026-12-14)
- Requirements: PRIV-01 to PRIV-15, MB-05, SQ-05, OVW-04, OVW-07, NFR-10, NFR-15, NFR-17, NFR-18, SCH-16 to SCH-21, OBS-02
- Revised (2026-12-14): the two analyst roles named below became one role, `analyst`, and the roles number seven. What is recorded here is as it was built and measured at the time. See [ADR 0024](0024-roles-follow-the-brief-one-analyst-role-compliance-apart-from-administration.md).

## Context

The brief asks for high-impact actions (a payout hold, a block, a refund above a threshold, a representment submission) that follow a controlled workflow: proposed with evidence, impact and a rollback plan; approved by an authorised person, checked against the type and the amount; a second approver for high-impact actions; no self-approval; executed in a simulator, verified, the case updated; everything in an audit log; unauthorised approvals rejected and logged. It also asks that actions are idempotent and that there are no double refunds.

The copilot will propose such actions from a chat (step 8). A language model must not be able to approve or execute one, whatever a document or a user tells it.

## Options considered

**Where the rules of the workflow are enforced**

1. In application code only: one module checks role, amount, approvers and order.
2. In the application, with the database enforcing the same rules by triggers, so that a code path that goes around the module still cannot approve or execute.
3. In stored procedures only: the application calls `propose()`, `approve()`, `execute()` in the database and has no table access.

**What carries the workflow**

1. Rows in PostgreSQL with a status column and the transitions checked on every change.
2. A workflow engine (Temporal, Camunda): durable timers, retries and human tasks out of the box.
3. An agent framework's human-in-the-loop pause (an interrupt before a tool call), with the pending call kept in the framework's checkpoint store.

**Where the numbers of approval live**: constants in the code compared with the policy by a test; or a versioned table in the database that the rule reads.

**How an action is kept from running twice**: a check in code before the call; a unique key on the outside system; or both a conditional update of the status and the outside system's key.

**How an action is undone**: a status change on the action by an approver; or a second action that goes through the whole workflow.

## Decision

- **The workflow is rows and transitions in PostgreSQL** (option 1 of the second list). An action moves `proposed → approved → executed → verified`, with `rejected` and `reversed` beside that line. A workflow engine would add a service to run and to secure for six transitions and no timers; the pause of an agent framework keeps the pending step inside the model's runtime, which is the one place the brief does not want the authority to be.
- **The database enforces the rules; the application adds the role check and the wording** (option 2 of the first list). Triggers on `actions` and `action_approvals` decide, whoever writes:
  - a new action is always `proposed`; the approvals it needs and the version of the numbers are set by the database, not taken from the caller;
  - an approval comes from a person who holds an approver role at that moment, is not the requester and has not decided before; its level is read from the roles, not from the caller;
  - a high-impact action needs two different approvers, one of them level 2 (the other may be level 1; a second level 1 approval is refused);
  - the status only moves along the line; nothing else of an action ever changes; decisions and events cannot be changed or deleted;
  - refunds to one purchase are added together (those already in the data included), and the total cannot exceed the purchase.
  The same triggers write the audit row and the case event of every step in the same transaction, so a step without its record cannot be committed. The application checks the person's role for the step through `Access`, and when the database refuses, its sentence is what the person is told and the attempt is recorded as denied. A rule is therefore written once.
- **The numbers are a versioned row** in `approval_limits`, read by one function, `approval_requirement`. The application role can only read them. A change is a new row in a new migration. Each action records the version it was judged by (`approval-limits-1`); the release manifest of the P1 block will name it. A test keeps the numbers equal to those of the policies (`POLICY_VALUES`).
- **A proposal is built by code**: references to records that exist (what the proposer names is checked; the governing policy, the rings and the largest open disputes of a merchant, the documents and the draft of a dispute are added), impact as numbers read from the data, and one fixed rollback sentence per type. No language model writes any of it.
- **Executing is safe to repeat.** One statement turns an approved row into an executed one and changes nothing when the row is no longer approved; the simulator keys every operation by the action's ID and does nothing the second time. A request repeated with the same idempotency key returns the first proposal.
- **Verification reads the result back** from the simulator and compares operation, target, amount and days with what was approved. A difference leaves the action `executed`, recorded as failed, for a person to look at; it can then be reversed.
- **A reversal is an action of its own.** It copies type, target and amount from the action it reverses, needs the same approvals, and when it is verified the database turns the first action into `reversed`. A submitted representment cannot be withdrawn.
- **All four action types run on this one engine.** Who may propose which follows POL-006: fraud analysts propose holds and blocks, dispute analysts refunds and representments. A representment is only proposed for a dispute whose required evidence is complete and that has a draft; once submitted, the dispute leaves the work queue.
- **Who may execute**: a person who may propose that type, or an approver. The simulator stands in for the payment systems; nothing reaches a real one.

## Measured (full dataset, 2026-12-14)

The workflow was run for real as the demo users ([scripts/privileged_actions_evidence.py](../../scripts/privileged_actions_evidence.py), [privileged-actions.json](../evidence/privileged-actions.json)).

| What | Result |
|---|---|
| Steps taken (propose, approve, reject, execute and verify, release) | 27, all ending in the expected status |
| Attempts that had to fail | 14 of 14 refused, each with an audit row |
| Sample question 5, payout hold on M-20431 (317,527.98 for 14 days) | proposed with five disputes and POL-004 as evidence; two approvers, one of them level 2; run three times (once against a simulator that does not answer), executed once; verified; released through the same approvals |
| Refunds of 4,000, 3,000 and 45,000 to one purchase | no approver, one approver, two approvers: the limits applied to the running total |
| Run twice, issued once | one operation in the simulator and one `executed` audit row for the hold and for the large refund |
| Audit log afterwards | 168 rows, hash chain verifies (the run was made twice, to show that it can be repeated) |

The refused attempts were: executing before approval and with one of two approvals; approving as a support agent, as another analyst, as a merchant user, as the requester holding an approver role, and a second time; approving and executing a rejected action; a refund above what is left of the purchase; a refund proposed by a fraud analyst; a representment without its evidence; withdrawing a submitted representment.

In the tests the same rules are tried with plain SQL as the application role, as a code path around the application would: skipping approval, executing without a reference, going backwards, claiming a level, changing an amount ([tests/actions/test_actions.py](../../tests/actions/test_actions.py)).

## Trade-offs

- **Rules in PL/pgSQL are harder to read and to unit-test than Python**, and they are tested only against a real database. In exchange there is no second copy of a rule that could drift, and no code path around it.
- **The simulator shares the database and the transaction of the workflow**, so "execute" and "mark as executed" commit together. A real payment system is another system: the call can succeed while our commit fails. The design is ready for that (the outside system is keyed by the action ID, so the retry is safe, and verification reads the result back) but it has not been exercised against a separate service.
- **Two approvers do not prevent collusion.** What is prevented is one person completing an action alone.
- **The approval of representments at 50,000 and above** is in the numbers and not yet in the text of a policy.
- **Blocks and holds change nothing outside the simulator**: later transactions are scored as before.
- **A hold does not end by itself.** The number of days is recorded and shown; nothing releases the hold when they are over. The release is an explicit action, and until then no second hold can be proposed for that merchant.
- **A merchant has no case of its own.** A hold is linked to a case when the proposer names one; otherwise its history is kept under the merchant's ID in `case_events`.
- **The command line trusts the name after `--as`** until login arrives with the API (step 8). What that person may do is still decided by their roles.
- **Refusals caught by the database when a code path skips the application are not audit rows**: the refused statement is rolled back with its transaction. Through the application every refusal is recorded.

## Where in the code

- [src/riskcopilot/db/migrations/0011_privileged_actions.sql](../../src/riskcopilot/db/migrations/0011_privileged_actions.sql): `approval_limits`, `approval_requirement`, `actions`, `action_approvals`, `case_events`, the triggers, `simulator.operations`
- [src/riskcopilot/actions/workflow.py](../../src/riskcopilot/actions/workflow.py): `Workflow.propose`, `propose_reversal`, `decide`, `execute`, `waiting_for`
- [src/riskcopilot/actions/proposals.py](../../src/riskcopilot/actions/proposals.py): `evidence_for`, `impact_of`, `describe`
- [src/riskcopilot/actions/rules.py](../../src/riskcopilot/actions/rules.py): the types, `PROPOSE_PERMISSION`, `ROLLBACK_PLAN`, `requirement`
- [src/riskcopilot/actions/simulator.py](../../src/riskcopilot/actions/simulator.py): `Simulator.apply`, `undo`, `read`, the two faults
- [src/riskcopilot/actions/__main__.py](../../src/riskcopilot/actions/__main__.py): the commands, including the one that answers sample question 5
- [src/riskcopilot/disputes/deadlines.py](../../src/riskcopilot/disputes/deadlines.py): a submitted representment leaves the work queue
- [tests/actions/test_actions.py](../../tests/actions/test_actions.py): the limits at each boundary, the workflow, the refusals, the database's own guard
- [scripts/privileged_actions_evidence.py](../../scripts/privileged_actions_evidence.py): the run on the loaded data
